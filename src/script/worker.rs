//! One short-lived, classic dedicated worker. Only serialized values and
//! delivery acknowledgments cross the runtime boundary. The network handle
//! stays on the loader side and is never exposed to the worker context.
use super::{
    json, mpsc, oneshot, CancellationToken, Cell, Context, Deserialize, Duration, EvalOptions,
    Function, Handle, Instant, Network, Rc, Runtime, SourceIssue, Url, Value,
};
use rquickjs::{Ctx, TypedArray};
use std::sync::Arc;

const LIFETIME: Duration = Duration::from_secs(5);
const TURN: Duration = Duration::from_millis(100);
const MESSAGES: usize = 32;
const MAX_BYTES: usize = 64 * 1024;

type Delivery = (Value, oneshot::Sender<()>);

// Snapshot a registered Blob before page code can revoke its URL. Keep
// at most one source outside the JS heap, never serialize it in task JSON.
#[derive(Clone, Default)]
pub(super) struct Staging(Rc<Cell<Option<Snapshot>>>);

struct Snapshot {
    id: u32,
    url: String,
    code: String,
}

impl Staging {
    pub(super) fn install<'js>(
        self,
        ctx: &Ctx<'js>,
        host: &Function<'js>,
        network: Arc<Network>,
        origin: Url,
    ) -> rquickjs::Result<()> {
        let stage =
            move |id: u32, url: String, mime: String, input: Option<TypedArray<'js, u8>>| {
                // SAFETY: worker_blob synchronously copies the private byte view
                // and cannot enter JS, resize or detach its storage.
                let bytes = input.as_ref().and_then(|view| unsafe { view.as_bytes() });
                match network.worker_blob(&origin, &url, &mime, bytes) {
                    Ok(code) => {
                        // A duplicate still needs policy and type validation.
                        // It cannot displace the source of a live worker.
                        if id != 0 {
                            self.0.set(Some(Snapshot { id, url, code }));
                        }
                        true
                    }
                    Err(error) => {
                        SourceIssue::classify(&error)
                            .unwrap_or(SourceIssue::Failed)
                            .record(&network);
                        false
                    }
                }
            };
        host.set("stageWorker", Function::new(ctx.clone(), stage)?)
    }

    pub(super) fn clear(&self) {
        self.0.set(None);
    }

    pub(super) fn take(&self, id: u32, url: &str) -> Option<String> {
        self.0
            .take()
            .filter(|s| s.id == id && s.url == url)
            .map(|s| s.code)
    }
}

pub(super) struct Port {
    id: u32,
    local: Option<String>,
    inbox: mpsc::Receiver<String>,
    page: mpsc::Sender<Delivery>,
}

#[derive(Deserialize)]
struct Output {
    messages: Vec<String>,
    closed: bool,
}

impl Port {
    pub(super) fn new(
        id: u32,
        page: mpsc::Sender<Delivery>,
        local: Option<String>,
    ) -> (Self, mpsc::Sender<String>) {
        let (sender, inbox) = mpsc::channel(MESSAGES);
        (
            Self {
                id,
                inbox,
                page,
                local,
            },
            sender,
        )
    }

    pub(super) async fn run(
        mut self,
        network: &Network,
        origin: Url,
        target: String,
        name: String,
    ) -> Result<(), SourceIssue> {
        if name.len() > 256 {
            return Err(SourceIssue::Failed);
        }
        tokio::time::timeout(LIFETIME, async {
            let (url, code) = if target.starts_with("blob:") {
                (target, self.local.take().ok_or(SourceIssue::Failed)?)
            } else {
                network
                    .worker_script(&target, &origin)
                    .await
                    .map_err(|error| SourceIssue::classify(&error).unwrap_or(SourceIssue::Failed))?
            };
            let url = Url::parse(&url).map_err(|_| SourceIssue::Failed)?;
            let stop = CancellationToken::new();
            // Dropping the job on terminate(), document replacement or timeout
            // interrupts both an executing JS turn and an idle inbox wait.
            let _cancel = stop.clone().drop_guard();
            tokio::task::spawn_blocking(move || self.execute(stop, url, name, code))
                .await
                .map_err(|_| SourceIssue::Failed)?
                .map_err(|_| SourceIssue::Failed)
        })
        .await
        .map_err(|_| SourceIssue::Failed)?
    }

    fn execute(
        mut self,
        stop: CancellationToken,
        url: Url,
        name: String,
        code: String,
    ) -> Result<(), ()> {
        if stop.is_cancelled() {
            return Err(());
        }
        let handle = Handle::current();
        let vm = Runtime::new().map_err(|_| ())?;
        vm.set_memory_limit(8 * 1024 * 1024);
        vm.set_max_stack_size(256 * 1024);
        let deadline = Rc::new(Cell::new(Instant::now() + TURN));
        let clock = deadline.clone();
        let cancelled = stop.clone();
        vm.set_interrupt_handler(Some(Box::new(move || {
            cancelled.is_cancelled() || Instant::now() >= clock.get()
        })));
        let context = Context::full(&vm).map_err(|_| ())?;
        context.with(|ctx| {
            const BOOT: &str = concat!(
                "(() => { const makeCopyRecord = ",
                include_str!("copy_record.js"),
                "; return (\n",
                include_str!("worker.js"),
                "\n); })()"
            );
            let initialize: Function = ctx.eval(BOOT).map_err(|_| ())?;
            let location = crate::document::location_fields(&url).to_string();
            let dispatch: Function = initialize.call((name, location)).map_err(|_| ())?;
            let mut options = EvalOptions::default();
            options.strict = false;
            options.filename = Some("dashdom:worker".into());
            ctx.eval_with_options::<(), _>(code, options)
                .map_err(|_| ())?;
            let mut sends = MESSAGES;
            let mut receives = MESSAGES;
            loop {
                ctx.drain_jobs().map_err(|_| ())?;
                let json: String = dispatch.call(()).map_err(|_| ())?;
                if stop.is_cancelled()
                    || Instant::now() >= deadline.get()
                    || json.len() > MAX_BYTES * MESSAGES
                {
                    return Err(());
                }
                let output: Output = serde_json::from_str(&json).map_err(|_| ())?;
                sends = sends.checked_sub(output.messages.len()).ok_or(())?;
                for payload in output.messages {
                    if payload.len() > MAX_BYTES {
                        return Err(());
                    }
                    let event = json!({"type":"workerMessage","id":self.id,"payload":payload});
                    let (ack, delivered) = oneshot::channel();
                    let send = async {
                        self.page.send((event, ack)).await.map_err(|_| ())?;
                        delivered.await.map_err(|_| ())
                    };
                    handle
                        .block_on(stop.run_until_cancelled(send))
                        .ok_or(())??;
                }
                if output.closed {
                    return Ok(());
                }
                let input = handle
                    .block_on(stop.run_until_cancelled(self.inbox.recv()))
                    .flatten()
                    .ok_or(())?;
                receives = receives.checked_sub(1).ok_or(())?;
                if input.len() > MAX_BYTES {
                    return Err(());
                }
                deadline.set(Instant::now() + TURN);
                dispatch.call::<_, ()>((input,)).map_err(|_| ())?;
            }
        })
    }
}
