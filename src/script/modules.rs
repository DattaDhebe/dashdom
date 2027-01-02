//! One native QuickJS module cache per document, shared by script tags,
//! static imports and dynamic imports. Only Network fetches external code.

use super::{
    import_map::ImportMap, BrowserError, CancellationToken, Cell, Ctx, Delivery, HashMap, Instant,
    JoinSet, Module, Network, Rc, Request, Runtime, Url, Value,
};
use crate::{content_policy::Destination, network::MAX_RESPONSE_BYTES};
use rquickjs::{
    function::Opt,
    loader::{ImportAttributes, Loader, Resolver},
    Coerced, Error, Exception, Function, Promise, Result,
};
use std::{
    cell::RefCell,
    sync::{
        atomic::{AtomicUsize, Ordering},
        Arc,
    },
};
use tokio::sync::oneshot;

const MAX_SPECIFIER_BYTES: usize = 16 * 1024;

#[derive(PartialEq, Eq)]
pub(crate) enum Kind {
    Classic,
    Module,
    ImportMap,
}

pub(crate) struct Source {
    pub kind: Kind,
    pub src: Option<String>,
    pub code: String,
    pub element: Option<ClassicElement>,
}

/// Captured at discovery, before scripts can change attributes or tree order.
pub(crate) struct ClassicElement {
    pub index: usize,
    pub parser_blocking: bool,
}

#[derive(Clone)]
pub(super) struct Modules(Rc<Graph>);

#[derive(Clone, Copy)]
pub(crate) enum SourceIssue {
    Blocked,
    Failed,
}

impl SourceIssue {
    pub(crate) fn classify(error: &BrowserError) -> Option<Self> {
        match error {
            BrowserError::CrossOrigin
            | BrowserError::ContentPolicy
            | BrowserError::InvalidNavigationTarget
            | BrowserError::UrlPolicy(_) => Some(Self::Blocked),
            BrowserError::Http(_) | BrowserError::Dns(_) => Some(Self::Failed),
            _ => None,
        }
    }

    pub(crate) fn record(self, network: &Network) -> bool {
        let Some(issues) = &network.script_issues else {
            return false;
        };
        let mut issues = issues.lock().unwrap();
        let count = match self {
            Self::Blocked => &mut issues.blocked_sources,
            Self::Failed => &mut issues.failed_sources,
        };
        *count = (*count + 1).min(64);
        true
    }
}

// Keep a typed reason across the QuickJS loader boundary. Generic script
// errors also include hard limits and must never opt into source recovery.
pub(super) struct LoadFailure {
    message: String,
    pub(super) issue: Option<SourceIssue>,
}

impl From<BrowserError> for LoadFailure {
    fn from(error: BrowserError) -> Self {
        let issue = SourceIssue::classify(&error);
        let message = match error {
            BrowserError::Script(message) => message,
            other => other.to_string(),
        };
        Self { message, issue }
    }
}

impl From<&str> for LoadFailure {
    fn from(message: &str) -> Self {
        Self {
            message: message.into(),
            issue: None,
        }
    }
}

type Response = std::result::Result<(Url, String), LoadFailure>;

// Charge completed responses before handing them to the JS thread. This
// keeps queued lazy sources and statically linked code on one byte budget.
async fn fetch(network: &Network, document: &Url, name: &str, bytes: &AtomicUsize) -> Response {
    let (url, status, code) = network.fetch_module(Request::get(name), document).await?;
    if !(200..300).contains(&status) {
        return Err(LoadFailure {
            message: format!("module returned HTTP {status}"),
            issue: Some(SourceIssue::Failed),
        });
    }
    charge(bytes, code.len())?;
    Ok((url, code))
}

fn charge(bytes: &AtomicUsize, size: usize) -> std::result::Result<(), super::BrowserError> {
    bytes
        .try_update(Ordering::Relaxed, Ordering::Relaxed, |used| {
            used.checked_add(size).filter(|&n| n <= MAX_RESPONSE_BYTES)
        })
        .map_err(|_| super::BrowserError::Script("script size limit exceeded".into()))?;
    Ok(())
}

enum Entry {
    Fetching(oneshot::Receiver<Response>),
    Linked,
    Failed(Option<SourceIssue>),
}

