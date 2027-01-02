//! One QuickJS realm per scripted page. The VM stays on its own thread.
//! Tokio handles concurrent I/O. A page observes one task and its microtasks
//! as a single turn, including when inspected by a different MCP request.
mod body;
mod dynamic;
mod import_map;
mod indexed;
mod locale;
mod modules;
mod time_zone;
mod worker;
pub(crate) use modules::{ClassicElement, Kind, Source, SourceIssue};

use once_cell::sync::OnceCell;
use rquickjs::{context::EvalOptions, Context, Ctx, Function, Module, Promise, Runtime};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    cell::Cell,
    collections::{HashMap, VecDeque},
    rc::Rc,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};
use tokio::{
    runtime::Handle,
    sync::{mpsc, oneshot, Notify},
    task::JoinSet,
};
use tokio_util::sync::CancellationToken;
use url::Url;

use crate::{
    browser::BrowserError,
    document::Dom,
    network::{EventStream, Network, Request, SocketCommand, WebSocket},
};

// Only the bundled installer may use the longer cold-start budget.
const BINDING_BUDGET: Duration = Duration::from_secs(1);
const TURN_BUDGET: Duration = Duration::from_millis(300);
const HEAP_BYTES: usize = 32 * 1024 * 1024;
// Most objects created by the bundled installer live as long as the page.
// Avoid repeated cycle scans while constructing that graph. QuickJS adjusts
// its threshold after the first scan. The hard per-page heap cap is unchanged.
const INITIAL_GC_BYTES: usize = 1024 * 1024;
const MAX_TASKS: usize = 512;
pub(crate) const DEFAULT_SCRIPT_LIMIT: usize = 64;

// A page has no compositor. Coalesce a frame's callbacks on one wake-up
// while still charging every registration to the usual task limits.
const FRAME_INTERVAL: Duration = Duration::from_millis(16);

fn elapsed_ms(origin: Instant) -> f64 {
    (origin.elapsed().as_micros() / 100) as f64 / 10.0
}

// Keep at most 32 callbacks on the page thread. Removing an entry frees
// its slot immediately, even if a replacement arrives in the same turn.
#[derive(Default)]
struct Callbacks {
    timers: Vec<(tokio::time::Instant, u32)>,
    frames: Vec<u32>,
    frame_deadline: Option<tokio::time::Instant>,
}

impl Callbacks {
    fn len(&self) -> usize {
        self.timers.len() + self.frames.len()
    }

    fn cancel(&mut self, ids: &[u32]) {
        self.timers.retain(|(_, id)| !ids.contains(id));
        self.frames.retain(|id| !ids.contains(id));
        if self.frames.is_empty() {
            self.frame_deadline = None;
        }
    }

    fn schedule(&mut self, task: Task) {
        let now = tokio::time::Instant::now();
        if task.frame {
            self.frame_deadline.get_or_insert(now + FRAME_INTERVAL);
            self.frames.push(task.id);
        } else {
            let delay = task.delay.unwrap_or(0).min(i32::MAX as u64);
            self.timers
                .push((now + Duration::from_millis(delay), task.id));
        }
    }

    async fn next(&mut self, origin: Instant) -> Value {
        // A higher priority action can interrupt the sleep. Only dequeue
        // after waking, and preserve registration order for equal deadlines.
        if let Some((index, &(at, id))) = self.timers.iter().enumerate().min_by_key(|(_, t)| t.0) {
            if self.frame_deadline.is_none_or(|frame| at <= frame) {
                tokio::time::sleep_until(at).await;
                self.timers.remove(index);
                return json!({"type":"task","id":id});
            }
        }
        if let Some(at) = self.frame_deadline {
            tokio::time::sleep_until(at).await;
            self.frame_deadline = None;
            return json!({"type":"frame","ids":std::mem::take(&mut self.frames),
                          "timestamp":elapsed_ms(origin)});
        }
        std::future::pending().await
    }
}

#[derive(Default)]
pub(crate) struct Stores {
    pub(crate) data: HashMap<String, [HashMap<String, String>; 2]>,
    indexed: indexed::Databases,
}

impl Stores {
    fn access(
        &mut self,
        origin: &str,
        op: &str,
        index: i32,
        key: String,
        value: String,
    ) -> Result<Value, String> {
        let store = self
            .data
            .entry(origin.to_owned())
            .or_default()
            .get_mut(index as usize)
            .ok_or("invalid storage")?;
        match op {
            "length" => return Ok(json!(store.len())),
            "storageKeys" => {
                // Keep key(i) and named-property enumeration in one stable
                // order, including preferences restored from a profile.
                let mut names: Vec<_> = store.keys().collect();
                names.sort_unstable();
                if key.is_empty() {
                    return Ok(json!(names));
                }
                return Ok(json!(key.parse::<usize>().ok().and_then(|i| names.get(i))));
            }
            "getItem" => return Ok(json!(store.get(&key))),
            "setItem" => {
                let bytes: usize = store
                    .iter()
                    .filter(|(k, _)| **k != key)
                    .map(|(k, v)| k.len() + v.len())
                    .sum();
                if (!store.contains_key(&key) && store.len() >= 256)
                    || bytes + key.len() + value.len() > 128 * 1024
                {
                    return Err("storage quota exceeded".into());
                }
                store.insert(key, value);
            }
            "removeItem" => {
                store.remove(&key);
            }
            "clear" => store.clear(),
            _ => return Err("unknown storage operation".into()),
        }
        Ok(Value::Null)
    }
}

#[derive(Serialize)]
#[serde(rename_all = "lowercase")]
enum ConsoleLevel {
    Log,
    Info,
    Warn,
    Error,
    Debug,
}

#[derive(Serialize)]
struct ConsoleEntry {
    id: u64,
    level: ConsoleLevel,
    argc: u32,
}

#[derive(Default, Serialize)]
struct ConsoleHistory {
    // Empty pages need no heap allocation for the history.
    entries: VecDeque<ConsoleEntry>,
    dropped: u64,
}

impl ConsoleHistory {
    fn record(&mut self, level: u8, argc: u32) {
        let level = match level {
            0 => ConsoleLevel::Log,
            1 => ConsoleLevel::Info,
            2 => ConsoleLevel::Warn,
            3 => ConsoleLevel::Error,
            4 => ConsoleLevel::Debug,
            _ => return,
        };
        if self.entries.len() == 64 {
            self.entries.pop_front();
            self.dropped = self.dropped.saturating_add(1);
        }
        self.entries.push_back(ConsoleEntry {
            id: self.dropped.saturating_add(self.entries.len() as u64 + 1),
            level,
            argc,
        });
    }
}

#[derive(Default)]
struct Activity {
    requests: usize,
    awaiting_module: bool,
    scheduled: bool,
    // Detect a request that both started and finished between two reads.
    epoch: u64,
}

pub(crate) struct State {
    dom: Mutex<Dom>,
    turn: Mutex<Activity>,
    console: Mutex<ConsoleHistory>,
    error: Mutex<Option<String>>,
    pub changed: Notify,
}

impl State {
    pub fn new(dom: Dom) -> Arc<Self> {
        Arc::new(Self {
            dom: Mutex::new(dom),
            turn: Mutex::default(),
            console: Mutex::default(),
            error: Mutex::default(),
            changed: Notify::new(),
        })
    }

    pub fn read<T>(&self, f: impl FnOnce(&Dom) -> T) -> Result<T, BrowserError> {
        self.read_activity(|dom, _| f(dom))
    }

    fn fail(&self, error: String) {
        let mut failure = self.error.lock().unwrap();
        if failure.is_none() {
            *failure = Some(error);
            self.changed.notify_waiters();
        }
    }

    fn run_turn<T>(
        &self,
        revision: Option<u64>,
        run: impl FnOnce(&mut Activity) -> Result<T, String>,
    ) -> Result<T, String> {
        let mut activity = self.turn.lock().unwrap();
        // Queued actions can go stale while a timer changes the document.
        if revision.is_some_and(|v| v != self.dom.lock().unwrap().revision) {
            return Err(BrowserError::UnknownRevision.to_string());
        }
        let result = run(&mut activity);
        // A callback can set a readiness marker and then fail. Publish the
        // failure before unlocking, even if VM teardown takes a long time.
        // An action error goes only to the caller and leaves the page usable.
        match &result {
            Ok(_) => self.changed.notify_waiters(),
            Err(error) if revision.is_none() => self.fail(error.clone()),
            Err(_) => {}
        }
        result
    }

