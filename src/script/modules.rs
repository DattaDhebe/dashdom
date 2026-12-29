//! One native QuickJS module cache per document, shared by script tags,
//! static imports and dynamic imports. Only Network fetches external code.

use super::{
    import_map::ImportMap, CancellationToken, Cell, Ctx, HashMap, Instant, JoinSet, Module,
    Network, Rc, Request, Runtime, Url, Value,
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
}

#[derive(Clone)]
pub(super) struct Modules(Rc<Graph>);

type Response = std::result::Result<(Url, String), super::BrowserError>;

// Charge completed responses before handing them to the JS thread. This
// keeps queued lazy sources and statically linked code on one byte budget.
async fn fetch(network: &Network, document: &Url, name: &str, bytes: &AtomicUsize) -> Response {
    let (url, status, code) = network.fetch_module(Request::get(name), document).await?;
    if !(200..300).contains(&status) {
        return Err(super::BrowserError::Script(format!(
            "module returned HTTP {status}"
        )));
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
    Failed,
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
    failure: RefCell<Option<String>>,
    // Relative imports and import.meta.url use the final response URL.
    redirects: RefCell<HashMap<String, Url>>,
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
                return Err(Exception::throw_type(&ctx, "module specifier too long"));
            }
            imports
                .resolve(&base, name)
                .map(String::from)
                .map_err(|_| Exception::throw_type(&ctx, "cannot resolve module specifier"))
        },
    )?
    .with_name("resolve")?
    .with_length(1)?;
    meta.set("resolve", resolve)
}

impl Modules {
    pub(super) fn record_classic_exception(&self) -> bool {
        let Some(issues) = &self.0.network.script_issues else {
            return false;
        };
        issues.lock().unwrap().exceptions += 1;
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
    ) -> std::result::Result<Promise<'js>, String> {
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
        Module::declare(ctx.clone(), id, source)
            .and_then(|module| {
                install_meta(&module, graph.script_base.clone(), graph.imports.clone())?;
                module.eval().map(|(_, promise)| promise)
            })
            .map_err(|_| {
                ctx.catch();
                graph
                    .failure
                    .take()
                    .unwrap_or_else(|| "module compilation or evaluation failed".into())
            })
    }

    pub(super) fn target(&self, base: &str, name: &str) -> std::result::Result<String, String> {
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
            graph.imports.resolve(&url, name)?
        };
        graph
            .network
            .check_module_url(&target, &graph.document)
            .map_err(|e| e.to_string())?;
        Ok(target.into())
    }

    fn fail(&self, message: impl Into<String>) -> Error {
        *self.0.failure.borrow_mut() = Some(message.into());
        Error::new_loading("page module")
    }

    // A script element executes once per insertion candidate, independent
    // of the module cache. Keep both kinds on the same page-wide budgets.
    pub(super) fn schedule_classic(&self, id: u32, src: String, tasks: &mut JoinSet<Value>) {
        let graph = &self.0;
        let failed =
            serde_json::json!({"type":"task","id":id,"classic":null,"error":"script load failed"});
        if graph.count.get() >= 64 || src.is_empty() || src.len() > MAX_SPECIFIER_BYTES {
            tasks.spawn(async move { failed });
            return;
        }
        graph.count.set(graph.count.get() + 1);
        let (network, document) = (graph.network.clone(), graph.document.clone());
        let bytes = graph.bytes.clone();
        tasks.spawn(async move {
            let Ok(response) = network
                .fetch_for(Request::get(&src), Some(&document), Destination::Script)
                .await
            else {
                return failed;
            };
            if !(200..300).contains(&response.status)
                || charge(&bytes, response.body.len()).is_err()
            {
                return failed;
            }
            let mut event = serde_json::json!({
                "type":"task","id":id,"status":response.status,"classic":response.url.as_str()
            });
            event["body"] = Value::String(response.body);
            event
        });
    }

    // Each root is fetched on Tokio. A static dependency encountered while
    // linking another root can consume this very same in-flight response.
    pub(super) fn schedule(&self, name: String, tasks: &mut JoinSet<Value>) {
        let graph = &self.0;
        if graph.entries.borrow().contains_key(&name) || graph.count.get() >= 64 {
            tasks.spawn(async move { serde_json::json!({"type":"module", "name":name}) });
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
            serde_json::json!({"type":"module", "name":name})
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

    fn declare<'js>(&self, ctx: &Ctx<'js>, name: &str) -> Result<Module<'js>> {
        let graph = &self.0;
        let previous = graph.entries.borrow_mut().remove(name);
        let receiver = match previous {
            Some(Entry::Fetching(rx)) => Some(rx),
            Some(_) => return Err(self.fail("module unavailable")),
            None if graph.count.get() >= 64 => return Err(self.fail("too many scripts")),
            None => {
                graph.count.set(graph.count.get() + 1);
                None
            }
        };
        graph
            .entries
            .borrow_mut()
            .insert(name.to_owned(), Entry::Failed);
        let start = Instant::now();
        let result = tokio::runtime::Handle::current().block_on(async {
            tokio::select! {
                biased;
                _ = graph.cancel.cancelled() => Err(super::BrowserError::Timeout),
                result = async {
                    if let Some(rx) = receiver {
                        rx.await.unwrap_or(Err(super::BrowserError::Timeout))
                    } else {
                        fetch(&graph.network, &graph.document, name, &graph.bytes).await
                    }
                } => result,
            }
        });
        graph.deadline.set(graph.deadline.get() + start.elapsed());
        let (url, code) = result.map_err(|error| match error {
            super::BrowserError::Script(message) => self.fail(message),
            other => self.fail(other.to_string()),
        })?;
        if name != url.as_str() {
            graph
                .redirects
                .borrow_mut()
                .insert(name.to_owned(), url.clone());
        }
        let module = Module::declare(ctx.clone(), name, code)?;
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