struct Graph {
    // A base element can change where modules resolve, never the origin
    // that enforces network policy and supplies the CORS Origin header.
    document: Url,
    script_base: Url,
    imports: Rc<ImportMap>,
    network: Arc<Network>,
    cancel: CancellationToken,
    deadline: Rc<Cell<Instant>>,
    count: Cell<usize>,
    bytes: Arc<AtomicUsize>,
    entries: RefCell<HashMap<String, Entry>>,
    failure: RefCell<Option<LoadFailure>>,
    // Relative imports and import.meta.url use the final response URL.
    redirects: RefCell<HashMap<String, Url>>,
}

// Preserve the observable TypeError when the page catches it. If it
// escapes into a module evaluation promise, retain its host origin too.
fn resolve_error(ctx: &Ctx<'_>, message: &str) -> Error {
    let thrown = Exception::throw_type(ctx, message);
    let Some(mark) = ctx.userdata::<Function>() else {
        return thrown;
    };
    let reason = ctx.catch();
    match mark.call::<_, rquickjs::Value>((reason,)) {
        Ok(marked) => ctx.throw(marked),
        Err(error) => error,
    }
}

// Resolve a name synchronously against this module's captured URL. The
// detached function shares only the immutable map. It cannot fetch, reserve
// a script slot or change the loader's pending error.
fn install_meta<'js>(module: &Module<'js>, base: Url, imports: Rc<ImportMap>) -> Result<()> {
    let meta = module.meta()?;
    meta.set("url", base.as_str())?;
    let resolve = Function::new(
        module.ctx().clone(),
        move |ctx: Ctx<'js>, Opt(arg): Opt<Coerced<String>>| -> Result<String> {
            let name = arg.as_ref().map_or("undefined", |s| s.as_str());
            if name.len() > MAX_SPECIFIER_BYTES {
                return Err(resolve_error(&ctx, "module specifier too long"));
            }
            imports
                .resolve(&base, name)
                .map(String::from)
                .map_err(|_| resolve_error(&ctx, "cannot resolve module specifier"))
        },
    )?
    .with_name("resolve")?
    .with_length(1)?;
    meta.set("resolve", resolve)
}

impl Modules {
    pub(super) fn recovering(&self) -> bool {
        self.0.network.script_issues.is_some()
    }

    pub(super) fn record_script_exception(&self) -> bool {
        let Some(issues) = &self.0.network.script_issues else {
            return false;
        };
        let mut issues = issues.lock().unwrap();
        if self.0.cancel.is_cancelled()
            || Instant::now() >= self.0.deadline.get()
            || issues.exceptions >= 64
        {
            return false;
        }
        issues.exceptions += 1;
        true
    }

    pub(super) fn install(
        vm: &Runtime,
        document: Url,
        script_base: Url,
        network: Arc<Network>,
        cancel: CancellationToken,
        deadline: Rc<Cell<Instant>>,
        sources: &[Source],
    ) -> std::result::Result<Self, String> {
        let mut imports = ImportMap::default();
        for source in sources.iter().filter(|s| s.kind == Kind::ImportMap) {
            imports.merge(&script_base, &source.code)?;
        }
        let count = sources
            .iter()
            .filter(|s| s.kind != Kind::Module || s.src.is_none())
            .count();
        let loader = Self(Rc::new(Graph {
            document,
            script_base,
            imports: Rc::new(imports),
            network,
            cancel,
            deadline,
            count: Cell::new(count),
            bytes: Arc::new(AtomicUsize::new(sources.iter().map(|s| s.code.len()).sum())),
            entries: RefCell::default(),
            failure: RefCell::default(),
            redirects: RefCell::default(),
        }));
        vm.set_loader(loader.clone(), loader.clone());
        Ok(loader)
    }