    /// Read inside State::read to sample at the same turn boundary as the DOM.
    pub(crate) fn console_snapshot(&self) -> Value {
        json!(&*self.console.lock().unwrap())
    }

    /// A queued timer can start a new request even when the network is idle.
    pub(crate) fn scheduled(&self) -> bool {
        self.turn.lock().is_ok_and(|activity| activity.scheduled)
    }

    /// The quiet epoch is available only after network work and module
    /// evaluation have settled, under the same lock as the document read.
    pub fn read_activity<T>(
        &self,
        f: impl FnOnce(&Dom, Option<u64>) -> T,
    ) -> Result<T, BrowserError> {
        let activity = self
            .turn
            .lock()
            .map_err(|_| BrowserError::Script("page stopped".into()))?;
        if let Some(error) = self.error.lock().unwrap().clone() {
            return Err(BrowserError::Script(error));
        }
        let idle = activity.requests == 0 && !activity.awaiting_module;
        Ok(f(&self.dom.lock().unwrap(), idle.then_some(activity.epoch)))
    }

    // History survives a failed script turn and an explicit page close.
    pub fn history(&self) -> (crate::document::History, u64) {
        let _turn = self.turn.lock().unwrap();
        let dom = self.dom.lock().unwrap();
        (dom.history.clone(), dom.revision)
    }

    pub fn route(
        &self,
        op: &str,
        delta: i32,
        url: &str,
        revision: u64,
    ) -> Result<(), BrowserError> {
        let _turn = self.turn.lock().unwrap();
        let mut dom = self.dom.lock().unwrap();
        if revision != dom.revision {
            return Err(BrowserError::UnknownRevision);
        }
        dom.call(op, delta, url, "")
            .map_err(BrowserError::Document)?;
        self.changed.notify_waiters();
        Ok(())
    }
}

#[derive(Deserialize)]
struct Effects {
    tasks: Vec<Task>,
    aborted: Vec<u32>,
    navigation: Option<Request>,
    popup: Option<String>,
}

// Carry a binary response beside its task, preserving cancellation and the
// completion order shared with module and classic script loads.
struct Delivery {
    event: Value,
    bytes: Option<Vec<u8>>,
    // Private transport outcome, distinct from the page's error event.
    issue: Option<SourceIssue>,
}

impl From<Value> for Delivery {
    fn from(event: Value) -> Self {
        Self {
            event,
            bytes: None,
            issue: None,
        }
    }
}

#[derive(Deserialize)]
struct Task {
    id: u32,
    delay: Option<u64>,
    #[serde(default)]
    frame: bool,
    request: Option<Request>,
    classic: Option<String>,
    #[serde(default)]
    client: crate::network::ResponseClient,
    #[serde(default, rename = "eventSource")]
    event_source: bool,
    worker: Option<String>,
    #[serde(rename = "workerPost")]
    worker_post: Option<String>,
    #[serde(default, rename = "webSocket")]
    web_socket: bool,
    #[serde(rename = "socketCommand")]
    socket_command: Option<SocketCommand>,
    #[serde(default)]
    cancellable: bool,
}

pub(crate) struct ActionResult {
    pub navigation: Option<Request>,
    pub popup: Option<String>,
}

type Reply = oneshot::Sender<Result<ActionResult, String>>;

enum Action {
    Bound { event: Value, revision: u64 },
    NamedButton { name: String, route: u64 },
}

impl Action {
    fn resolve(self, state: &State) -> Result<(Value, u64), BrowserError> {
        match self {
            Self::Bound { event, revision } => Ok((event, revision)),
            Self::NamedButton { name, route } => state.read(|dom| {
                if dom.history.last_route != route {
                    return Err(BrowserError::UnknownRevision);
                }
                let index = dom
                    .resolve_control("button", &name, false)
                    .map_err(BrowserError::Document)?;
                Ok((
                    json!({"type":"click", "index":index, "capturePopup":false}),
                    dom.revision,
                ))
            })?,
        }
    }
}

struct QueuedAction {
    action: Action,
    reply: oneshot::Sender<Result<ActionResult, BrowserError>>,
}

