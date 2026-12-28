//! Native module loading for a single page. Only static linking can request
//! source, and every external entry and dependency goes through Network.

use super::{
    CancellationToken, Cell, Ctx, HashMap, Instant, Module, Network, Rc, Request, Runtime, Url,
};
use crate::network::MAX_RESPONSE_BYTES;
use rquickjs::{
    loader::{ImportAttributes, Loader, Resolver},
    Error, Promise, Result,
};
use std::{cell::RefCell, sync::Arc};

pub(crate) struct Source {
    pub module: bool,
    pub src: Option<String>,
    pub code: String,
}

#[derive(Clone)]
pub(super) struct Modules(Rc<Graph>);

struct Graph {
    document: Url,
    network: Arc<Network>,
    cancel: CancellationToken,
    deadline: Rc<Cell<Instant>>,
    count: Cell<usize>,
    bytes: Cell<usize>,
    linking: Cell<bool>,
    failure: RefCell<Option<String>>,
    // QuickJS caches by requested URL. Relative imports and import.meta.url
    // use the response URL, which may differ after an HTTP redirect.
    redirects: RefCell<HashMap<String, Url>>,
}

impl Modules {
    pub(super) fn install(
        vm: &Runtime,
        document: Url,
        network: Arc<Network>,
        cancel: CancellationToken,
        deadline: Rc<Cell<Instant>>,
        sources: &[Source],
    ) -> Self {
        // External module roots count on their first load, just like imports.
        let count = sources
            .iter()
            .filter(|s| !s.module || s.src.is_none())
            .count();
        let loader = Self(Rc::new(Graph {
            document,
            network,
            cancel,
            deadline,
            count: Cell::new(count),
            bytes: Cell::new(sources.iter().map(|s| s.code.len()).sum()),
            linking: Cell::new(false),
            failure: RefCell::default(),
            redirects: RefCell::default(),
        }));
        vm.set_loader(loader.clone(), loader.clone());
        loader
    }

    pub(super) fn start<'js>(
        &self,
        ctx: &Ctx<'js>,
        index: usize,
        script: Source,
    ) -> std::result::Result<Promise<'js>, String> {
        let graph = &self.0;
        let source = if let Some(src) = script.src {
            if src.trim().is_empty() || src.len() > 16384 {
                return Err("invalid module URL".into());
            }
            let target = graph
                .document
                .join(&src)
                .map_err(|_| "invalid module URL")?;
            // A static entry import shares the native module cache with other
            // entries and their imports. Never interpolate a raw attribute.
            format!("import {};", serde_json::json!(target.as_str()))
        } else {
            script.code
        };
        graph.linking.set(true);
        let declared = Module::declare(ctx.clone(), format!("dashdom:entry/{index}"), source);
        graph.linking.set(false);
        let result = declared.and_then(|module| {
            module.meta()?.set("url", graph.document.as_str())?;
            module.eval().map(|(_, promise)| promise)
        });
        result.map_err(|_| {
            ctx.catch();
            graph
                .failure
                .take()
                .unwrap_or_else(|| "module compilation or evaluation failed".into())
        })
    }

    fn fail(&self, message: impl Into<String>) -> Error {
        *self.0.failure.borrow_mut() = Some(message.into());
        Error::new_loading("page module")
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
        let graph = &self.0;
        if !graph.linking.get() {
            return Err(Error::new_resolving("page", "dynamic import"));
        }
        if attributes.is_some() || name.len() > 16384 {
            return Err(self.fail("unsupported module import"));
        }
        let target = if name.starts_with('/') || name.starts_with("./") || name.starts_with("../") {
            let base_url = if base.starts_with("dashdom:entry/") {
                graph.document.clone()
            } else if let Some(url) = graph.redirects.borrow().get(base) {
                url.clone()
            } else {
                Url::parse(base).map_err(|_| self.fail("invalid module base URL"))?
            };
            base_url
                .join(name)
                .map_err(|_| self.fail("invalid module URL"))?
        } else {
            Url::parse(name).map_err(|_| self.fail("unsupported bare module specifier"))?
        };
        if target.origin() != graph.document.origin()
            || !matches!(target.scheme(), "http" | "https")
        {
            return Err(self.fail("cross-origin module import blocked"));
        }
        Ok(target.into())
    }
}

impl Loader for Modules {
    fn load<'js>(
        &mut self,
        ctx: &Ctx<'js>,
        name: &str,
        _: Option<ImportAttributes<'js>>,
    ) -> Result<Module<'js>> {
        let graph = &self.0;
        if !graph.linking.get() || graph.count.get() >= 64 {
            return Err(self.fail("too many scripts"));
        }
        graph.count.set(graph.count.get() + 1);
        // Static declaration runs on the page's JS thread before the async
        // event loop. The outer navigation timeout still covers all I/O.
        let start = Instant::now();
        let result = tokio::runtime::Handle::current().block_on(async {
            tokio::select! {
                biased;
                _ = graph.cancel.cancelled() => Err(super::BrowserError::Timeout),
                result = graph.network.fetch_module(Request::get(name), &graph.document) => result,
            }
        });
        graph.deadline.set(graph.deadline.get() + start.elapsed());
        let (url, status, code) = result.map_err(|error| match error {
            super::BrowserError::Script(message) => self.fail(message),
            other => self.fail(other.to_string()),
        })?;
        if !(200..300).contains(&status) {
            return Err(self.fail(format!("module returned HTTP {status}")));
        }
        let total = graph.bytes.get() + code.len();
        if total > MAX_RESPONSE_BYTES {
            return Err(self.fail("script size limit exceeded"));
        }
        graph.bytes.set(total);
        if name != url.as_str() {
            graph
                .redirects
                .borrow_mut()
                .insert(name.to_owned(), url.clone());
        }
        let module = Module::declare(ctx.clone(), name, code)?;
        module.meta()?.set("url", url.as_str())?;
        Ok(module)
    }
}