    pub(super) fn start<'js>(
        &self,
        ctx: &Ctx<'js>,
        index: usize,
        script: Source,
    ) -> std::result::Result<Option<Promise<'js>>, String> {
        let graph = &self.0;
        let (id, source) = if let Some(src) = script.src {
            if src.trim().is_empty() || src.len() > MAX_SPECIFIER_BYTES {
                return Err("invalid module URL".into());
            }
            let target = graph
                .script_base
                .join(&src)
                .map_err(|_| "invalid module URL")?;
            // The src attribute itself is a URL, never an import-map key.
            (
                format!("dashdom:external/{index}"),
                format!("import {};", serde_json::json!(target.as_str())),
            )
        } else {
            (format!("dashdom:entry/{index}"), script.code)
        };
        graph.failure.take();
        let result = Module::declare(ctx.clone(), id, source).and_then(|module| {
            install_meta(&module, graph.script_base.clone(), graph.imports.clone())?;
            module.eval().map(|(_, promise)| promise)
        });
        match result {
            Ok(promise) => Ok(Some(promise)),
            Err(error) => {
                let exception = ctx.catch();
                let Some(failure) = graph.failure.take() else {
                    return Err("module compilation or evaluation failed".into());
                };
                // A loader refusal is a QuickJS ReferenceError. Skip this
                // entire root, never substituting an empty dependency.
                if self.recovering()
                    && error.is_exception()
                    && failure.issue.is_some()
                    && exception
                        .as_object()
                        .and_then(|e| e.get::<_, String>("name").ok())
                        .as_deref()
                        == Some("ReferenceError")
                    && !graph.cancel.is_cancelled()
                    && Instant::now() < graph.deadline.get()
                    && failure
                        .issue
                        .is_some_and(|issue| issue.record(&graph.network))
                {
                    return Ok(None);
                }
                Err(failure.message)
            }
        }
    }

    pub(super) fn target(
        &self,
        base: &str,
        name: &str,
    ) -> std::result::Result<String, LoadFailure> {
        let graph = &self.0;
        if name.len() > MAX_SPECIFIER_BYTES {
            return Err("module specifier too long".into());
        }
        let target = if base.starts_with("dashdom:external/") || base == "dashdom:resolved" {
            Url::parse(name).map_err(|_| "invalid module URL")?
        } else {
            let url = graph
                .redirects
                .borrow()
                .get(base)
                .cloned()
                .or_else(|| {
                    Url::parse(base)
                        .ok()
                        .filter(|u| matches!(u.scheme(), "http" | "https"))
                })
                .unwrap_or_else(|| graph.script_base.clone());
            graph
                .imports
                .resolve(&url, name)
                .map_err(|message| LoadFailure {
                    message,
                    issue: None,
                })?
        };
        graph.network.check_module_url(&target, &graph.document)?;
        Ok(target.into())
    }

    fn fail(&self, message: impl Into<LoadFailure>) -> Error {
        *self.0.failure.borrow_mut() = Some(message.into());
        Error::new_loading("page module")
    }

    // A script element executes once per insertion candidate, independent
    // of the module cache. Keep both kinds on the same page-wide budgets.
    pub(super) fn schedule_classic(&self, id: u32, src: String, tasks: &mut JoinSet<Delivery>) {
        let graph = &self.0;
        let mut failed =
            serde_json::json!({"type":"task","id":id,"classic":null,"error":"script load failed"});
        if graph.count.get() >= graph.network.script_limit()
            || src.is_empty()
            || src.len() > MAX_SPECIFIER_BYTES
        {
            tasks.spawn(async move { failed.into() });
            return;
        }
        graph.count.set(graph.count.get() + 1);
        let (network, document) = (graph.network.clone(), graph.document.clone());
        let bytes = graph.bytes.clone();
        tasks.spawn(async move {
            let response = match network
                .fetch_for(Request::get(&src), Some(&document), Destination::Script)
                .await
            {
                Ok(response) if (200..300).contains(&response.status) => response,
                Ok(_) => return failed.into(),
                Err(error) => {
                    if matches!(SourceIssue::classify(&error), Some(SourceIssue::Blocked)) {
                        failed["blocked"] = Value::Bool(true);
                    }
                    return failed.into();
                }
            };
            if charge(&bytes, response.body.len()).is_err() {
                return failed.into();
            }
            let mut event = serde_json::json!({
                "type":"task","id":id,"status":response.status,"classic":response.url.as_str()
            });
            event["body"] = Value::String(response.body);
            event.into()
        });
    }

    // Each root is fetched on Tokio. A static dependency encountered while
    // linking another root can consume this very same in-flight response.
    pub(super) fn schedule(&self, name: String, tasks: &mut JoinSet<Delivery>) {
        let graph = &self.0;
        if graph.entries.borrow().contains_key(&name)
            || graph.count.get() >= graph.network.script_limit()
        {
            tasks.spawn(async move { serde_json::json!({"type":"module", "name":name}).into() });
            return;
        }
        graph.count.set(graph.count.get() + 1);
        let (tx, rx) = oneshot::channel();
        graph
            .entries
            .borrow_mut()
            .insert(name.clone(), Entry::Fetching(rx));
        let (network, source) = (graph.network.clone(), graph.document.clone());
        let bytes = graph.bytes.clone();
        tasks.spawn(async move {
            let result = fetch(&network, &source, &name, &bytes).await;
            let _ = tx.send(result);
            serde_json::json!({"type":"module", "name":name}).into()
        });
    }

    // Compile and link before taking the turn lock. No page code runs here.
    // Failed imports reject their own promises and leave the page usable.
    pub(super) fn prepare(&self, ctx: &Ctx<'_>, name: &str) -> bool {
        match self.0.entries.borrow().get(name) {
            Some(Entry::Linked) => return true,
            Some(Entry::Fetching(_)) => (),
            _ => return false,
        }
        if self.declare(ctx, name).is_err() {
            ctx.catch();
            self.0.failure.take();
            return false;
        }
        true
    }

    pub(super) fn dynamic_issue(&self, name: &str) -> SourceIssue {
        match self.0.entries.borrow().get(name) {
            Some(Entry::Failed(Some(issue))) => *issue,
            _ => SourceIssue::Failed,
        }
    }

    fn declare<'js>(&self, ctx: &Ctx<'js>, name: &str) -> Result<Module<'js>> {
        let graph = &self.0;
        // Keep refusals cached even across repeated script tags and import().
        // Each skipped static root counts once, independent of network traffic.
        if let Some(Entry::Failed(issue)) = graph.entries.borrow().get(name) {
            return Err(self.fail(LoadFailure {
                message: "module unavailable".into(),
                issue: *issue,
            }));
        }
        let previous = graph.entries.borrow_mut().remove(name);
        let receiver = match previous {
            Some(Entry::Fetching(rx)) => Some(rx),
            Some(_) => return Err(self.fail("module unavailable")),
            None if graph.count.get() >= graph.network.script_limit() => {
                return Err(self.fail("too many scripts"))
            }
            None => {
                graph.count.set(graph.count.get() + 1);
                None
            }
        };
        graph
            .entries
            .borrow_mut()
            .insert(name.to_owned(), Entry::Failed(None));
        let start = Instant::now();
        let result = tokio::runtime::Handle::current().block_on(async {
            tokio::select! {
                biased;
                _ = graph.cancel.cancelled() => Err(BrowserError::Timeout.into()),
                result = async {
                    if let Some(rx) = receiver {
                        rx.await.unwrap_or_else(|_| Err(BrowserError::Timeout.into()))
                    } else {
                        fetch(&graph.network, &graph.document, name, &graph.bytes).await
                    }
                } => result,
            }
        });
        graph.deadline.set(graph.deadline.get() + start.elapsed());
        let (url, code) = result.map_err(|error| {
            graph
                .entries
                .borrow_mut()
                .insert(name.to_owned(), Entry::Failed(error.issue));
            self.fail(error)
        })?;
        if name != url.as_str() {
            graph
                .redirects
                .borrow_mut()
                .insert(name.to_owned(), url.clone());
        }
        let module = Module::declare(ctx.clone(), name, code).inspect_err(|_| {
            // A failure in a nested dependency invalidates this module too.
            let issue = graph
                .failure
                .borrow()
                .as_ref()
                .and_then(|error| error.issue);
            graph
                .entries
                .borrow_mut()
                .insert(name.to_owned(), Entry::Failed(issue));
        })?;
        install_meta(&module, url, graph.imports.clone())?;
        graph
            .entries
            .borrow_mut()
            .insert(name.to_owned(), Entry::Linked);
        Ok(module)
    }
}

impl Resolver for Modules {
    fn resolve<'js>(
        &mut self,
        _: &Ctx<'js>,
        base: &str,
        name: &str,
        attributes: Option<ImportAttributes<'js>>,
    ) -> Result<String> {
        if attributes.is_some() {
            return Err(self.fail("unsupported module import attributes"));
        }
        self.target(base, name).map_err(|error| self.fail(error))
    }
}

impl Loader for Modules {
    fn load<'js>(
        &mut self,
        ctx: &Ctx<'js>,
        name: &str,
        _: Option<ImportAttributes<'js>>,
    ) -> Result<Module<'js>> {
        self.declare(ctx, name)
    }
}