pub(crate) struct Script {
    send: mpsc::Sender<QueuedAction>,
    cancel: CancellationToken,
    worker: Option<std::thread::JoinHandle<()>>,
}
impl Drop for Script {
    fn drop(&mut self) {
        self.cancel.cancel();
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

impl Script {
    pub async fn start(
        state: Arc<State>,
        sources: Vec<Source>,
        network: Arc<Network>,
        stores: Arc<Mutex<Stores>>,
        javascript: bool,
    ) -> Result<Self, BrowserError> {
        let (send, receive) = mpsc::channel(2);
        let cancel = CancellationToken::new();
        let token = cancel.clone();
        let handle = Handle::current();
        let (ready, started) = oneshot::channel();
        let worker = std::thread::Builder::new()
            .name("dashdom-page".into())
            .stack_size(4 * 1024 * 1024)
            .spawn(move || {
                let page = PageLoop {
                    state: state.clone(),
                    network,
                    stores,
                    javascript,
                    receive,
                    token,
                };
                if let Err(error) = page.run(handle, sources, ready) {
                    // Also cover failures outside a JavaScript turn.
                    state.fail(error);
                }
            })
            .map_err(|_| BrowserError::Script("could not start page worker".into()))?;
        let engine = Self {
            send,
            cancel,
            worker: Some(worker),
        };
        started
            .await
            .map_err(|_| BrowserError::Script("page initialization failed".into()))?
            .map_err(BrowserError::Script)?;
        Ok(engine)
    }

    pub async fn act(&self, event: Value, revision: u64) -> Result<ActionResult, BrowserError> {
        self.queue(Action::Bound { event, revision }).await
    }

    pub async fn click_button(&self, name: &str, route: u64) -> Result<ActionResult, BrowserError> {
        self.queue(Action::NamedButton {
            name: name.to_owned(),
            route,
        })
        .await
    }

    async fn queue(&self, action: Action) -> Result<ActionResult, BrowserError> {
        let (reply, result) = oneshot::channel();
        self.send
            .send(QueuedAction { action, reply })
            .await
            .map_err(|_| BrowserError::Script("page stopped".into()))?;
        result
            .await
            .map_err(|_| BrowserError::Script("page stopped".into()))?
    }
}

struct PageLoop {
    state: Arc<State>,
    network: Arc<Network>,
    stores: Arc<Mutex<Stores>>,
    javascript: bool,
    receive: mpsc::Receiver<QueuedAction>,
    token: CancellationToken,
}

// Serialize the host envelope directly. Building a second serde_json::Value
// here would walk and copy the entire DOM result before encoding it.
fn host_reply(reply: Result<Value, String>) -> String {
    #[derive(Serialize)]
    #[serde(rename_all = "lowercase")]
    enum Reply {
        Result(Value),
        Error(String),
    }
    let message = match reply {
        Ok(value) => Reply::Result(value),
        Err(message) => Reply::Error(message),
    };
    serde_json::to_string(&message).expect("JSON values and strings are serializable")
}

fn with_binding_budget<T>(
    deadline: &Cell<Instant>,
    token: &CancellationToken,
    install: impl FnOnce() -> rquickjs::Result<T>,
) -> Result<T, &'static str> {
    if token.is_cancelled() {
        return Err("browser API installation cancelled");
    }
    deadline.set(Instant::now() + BINDING_BUDGET);
    let result = install();
    // QuickJS checks interrupts periodically. Check again on return and
    // discard any unused time before the first page turn.
    let now = Instant::now();
    let expires = deadline.replace(now + TURN_BUDGET);
    if token.is_cancelled() {
        Err("browser API installation cancelled")
    } else if now >= expires {
        Err("browser API installation timed out")
    } else {
        result.map_err(|_| "could not install browser APIs")
    }
}

impl PageLoop {
    fn run(mut self, handle: Handle, sources: Vec<Source>, ready: Reply) -> Result<(), String> {
        let vm = Runtime::new().map_err(|_| "cannot initialize JavaScript")?;
        vm.set_memory_limit(HEAP_BYTES);
        vm.set_gc_threshold(INITIAL_GC_BYTES);
        vm.set_max_stack_size(512 * 1024);
        let deadline = Rc::new(Cell::new(Instant::now() + TURN_BUDGET));
        let clock = deadline.clone();
        let stop = self.token.clone();
        vm.set_interrupt_handler(Some(Box::new(move || {
            stop.is_cancelled() || Instant::now() >= clock.get()
        })));
        if let Some(extra) = self.network.comparison_exceptions.clone() {
            // QuickJS pairs each reported rejection with at most one later
            // handled notification. Never retain a promise or inspect its reason.
            vm.set_host_promise_rejection_tracker(Some(Box::new(move |_, _, _, handled| {
                use std::sync::atomic::Ordering::Relaxed;
                if handled {
                    extra.fetch_sub(1, Relaxed);
                } else {
                    extra.fetch_add(1, Relaxed);
                }
            })));
        }
        let context = Context::full(&vm).map_err(|_| "cannot create script context")?;
        let (url, script_base) = {
            let dom = self.state.dom.lock().unwrap();
            (dom.url.clone(), dom.base_url().clone())
        };
        let modules = match modules::Modules::install(
            &vm,
            url.clone(),
            script_base,
            self.network.clone(),
            self.token.clone(),
            deadline.clone(),
            &sources,
        ) {
            Ok(modules) => modules,
            Err(message) => {
                let _ = ready.send(Err(message));
                return Ok(());
            }
        };
        context.with(|ctx| {
            let imports = dynamic::Imports::install(&ctx, modules.clone());
            let time_origin = Instant::now();
            let staged = worker::Staging::default();
            let bindings = with_binding_budget(&deadline, &self.token, || {
                let dispatch = self.bind(&ctx, &url, &modules, time_origin, staged.clone())?;
                let recover = if modules.recovering() {
                    imports.register_marker(dispatch.get("markRefusal")?)?;
                    Some(dispatch.get("recoverAsync")?)
                } else {
                    None
                };
                Ok((dispatch, recover))
            });
            let (dispatch, recover) = match bindings {
                Ok(pair) => pair,
                Err(message) => {
                    let _ = ready.send(Err(message.into()));
                    return Ok(());
                }
            };
            let mut work = JoinSet::new();
            // Only one undelivered stream notification is allowed. Every
            // callback, including its microtasks, finishes before the next read.
            let (streams, mut deliveries) = mpsc::channel(1);
            let mut workers = HashMap::<u32, mpsc::Sender<String>>::new();
            let mut sockets = HashMap::<u32, mpsc::Sender<SocketCommand>>::new();
            let mut cancellations = HashMap::<u32, CancellationToken>::new();
            let mut callbacks = Callbacks::default();
            let mut budget = MAX_TASKS;
            // Network jobs run on Tokio. JS and its job queue stay on this thread.
            let _guard = handle.enter();
            let mut jobs = ModuleJobs {
                imports,
                recover,
                pending: Vec::new(),
            };
            let mut activated = false;
            let mut apply = |delivery: Delivery,
                             initial: Vec<Source>,
                             tasks: &mut JoinSet<Delivery>,
                             callbacks: &mut Callbacks,
                             lazy: Option<bool>,
                             activity: &mut Activity| {
                let event = &delivery.event;
                if let Some(linked) = lazy {
                    let name = event["name"].as_str().unwrap_or_default();
                    if !linked {
                        self.network.observation_rejected();
                    }
                    jobs.imports.settle(name, linked);
                } else {
                    deadline.set(Instant::now() + TURN_BUDGET);
                }
                let action = matches!(
                    event["type"].as_str(),
                    Some("click" | "fill" | "press" | "select" | "interact")
                );
                let completed = lazy.is_some()
                    || (event["type"] == "task"
                        && (event.get("status").is_some() || event.get("error").is_some()));
                if event["type"] == "task" {
                    // Account for a late classic only when its failure reaches
                    // the page. A response can arrive while another turn is read.
                    if event.get("classic") == Some(&Value::Null) {
                        let issue = if event["blocked"] == true {
                            SourceIssue::Blocked
                        } else {
                            SourceIssue::Failed
                        };
                        issue.record(&self.network);
                    }
                    if event.get("error").is_some() {
                        self.network.observation_rejected();
                    }
                    if let Some(id) = event["id"].as_u64() {
                        // close() or terminate() can win a race with an already
                        // queued transport result. Only count delivered errors.
                        if let (Some(_), Some(issue)) =
                            (cancellations.remove(&(id as u32)), delivery.issue)
                        {
                            issue.record(&self.network);
                        }
                        workers.remove(&(id as u32));
                        sockets.remove(&(id as u32));
                    }
                }
                activated |= event["observeButton"] == true;
                let mut result = dispatch_turn(
                    &ctx, &dispatch, initial, delivery, &deadline, &modules, &mut jobs,
                )?;
                if self.network.comparison_diagnostics() {
                    jobs.imports.report_failures(&self.network);
                }
                if !action && (result.navigation.is_some() || result.popup.is_some()) {
                    return Err(String::from("background navigation is unsupported"));
                }
                let requests = jobs.imports.take_new();
                // A rejected task still counts even if the page catches its
                // error or aborts it before Tokio polls the transport.
                if self.network.observing()
                    && ((activated && !requests.is_empty())
                        || result.tasks.iter().any(|task| {
                            (task.request.is_some() || task.classic.is_some())
                                && (activated || result.aborted.contains(&task.id))
                        }))
                {
                    self.network.observation_rejected();
                }
                let queued = requests.len() + result.tasks.len();
                budget = budget
                    .checked_sub(queued)
                    .ok_or("page task limit exceeded")?;
                // An abort during the initiating JS turn must prevent even a
                // POST from being sent. Later aborts drop the transport future.
                for id in &result.aborted {
                    workers.remove(id);
                    sockets.remove(id);
                    if let Some(token) = cancellations.remove(id) {
                        token.cancel();
                    }
                }
                result
                    .tasks
                    .retain(|task| !result.aborted.contains(&task.id));
                callbacks.cancel(&result.aborted);
                let scheduled = result
                    .tasks
                    .iter()
                    .filter(|t| t.worker_post.is_none() && t.socket_command.is_none())
                    .count();
                if tasks.len() + callbacks.len() + requests.len() + scheduled > 32 {
                    return Err(String::from("too many pending tasks"));
                }
                let started = requests.len()
                    + result
                        .tasks
                        .iter()
                        .filter(|t| t.request.is_some() || t.classic.is_some())
                        .count();
                if started != 0 || completed {
                    activity.requests = activity
                        .requests
                        .checked_sub(usize::from(completed))
                        .ok_or("invalid network task count")?
                        + started;
                    activity.epoch += 1;
                }
                activity.awaiting_module = !jobs.pending.is_empty();
                for name in requests {
                    modules.schedule(name, tasks);
                }
                for mut task in result.tasks {
                    let id = task.id;
                    if let Some(command) = task.socket_command {
                        if let Some(sender) = sockets.get(&id) {
                            if matches!(
                                sender.try_send(command),
                                Err(mpsc::error::TrySendError::Full(_))
                            ) {
                                return Err("socket queue full".into());
                            }
                        }
                        continue;
                    }
                    if let Some(payload) = task.worker_post {
                        // A worker can close while its final reply is queued.
                        // Further posts to a closed channel are discarded.
                        if let Some(sender) = workers.get(&id) {
                            if matches!(
                                sender.try_send(payload),
                                Err(mpsc::error::TrySendError::Full(_))
                            ) {
                                return Err("worker message queue full".into());
                            }
                        }
                        continue;
                    }
                    if let Some(src) = task.classic {
                        if !self.javascript {
                            return Err(String::from("page scripts disabled"));
                        }
                        modules.schedule_classic(id, src, tasks);
                        continue;
                    }
                    let Some(request) = task.request.take() else {
                        if task.worker.is_some() || task.web_socket || task.event_source {
                            return Err("missing task request".into());
                        }
                        callbacks.schedule(task);
                        continue;
                    };
                    let cancellable = task.cancellable;
                    let transport = if task.worker.is_some() {
                        if !self.javascript || !workers.is_empty() || !cancellable {
                            return Err("worker unavailable".into());
                        }
                        let (port, sender) =
                            worker::Port::new(id, streams.clone(), staged.take(id, &request.url));
                        workers.insert(id, sender);
                        Some(Transport::Worker(port))
                    } else if task.web_socket {
                        if !self.javascript || !sockets.is_empty() || !cancellable {
                            return Err("socket unavailable".into());
                        }
                        let (socket, sender) =
                            WebSocket::new(EventStream::new(id, streams.clone()));
                        sockets.insert(id, sender);
                        Some(Transport::Socket(socket))
                    } else {
                        task.event_source
                            .then(|| Transport::Events(EventStream::new(id, streams.clone())))
                    };
                    let job = task.run(request, self.network.clone(), url.clone(), transport);
                    if cancellable {
                        let token = CancellationToken::new();
                        cancellations.insert(id, token.clone());
                        tasks.spawn(async move {
                            // The normal completion path retires exactly one
                            // pending request even if the response races abort.
                            match token.run_until_cancelled(job).await {
                                Some(result) => result,
                                None => json!({"type":"task","id":id,"error":"aborted"}).into(),
                            }
                        });
                    } else {
                        tasks.spawn(job);
                    }
                }
                // A Blob worker may have been terminated in its creating turn.
                staged.clear();
                activity.scheduled = !tasks.is_empty() || callbacks.len() != 0;
                Ok(ActionResult {
                    navigation: result.navigation,
                    popup: result.popup,
                })
            };
            let mut turn = |delivery: Delivery,
                            initial: Vec<Source>,
                            tasks: &mut JoinSet<Delivery>,
                            callbacks: &mut Callbacks,
                            revision: Option<u64>| {
                // Static dependencies of lazy modules may need I/O. Compile
                // them before locking the document for evaluation.
                let lazy = (delivery.event["type"] == "module").then(|| {
                    let name = delivery.event["name"].as_str().unwrap_or_default();
                    deadline.set(Instant::now() + TURN_BUDGET);
                    modules.prepare(&ctx, name)
                });
                self.state.run_turn(revision, |activity| {
                    apply(delivery, initial, tasks, callbacks, lazy, activity)
                })
            };
            let first = turn(
                json!({"type":"ready"}).into(),
                sources,
                &mut work,
                &mut callbacks,
                None,
            );
            let failed = first.is_err();
            let _ = ready.send(first);
            if failed {
                return Ok(());
            }
            // The loader uses this runtime for nested static imports. Leave
            // block_on before entering QuickJS, including after a timer.
            enum Next {
                Stop,
                Callback(Value),
                Stream(Value, oneshot::Sender<()>),
                Action(Option<QueuedAction>),
                Task(Option<Result<Delivery, tokio::task::JoinError>>),
            }
            loop {
                let next = handle.block_on(async {
                    tokio::select! {
                        biased;
                        _ = self.token.cancelled() => Next::Stop,
                        action = self.receive.recv() => Next::Action(action),
                        Some((event, ack)) = deliveries.recv() => Next::Stream(event, ack),
                        task = work.join_next(), if !work.is_empty() => Next::Task(task),
                        event = callbacks.next(time_origin) => Next::Callback(event),
                    }
                });
                match next {
                    Next::Stop | Next::Action(None) => return Ok(()),
                    Next::Callback(event) => {
                        turn(event.into(), Vec::new(), &mut work, &mut callbacks, None)?;
                    }
                    Next::Stream(event, ack) => {
                        if !ack.is_closed() {
                            turn(event.into(), Vec::new(), &mut work, &mut callbacks, None)?;
                            let _ = ack.send(());
                        }
                    }
                    Next::Action(Some(QueuedAction { action, reply })) => {
                        if !reply.is_closed() {
                            // Resolve on this page's sole JS thread. No timer,
                            // module or network turn can run before dispatch.
                            let result = match action.resolve(&self.state) {
                                Ok(_) if reply.is_closed() => continue,
                                Ok((event, revision)) => turn(
                                    event.into(),
                                    Vec::new(),
                                    &mut work,
                                    &mut callbacks,
                                    Some(revision),
                                )
                                .map_err(BrowserError::Script),
                                Err(error) => Err(error),
                            };
                            let _ = reply.send(result);
                        }
                    }
                    Next::Task(Some(Ok(mut delivery))) => {
                        // Only the checked script fetcher can supply executable
                        // source. Evaluate it in the page realm before load.
                        let mut sources = Vec::new();
                        let message = &mut delivery.event;
                        if message["classic"].is_string() {
                            let Value::String(code) = message["body"].take() else {
                                return Err("invalid script response".into());
                            };
                            sources.push(Source {
                                kind: Kind::Classic,
                                element: None,
                                src: message["classic"].as_str().map(str::to_owned),
                                code,
                            });
                        }
                        turn(delivery, sources, &mut work, &mut callbacks, None)?;
                    }
                    Next::Task(_) => return Err("page task failed".into()),
                }
            }
        })
    }

    fn bind<'js>(
        &self,
        ctx: &Ctx<'js>,
        url: &Url,
        modules: &modules::Modules,
        time_origin: Instant,
        staged: worker::Staging,
    ) -> rquickjs::Result<Function<'js>> {
        let state = self.state.clone();
        let stores = self.stores.clone();
        let origin = url.origin().ascii_serialization();
        let scope = origin.clone();
        let cookies = self.network.cookie_jar.clone();
        let observation = self.network.observing().then(|| self.network.clone());
        let scripted = self.javascript;
        let host = Function::new(
            ctx.clone(),
            move |op: String, index: i32, key: String, value: String| {
                let result = match op.as_str() {
                    "locale" => locale::access(index, &key, &value),
                    "timeZone" => time_zone::access(&key, &value),
                    "datePattern" => Ok(locale::date_pattern(&key)),
                    "idbLoad" | "idbCommit" | "idbDelete" => stores
                        .lock()
                        .unwrap()
                        .indexed
                        .access(&scope, &op, index, key, value),
                    "observationRejected" => {
                        if let Some(network) = &observation {
                            network.observation_rejected();
                        }
                        Ok(Value::Null)
                    }
                    "parseQuery" => {
                        if key.len() > 256 * 1024 || key.matches('&').count() >= 4096 {
                            Err("query size limit exceeded".to_owned())
                        } else {
                            let pairs: Vec<_> =
                                url::form_urlencoded::parse(key.as_bytes()).collect();
                            Ok(json!(pairs))
                        }
                    }
                    "getCookie" => Ok(json!(cookies.values(&state.dom.lock().unwrap().url, true))),
                    "setCookie" => {
                        cookies.store(&state.dom.lock().unwrap().url, &key, true);
                        Ok(Value::Null)
                    }
                    "getItem" | "setItem" | "removeItem" | "clear" | "length" | "storageKeys" => {
                        stores
                            .lock()
                            .unwrap()
                            .access(&scope, &op, index, key, value)
                    }
                    _ => {
                        let mut dom = state.dom.lock().unwrap();
                        let edit = dom.slot_edit(&op, index, &key, &value);
                        let names = scripted && dom.edits_window_ids(&op, index, &key, &value);
                        let result = dom.call(&op, index, &key, &value);
                        if let Ok(value) = &result {
                            let slots = edit.map(|edit| edit.signals(&dom)).unwrap_or_default();
                            if names || !slots.is_empty() {
                                let mut reply = json!({"result":value});
                                if names {
                                    reply["windowIds"] = json!(dom.window_ids());
                                }
                                if !slots.is_empty() {
                                    reply["slots"] = json!(slots);
                                }
                                return reply.to_string();
                            }
                        }
                        result
                    }
                };
                host_reply(result)
            },
        )?;
        // Only fixed method IDs and argument counts cross this binding.
        // In particular the generic string-based host never sees log values.
        let state = self.state.clone();
        let console = Function::new(ctx.clone(), move |level: u8, argc: u32| {
            state.console.lock().unwrap().record(level, argc);
        })?;
        let record_exception = if modules.recovering() {
            let modules = modules.clone();
            Some(Function::new(
                ctx.clone(),
                move |error: rquickjs::Value<'js>| {
                    error.is_error() && modules.record_script_exception()
                },
            )?)
        } else {
            None
        };
        // Some browser APIs isolate callback failures so later callbacks can run.
        // Record only the count for comparisons, never the thrown value.
        if let Some(extra) = self.network.comparison_exceptions.clone() {
            host.set(
                "recordCallbackFailure",
                Function::new(ctx.clone(), move || {
                    extra.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                })?,
            )?;
        }
        host.set(
            "now",
            Function::new(ctx.clone(), move || elapsed_ms(time_origin))?,
        )?;
        body::install(ctx, &host, self.network.content.blob_connect())?;
        staged.install(ctx, &host, self.network.clone(), url.clone())?;
        let install = browser_installer(ctx, &host, &self.token)?;
        let location = crate::document::location_fields(url);
        if self.javascript {
            let dom = self.state.dom.lock().unwrap();
            host.set("windowIds", json!(dom.window_ids()).to_string())?;
            if dom.has_inline_frames {
                host.set("parserFrames", true)?;
            }
        }
        install.call((
            host,
            location.to_string(),
            self.network.language.as_str(),
            self.javascript && self.network.content.inline(None, true),
            self.network.observing(),
            console,
            record_exception,
        ))
    }
}

struct Installer {
    web: Vec<u8>,
    deferred: Vec<(&'static str, Vec<u8>)>,
}

// Compile the bundled modules under the same limits. The short-lived
// compiler has no host bindings and runs no JS.
fn compile_installer(stop: CancellationToken) -> rquickjs::Result<Installer> {
    let compiler = Runtime::new()?;
    compiler.set_memory_limit(HEAP_BYTES);
    compiler.set_max_stack_size(512 * 1024);
    let until = Instant::now() + BINDING_BUDGET;
    compiler.set_interrupt_handler(Some(Box::new(move || {
        stop.is_cancelled() || Instant::now() >= until
    })));
    let context = Context::full(&compiler)?;
    context.with(|ctx| {
        let source = concat!(
            "const makeCopyRecord = ",
            include_str!("script/copy_record.js"),
            ";\n",
            "const installLocale = ",
            include_str!("script/locale.js"),
            ";\nexport default ",
            include_str!("web.js")
        );
        let compile = |name: &str, source: &str| {
            Module::declare(ctx.clone(), name, source)?.write(rquickjs::module::WriteOptions {
                strip_source: true,
                strip_debug: true,
                ..Default::default()
            })
        };
        // The embedded filenames are the only source of optional modules.
        // The host exposes one zero-argument loader per group, never a path.
        macro_rules! binding {
            ($loader:literal, $file:literal) => {
                (
                    $loader,
                    compile(
                        concat!("dashdom:", $file),
                        concat!(
                            "export default ",
                            include_str!(concat!("script/", $file, ".js"))
                        ),
                    )?,
                )
            };
        }
        Ok(Installer {
            web: compile("dashdom:web", source)?,
            deferred: vec![
                binding!("loadForms", "forms"),
                binding!("loadCancellation", "cancellation"),
                binding!("loadKeyboard", "keyboard"),
                binding!("loadClients", "clients"),
                binding!("loadObservers", "observers"),
                binding!("loadCustomElements", "custom_elements"),
                binding!("loadLinks", "hyperlinks"),
                binding!("loadSelect", "select"),
                binding!("loadValidation", "validation"),
                binding!("loadFrames", "inline_frames"),
                binding!("loadDialogs", "dialog"),
                binding!("loadTraversal", "traversal"),
                binding!("loadPlayback", "playback"),
                binding!("loadStyles", "styles"),
                binding!("loadMedia", "media"),
                binding!("loadRanges", "ranges"),
                binding!("loadChannels", "channels"),
                binding!("loadIndexedDB", "indexed"),
                binding!("loadWebSocket", "web_socket"),
                binding!("loadDateTime", "date_time"),
                (
                    "loadRequests",
                    compile(
                        "dashdom:requests",
                        concat!(
                            "const makeBlobs = ",
                            include_str!("script/blob.js"),
                            ";\nconst makeHeaders = ",
                            include_str!("script/headers.js"),
                            ";\nexport default ",
                            include_str!("script/requests.js")
                        ),
                    )?,
                ),
            ],
        })
    })
}

impl Installer {
    fn load<'js>(ctx: Ctx<'js>, bytes: &'static [u8]) -> rquickjs::Result<Function<'js>> {
        // SAFETY: The compiler uses bundled sources and this QuickJS build.
        // The immutable bytes outlive every page. No page data, files or
        // network responses can supply a bytecode buffer.
        let module = unsafe { Module::load(ctx, bytes)? };
        let (module, ready) = module.eval()?;
        // All exports are synchronous. First use can be inside a page
        // callback, where draining pending jobs would run other code early.
        ready.result::<()>().ok_or(rquickjs::Error::WouldBlock)??;
        module.get("default")
    }
}

fn browser_installer<'js>(
    ctx: &Ctx<'js>,
    host: &Function<'js>,
    stop: &CancellationToken,
) -> rquickjs::Result<Function<'js>> {
    // Concurrent first pages share one compilation. A failed compiler
    // leaves the cell empty so the next page can retry with its own token.
    static BYTECODE: OnceCell<Installer> = OnceCell::new();
    let installer = BYTECODE.get_or_try_init(|| compile_installer(stop.clone()))?;
    // QuickJS copies nested functions into each runtime when a module
    // loads. Keep infrequently used APIs out of the initial module.
    for (name, bytes) in &installer.deferred {
        host.set(
            *name,
            Function::new(ctx.clone(), move |ctx: Ctx<'js>| {
                Installer::load(ctx, bytes)
            })?,
        )?;
    }
    Installer::load(ctx.clone(), &installer.web)
}

struct ModuleJobs<'js> {
    imports: dynamic::Imports<'js>,
    recover: Option<Function<'js>>,
    pending: Vec<Promise<'js>>,
}

impl<'js> ModuleJobs<'js> {
    fn recover_async_error(&self, reason: rquickjs::Value<'js>, scheduled: bool) -> bool {
        // The native brand check excludes proxies and prototype lookalikes
        // before the private installer inspects the direct prototype.
        self.recover.as_ref().is_some_and(|recover| {
            reason.is_error()
                && !reason.is_uncatchable_error()
                && !reason.is_proxy()
                && !self.imports.rejected_import(&reason)
                && recover
                    .call::<_, bool>((reason, scheduled))
                    .unwrap_or(false)
        })
    }
}

fn dispatch_turn<'js>(
    ctx: &Ctx<'js>,
    dispatch: &Function<'js>,
    sources: Vec<Source>,
    Delivery {
        mut event, bytes, ..
    }: Delivery,
    deadline: &Cell<Instant>,
    modules: &modules::Modules,
    jobs: &mut ModuleJobs<'js>,
) -> Result<Effects, String> {
    let failure = || {
        if Instant::now() >= deadline.get() {
            "script execution timed out"
        } else {
            "script failed or exceeded its memory limit"
        }
    };
    for (index, source) in sources.into_iter().enumerate() {
        if source.kind == Kind::ImportMap {
            continue;
        }
        if source.kind == Kind::Module {
            if let Some(promise) = modules.start(ctx, index, source)? {
                jobs.pending.push(promise);
            }
            ctx.drain_jobs().map_err(|_| failure())?;
            continue;
        }
        // Classic scripts opt into strict mode with their own directive.
        let mut options = EvalOptions::default();
        options.strict = false;
        options.filename = Some(source.src.unwrap_or_else(|| "dashdom:classic".into()));
        // End the parser turn before handling exceptions or draining promises.
        // Dynamically inserted scripts have no parser insertion point.
        let set_script: Function = dispatch.get("setScript").map_err(|_| failure())?;
        let (element, blocking) = source.element.map_or((None, false), |script| {
            (Some(script.index), script.parser_blocking)
        });
        set_script
            .call::<_, ()>((element, blocking, event["id"].as_u64()))
            .map_err(|_| failure())?;
        let evaluation = ctx
            .eval_with_options::<(), _>(source.code, options)
            .map_err(|error| (error, ctx.catch()));
        set_script.call::<_, ()>(()).map_err(|_| failure())?;
        if let Err((error, exception)) = evaluation {
            // Exception messages and stacks may echo credentials and source code.
            let name = exception
                .as_object()
                .and_then(|e| e.get::<_, String>("name").ok());
            // A late script's JS exception must not strand other elements
            // waiting for load. Ordinary navigation and VM failures stay strict.
            if event["classic"].is_string()
                && error.is_exception()
                && name.as_deref() != Some("InternalError")
                && Instant::now() < deadline.get()
                && (!modules.recovering() || modules.record_script_exception())
            {
                event["scriptError"] = Value::Bool(true);
            } else if event["type"] == "ready"
                && error.is_exception()
                && matches!(
                    name.as_deref(),
                    Some(
                        "Error"
                            | "TypeError"
                            | "ReferenceError"
                            | "SyntaxError"
                            | "RangeError"
                            | "URIError"
                            | "EvalError"
                    )
                )
                && Instant::now() < deadline.get()
                && modules.record_script_exception()
            {
                // Only the read-only crawl opts in. Keep the normal job drain
                // and remaining script order, even when this resource failed.
            } else {
                let category = match name.as_deref() {
                    Some("SyntaxError") => "syntax error",
                    Some("TypeError") => "type error or unsupported web API",
                    Some("ReferenceError") => "undefined variable or unsupported web API",
                    Some("RangeError") => "range error",
                    _ => failure(),
                };
                return Err(format!("classic script {}: {category}", index + 1));
            }
        }
        ctx.drain_jobs().map_err(|_| failure())?;
    }
    let deliver = |message: &Value| -> Result<(), String> {
        let reply = if let Some(bytes) = &bytes {
            // Charge the backing store to the same QuickJS heap as page code.
            let buffer = rquickjs::ArrayBuffer::new_copy(ctx.clone(), bytes.as_slice())
                .map_err(|_| failure())?;
            dispatch.call::<_, String>((message.to_string(), buffer))
        } else {
            dispatch.call::<_, String>((message.to_string(),))
        };
        match reply {
            Ok(reply) if !reply.is_empty() => return Err(reply),
            Ok(_) => {}
            Err(error)
                if message["type"] == "task"
                    && modules.recovering()
                    && error.is_exception()
                    && jobs.recover_async_error(ctx.catch(), true) => {}
            Err(_) => return Err(failure().into()),
        }
        ctx.drain_jobs().map_err(|_| failure().to_owned())
    };
    if event["type"] == "frame" {
        // Snapshot order and time once. A callback or its microtasks can
        // remove a later handle from the private pending map. New frame
        // requests only reach the scheduler when this turn flushes.
        for id in event["ids"].as_array().ok_or_else(failure)? {
            deliver(&json!({"type":"task","id":id,"timestamp":event["timestamp"]}))?;
        }
    } else {
        deliver(&event)?;
    }
    // DOMContentLoaded and chunk handlers may insert further scripts in a
    // microtask. Check load blockers only after running those jobs.
    if event["type"] == "ready" || event["type"] == "task" || event.get("classic").is_some() {
        dispatch
            .call::<_, ()>((r#"{"type":"finishLoading"}"#,))
            .map_err(|_| failure())?;
        ctx.drain_jobs().map_err(|_| failure())?;
    }
    // Only evaluation promises reach this point. Declaration and linking
    // errors are handled at start(). Top-level await can settle a root on
    // a later turn. Remove it exactly once, even after a recovered rejection.
    for index in (0..jobs.pending.len()).rev() {
        if let Some(result) = jobs.pending[index].result::<()>() {
            jobs.pending.swap_remove(index);
            if let Err(error) = result {
                if error.is_exception() && jobs.recover_async_error(ctx.catch(), false) {
                    continue;
                }
                return Err(format!("module script: {}", failure()));
            }
        }
    }
    let result: String = dispatch
        .call((r#"{"type":"flush"}"#,))
        .map_err(|_| failure())?;
    if Instant::now() >= deadline.get() {
        return Err(failure().to_owned());
    }
    serde_json::from_str(&result).map_err(|_| "invalid page action".to_owned())
}

enum Transport {
    Events(EventStream),
    Worker(worker::Port),
    Socket(WebSocket),
}

impl Task {
    async fn run(
        self,
        request: Request,
        network: Arc<Network>,
        origin: Url,
        transport: Option<Transport>,
    ) -> Delivery {
        let id = self.id;
        if let Some(Transport::Socket(socket)) = transport {
            return match socket.run(&network, &origin, &request.url).await {
                Ok((code, reason)) => {
                    json!({"type":"task","id":id,"status":101,"code":code,"reason":reason})
                }
                Err(()) => json!({"type":"task","id":id,"error":"socket unavailable"}),
            }
            .into();
        }
        if let Some(Transport::Worker(port)) = transport {
            let local = request.url.starts_with("blob:");
            let result = port
                .run(
                    &network,
                    origin,
                    request.url,
                    self.worker.unwrap_or_default(),
                )
                .await;
            return match result {
                Ok(()) => json!({"type":"task","id":id,"status":200}).into(),
                Err(issue) => Delivery {
                    event: json!({"type":"task","id":id,"error":"worker unavailable"}),
                    bytes: None,
                    issue: (local || network.comparison_diagnostics()).then_some(issue),
                },
            };
        }
        if let Some(Transport::Events(stream)) = transport {
            // An open or message turn keeps the request active. Only
            // this terminal task (or cancellation) retires the request.
            // Clean EOF also fires onerror, but is not a failed read.
            let result = network.event_source(request, &origin, &stream).await;
            return Delivery {
                event: json!({"type":"task","id":id,"error":"event stream ended"}),
                bytes: None,
                issue: result
                    .err()
                    .filter(|_| network.comparison_diagnostics())
                    .map(|error| SourceIssue::classify(&error).unwrap_or(SourceIssue::Failed)),
            };
        }
        match network.fetch(request, &origin, self.client).await {
            Ok((reply, mut info)) => {
                let bytes = info.bytes.take();
                let mut event = json!({
                    "type":"task","id":id,"url":reply.url.as_str(),"status":reply.status,"info":info
                });
                event["body"] = Value::String(reply.body);
                Delivery {
                    event,
                    bytes,
                    issue: None,
                }
            }
            Err(error) => json!({"type":"task","id":id,"error":error.to_string()}).into(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn deferred_range_bytecode_is_absent_from_the_initial_runtime() {
        check_deferred_module("loadRanges", "Range");
    }

    #[test]
    fn deferred_channel_bytecode_is_absent_from_the_initial_runtime() {
        check_deferred_module("loadChannels", "MessageChannel");
    }

    #[test]
    fn deferred_browser_modules_load_separately() {
        for (loader, name) in [
            ("loadForms", "Forms"),
            ("loadCancellation", "Cancellation"),
            ("loadKeyboard", "Keyboard"),
            ("loadClients", "Clients"),
            ("loadObservers", "Observers"),
            ("loadCustomElements", "CustomElements"),
            ("loadLinks", "Links"),
            ("loadSelect", "Select"),
            ("loadValidation", "Validation"),
            ("loadFrames", "Frames"),
            ("loadDialogs", "Dialogs"),
            ("loadTraversal", "Traversal"),
            ("loadPlayback", "Playback"),
            ("loadStyles", "Styles"),
            ("loadMedia", "Media"),
            ("loadRequests", "Requests"),
            ("loadIndexedDB", "IndexedDB"),
            ("loadWebSocket", "WebSocket"),
            ("loadDateTime", "DateTimeFormat"),
        ] {
            check_deferred_module(loader, name);
        }
    }

    #[test]
    fn deferred_factories_run_once_per_page_and_only_on_first_access() {
        let runtime = Runtime::new().unwrap();
        runtime.set_memory_limit(HEAP_BYTES);
        let context = Context::full(&runtime).unwrap();
        context.with(|ctx| {
            let host = Function::new(ctx.clone(), || r#"{"result":null}"#).unwrap();
            let core = browser_installer(&ctx, &host, &CancellationToken::new()).unwrap();
            ctx.globals().set("testCore", core).unwrap();
            ctx.globals().set("testHost", host).unwrap();
            let url = Url::parse("https://example.org/").unwrap();
            ctx.globals().set("testLocation", crate::document::location_fields(&url).to_string()).unwrap();
            // Count actual private loads during installation and page access.
            // Merely listing browser properties should not activate a group.
            let log: String = ctx.eval(r#"
                const loads = [];
                testHost.now = () => 0;
                for (const key of Object.getOwnPropertyNames(testHost)) {
                    if (!key.startsWith("load")) continue;
                    const load = testHost[key];
                    testHost[key] = () => { loads.push(key); return load(); };
                }
                testCore(testHost, testLocation, "en-US", true, false);
                Object.keys(globalThis);
                Object.getOwnPropertyNames(Intl);
                if (Object.getOwnPropertyDescriptor(globalThis, "fetch").value !== fetch)
                    throw Error("expected a normal fetch function");
                loads.push("ready");
                void IDBRequest; void indexedDB; void IDBDatabase;
                loads.push("database");
                void CloseEvent; void WebSocket;
                loads.push("socket");
                new Date(NaN).toLocaleString(); void Intl.DateTimeFormat;
                loads.push("date");
                void MessagePort; void MessageChannel;
                structuredClone({a:1});
                void Range; void Selection;
                loads.push("other");
                const iterate = Array.prototype[Symbol.iterator];
                try {
                    Array.prototype[Symbol.iterator] = () => { throw Error("page iterator called"); };
                    if (XMLHttpRequest.DONE !== 4 || EventSource.CLOSED !== 2)
                        throw Error("missing constants");
                } finally { Array.prototype[Symbol.iterator] = iterate; }
                void Response; void fetch; void Headers; void Blob; void XMLHttpRequest;
                void ReadableStream; void ReadableStreamDefaultReader; void EventSource; void Worker;
                if (innerWidth !== screen.width || typeof matchMedia !== "function" ||
                    typeof getComputedStyle !== "function") throw Error("viewport");
                loads.push("viewport");
                void HTMLIFrameElement; void HTMLIFrameElement;
                void HTMLDialogElement; void ToggleEvent;
                void NodeFilter; void TreeWalker;
                void Audio; void HTMLMediaElement; void HTMLAudioElement; void HTMLVideoElement;
                void CSS; void CSS;
                void MediaQueryList; void MediaQueryListEvent;
                void MutationRecord; void MutationObserver;
                void customElements; void CustomElementRegistry;
                void HTMLAnchorElement; void HTMLAreaElement;
                void Option; void HTMLSelectElement; void HTMLOptionElement;
                void ValidityState; void ValidityState;
                void KeyboardEvent; void KeyboardEvent;
                void FormData; void SubmitEvent; void FormDataEvent;
                void AbortSignal; void AbortController;
                loads.join(",")
            "#).unwrap();
            assert_eq!(log, concat!(
                "ready,loadIndexedDB,database,loadWebSocket,socket,loadDateTime,date,",
                "loadChannels,loadRanges,other,loadClients,loadRequests,viewport,loadFrames,",
                "loadDialogs,loadTraversal,loadPlayback,loadStyles,loadMedia,",
                "loadObservers,loadCustomElements,loadLinks,loadSelect,loadValidation,loadKeyboard,",
                "loadForms,loadCancellation"
            ));
        });
    }

    fn check_deferred_module(loader: &str, name: &str) {
        let runtime = Runtime::new().unwrap();
        runtime.set_memory_limit(HEAP_BYTES);
        let context = Context::full(&runtime).unwrap();
        context.with(|ctx| {
            let host = Function::new(ctx.clone(), || ()).unwrap();
            let core = browser_installer(&ctx, &host, &CancellationToken::new()).unwrap();
            ctx.globals().set("core", core).unwrap();
            ctx.globals().set("host", host).unwrap();
        });
        // Hold the same core module and host throughout. Measure only the
        // extra module, before its factory creates classes or live objects.
        runtime.run_gc();
        let before = runtime.memory_usage();
        context.with(|ctx| {
            let host: Function = ctx.globals().get("host").unwrap();
            let load: Function = host.get(loader).unwrap();
            let factory: Function = load.call(()).unwrap();
            ctx.globals().set("factory", factory).unwrap();
        });
        runtime.run_gc();
        let after = runtime.memory_usage();
        assert!(after.js_func_count > before.js_func_count);
        assert!(after.js_func_code_size > before.js_func_code_size);
        println!(
            "{name} module: {} additional functions, {} code bytes, {} additional QuickJS heap bytes",
            after.js_func_count - before.js_func_count,
            after.js_func_code_size - before.js_func_code_size,
            after.memory_used_size - before.memory_used_size
        );
    }

    #[test]
    fn a_failed_callback_cannot_publish_its_readiness_marker() {
        let url = Url::parse("https://example.org/").unwrap();
        let dom = Dom::new(url, 200, "<button>Wait</button>", 1).unwrap();
        let button = dom.resolve_control("button", "Wait", false).unwrap() as i32;
        let revision = dom.revision;
        let state = State::new(dom);
        let done = crate::document::selector("#done").unwrap();

        let action = state.run_turn(Some(revision), |_| Err::<(), _>("action failed".into()));
        assert_eq!(action.unwrap_err(), "action failed");
        assert!(!state.read(|dom| dom.matches(&done, None)).unwrap());

        let callback = state.run_turn(None, |_| {
            state
                .dom
                .lock()
                .unwrap()
                .call("set", button, "id", "done")?;
            Err::<(), _>("callback failed".into())
        });
        assert_eq!(callback.unwrap_err(), "callback failed");
        // Read at the first turn boundary, before the worker exit handler.
        assert!(matches!(
            state.read_activity(|dom, _| dom.matches(&done, None)),
            Err(BrowserError::Script(message)) if message == "callback failed"
        ));
    }

    #[tokio::test]
    async fn queued_button_resolves_once_on_the_current_route() {
        let url = Url::parse("https://example.org/").unwrap();
        let mut dom = Dom::new(
            url.clone(),
            200,
            "<title>Clicks</title><button>View</button><button>Other</button>",
            1,
        )
        .unwrap();
        dom.history.load(url, 1, dom.revision, None);
        let view = dom.resolve_control("button", "View", false).unwrap() as i32;
        let other = dom.resolve_control("button", "Other", false).unwrap() as i32;
        let state = State::new(dom);
        let source = Source {
            kind: Kind::Classic,
            element: None,
            src: None,
            code: "document.addEventListener('click', () => document.title += '!');".into(),
        };
        let network = Arc::new(Network::new(crate::security::NetworkPolicy::new(false)));
        let script = Script::start(
            state.clone(),
            vec![source],
            network,
            Default::default(),
            true,
        )
        .await
        .unwrap();
        let (revision, route) = state.read(|d| (d.revision, d.history.last_route)).unwrap();
        let named = || Action::NamedButton {
            name: "View".into(),
            route,
        };
        // Finish an unrelated page turn after enqueue and before dispatch.
        // Holding the turn lock makes this ordering independent of timing.
        let enqueue = |action, edit: &dyn Fn(&mut Dom)| {
            let _turn = state.turn.lock().unwrap();
            let (reply, result) = oneshot::channel();
            assert!(script.send.try_send(QueuedAction { action, reply }).is_ok());
            edit(&mut state.dom.lock().unwrap());
            result
        };
        let pinned = Action::Bound {
            event: json!({"type":"click", "index":view, "capturePopup":false}),
            revision,
        };
        let update = |dom: &mut Dom| {
            dom.call("setText", other, "Updated", "").unwrap();
        };
        assert!(matches!(
            enqueue(pinned, &update).await.unwrap(),
            Err(BrowserError::Script(message)) if message == BrowserError::UnknownRevision.to_string()
        ));
        enqueue(named(), &|dom| {
            dom.call("setText", other, "Ready", "").unwrap();
        })
        .await
        .unwrap()
        .unwrap();
        let ambiguous = enqueue(named(), &|dom| {
            dom.call("setText", other, "View", "").unwrap();
        });
        assert!(matches!(
            ambiguous.await.unwrap(),
            Err(BrowserError::Document(_))
        ));
        let disabled = enqueue(named(), &|dom| {
            update(dom);
            dom.call("set", view, "disabled", "").unwrap();
        });
        assert!(matches!(
            disabled.await.unwrap(),
            Err(BrowserError::Document(_))
        ));
        let navigated = enqueue(named(), &|dom| {
            dom.call("unset", view, "disabled", "").unwrap();
            dom.call("pushState", 0, "/next", "null").unwrap();
            dom.call("traverse", -1, "", "").unwrap();
        });
        assert!(matches!(
            navigated.await.unwrap(),
            Err(BrowserError::UnknownRevision)
        ));
        assert_eq!(state.read(|d| d.snapshot().title).unwrap(), "Clicks!");
    }

    async fn console_fixture(code: &str) -> Value {
        let url = Url::parse("https://example.org/").unwrap();
        let state = State::new(Dom::new(url, 200, "<body>", 1).unwrap());
        assert_eq!(
            state.console_snapshot(),
            json!({"entries": [], "dropped": 0})
        );
        let source = Source {
            kind: Kind::Classic,
            element: None,
            src: None,
            code: code.into(),
        };
        let network = Arc::new(Network::new(crate::security::NetworkPolicy::new(false)));
        let _page = Script::start(
            state.clone(),
            vec![source],
            network,
            Default::default(),
            true,
        )
        .await
        .unwrap();
        let snapshot = state.read(|_| state.console_snapshot()).unwrap();
        assert_eq!(snapshot, state.console_snapshot());
        snapshot
    }

    #[tokio::test]
    async fn console_records_only_levels_and_counts_without_coercing_arguments() {
        let result = console_fixture(
            r#"
            let touched = false;
            const value = new Proxy({}, {
                get() { touched = true; throw new Error("unexpected lookup"); },
                ownKeys() { touched = true; throw new Error("unexpected enumeration"); }
            });
            const cycle = {};
            cycle.self = cycle;
            if ("recordConsole" in globalThis || console.log() !== undefined)
                throw new Error("unexpected console binding");
            console.info("private message");
            console.warn("%s", value);
            console.error(cycle, Symbol("private value"), 12n);
            const debug = console.debug;
            debug(null, undefined, value, cycle);
            if (touched) throw new Error("console inspected an argument");
            "#,
        )
        .await;
        assert_eq!(
            result,
            json!({"dropped": 0, "entries": [
                {"id": 1, "level": "log", "argc": 0},
                {"id": 2, "level": "info", "argc": 1},
                {"id": 3, "level": "warn", "argc": 2},
                {"id": 4, "level": "error", "argc": 3},
                {"id": 5, "level": "debug", "argc": 4}
            ]})
        );
    }

    #[tokio::test]
    async fn console_keeps_the_last_64_calls_per_document() {
        let result = console_fixture("for (let i = 0; i < 135; i++) console.log(i);").await;
        let entries = result["entries"].as_array().unwrap();
        assert_eq!(result["dropped"], 71);
        assert_eq!(entries.len(), 64);
        for (i, entry) in entries.iter().enumerate() {
            assert_eq!(entry, &json!({"id": i + 72, "level": "log", "argc": 1}));
        }
        assert_eq!(
            console_fixture("console.debug();").await,
            json!({"dropped": 0, "entries": [{"id": 1, "level": "debug", "argc": 0}]})
        );
    }

    #[tokio::test]
    async fn fresh_tabs_share_installer_bytes_but_keep_page_source_and_state_local() {
        const CLASSIC: &str = r##"
            function pageView(x) { /* page source */ return x + 1; }
            if (pageView.toString() !== "function pageView(x) { /* page source */ return x + 1; }")
                throw new Error("lost page source");
            if (!Function.prototype.toString.call(document.querySelector).includes("[native code]"))
                throw new Error("unexpected installer source");
            if (!Function.prototype.toString.call(Range.prototype.setStart).includes("[native code]"))
                throw new Error("unexpected range source");
            if (Node.prototype.oldTab || globalThis.oldTab || document.body.id)
                throw new Error("tab state leaked");
            Node.prototype.oldTab = globalThis.oldTab = true;
            document.body.id = "active";
            document.addEventListener("ready", () => {
                document.title = document.querySelector("#active").id + pageView(4);
            });
        "##;
        const MODULE: &str = r#"
            function run() { document.dispatchEvent(new Event("ready")); }
            if (run.toString() !== 'function run() { document.dispatchEvent(new Event("ready")); }')
                throw new Error("lost module source");
            run();
        "#;
        let start = |generation| async move {
            let url = Url::parse("https://example.org/").unwrap();
            let state = State::new(Dom::new(url, 200, "<body>", generation).unwrap());
            let sources = [(Kind::Classic, CLASSIC), (Kind::Module, MODULE)]
                .into_iter()
                .map(|(kind, code)| Source {
                    kind,
                    element: None,
                    src: None,
                    code: code.into(),
                })
                .collect();
            let network = Arc::new(Network::new(crate::security::NetworkPolicy::new(false)));
            let page = Script::start(state.clone(), sources, network, Default::default(), true)
                .await
                .unwrap();
            assert_eq!(state.read(|dom| dom.snapshot().title).unwrap(), "active5");
            page
        };
        // Poll both starts before awaiting either page. Running this test
        // alone also covers concurrent cold initialization of the installer.
        let (_first, _second) = tokio::join!(start(1), start(2));
    }

    #[tokio::test]
    async fn browser_constants_have_fresh_immutable_descriptors() {
        const CHECK: &str = r#"
            const groups = [
                [Event, {NONE:0, CAPTURING_PHASE:1, AT_TARGET:2, BUBBLING_PHASE:3}],
                [DOMException, {HIERARCHY_REQUEST_ERR:3, NOT_FOUND_ERR:8,
                    NO_MODIFICATION_ALLOWED_ERR:7, NOT_SUPPORTED_ERR:9,
                    INVALID_STATE_ERR:11, ABORT_ERR:20, QUOTA_EXCEEDED_ERR:22, TIMEOUT_ERR:23}],
                [Node, {ELEMENT_NODE:1, TEXT_NODE:3, COMMENT_NODE:8, DOCUMENT_NODE:9,
                    DOCUMENT_FRAGMENT_NODE:11}],
                [EventSource, {CONNECTING:0, OPEN:1, CLOSED:2}],
                [XMLHttpRequest, {UNSENT:0, OPENED:1, HEADERS_RECEIVED:2, LOADING:3, DONE:4}]
            ];
            for (const [type, values] of groups) {
                for (const target of [type, type.prototype]) {
                    const names = Object.keys(target).filter(key => Object.hasOwn(values, key));
                    if (names.join() !== Object.keys(values).join() || "oldRealm" in target)
                        throw new Error("constant order or isolation");
                    for (const [key, value] of Object.entries(values)) {
                        const d = Object.getOwnPropertyDescriptor(target, key);
                        if (d.value !== value || !d.enumerable || d.writable || d.configurable)
                            throw new Error("constant descriptor");
                    }
                    target.oldRealm = true;
                }
            }
            for (const [key, value] of Object.entries({innerWidth:1280, innerHeight:720,
                                                       devicePixelRatio:1, screen})) {
                const d = Object.getOwnPropertyDescriptor(globalThis, key);
                if (!d.enumerable || !d.configurable || d.set || d.get() !== value)
                    throw new Error("desktop descriptor");
            }
            if ("defineConstants" in globalThis || "dimension" in globalThis)
                throw new Error("exposed binding helper");
        "#;
        for generation in 1..=2 {
            let url = Url::parse("https://example.org/").unwrap();
            let state = State::new(Dom::new(url, 200, "<body>", generation).unwrap());
            let source = Source {
                kind: Kind::Classic,
                element: None,
                src: None,
                code: CHECK.into(),
            };
            let network = Network::new(crate::security::NetworkPolicy::new(false));
            let _page = Script::start(
                state,
                vec![source],
                Arc::new(network),
                Default::default(),
                true,
            )
            .await
            .unwrap();
        }
    }

    #[test]
    fn host_reply_preserves_nested_values_and_error_text() {
        let values = [
            Value::Null,
            json!(false),
            json!(u64::MAX),
            json!({"result": ["東京", {"error": "a\n\"b"}], "other": null}),
        ];
        for value in values {
            let expected = json!({"result": value}).to_string();
            assert_eq!(host_reply(Ok(value)), expected);
        }
        let message = "unknown key \"b\"\nनमस्ते";
        assert_eq!(
            host_reply(Err(message.into())),
            json!({"error": message}).to_string()
        );
    }

    #[test]
    fn binding_budget_is_scoped_and_errors_are_sanitized() {
        let start = Instant::now();
        let deadline = Cell::new(start);
        let token = CancellationToken::new();
        let bound = with_binding_budget(&deadline, &token, || {
            assert!(deadline.get() >= start + Duration::from_secs(1));
            Ok(())
        });
        assert_eq!(bound, Ok(()));
        assert!(deadline.get() <= Instant::now() + Duration::from_millis(300));

        let failed =
            with_binding_budget::<()>(&deadline, &token, || Err(rquickjs::Error::Exception));
        assert_eq!(failed, Err("could not install browser APIs"));
        let expired = with_binding_budget(&deadline, &token, || {
            deadline.set(Instant::now());
            Ok(())
        });
        assert_eq!(expired, Err("browser API installation timed out"));
        let cancelled = with_binding_budget(&deadline, &token, || {
            token.cancel();
            Ok(())
        });
        assert_eq!(cancelled, Err("browser API installation cancelled"));
    }

    #[test]
    fn storage_replacement_counts_only_the_new_entry() {
        let mut stores = Stores::default();
        let mut set = |n| {
            stores.access(
                "https://example.org",
                "setItem",
                0,
                "k".into(),
                "x".repeat(n),
            )
        };
        let limit = 128 * 1024;
        set(limit - 1).unwrap();
        set(limit - 2).unwrap();
        assert!(set(limit).is_err());
        let stored = stores
            .access(
                "https://example.org",
                "getItem",
                0,
                "k".into(),
                String::new(),
            )
            .unwrap();
        assert_eq!(stored.as_str().unwrap().len(), limit - 2);
    }
}
