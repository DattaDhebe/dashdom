//! Bridge QuickJS's native import() job to the page task loop. Only URL
//! strings and HTTP responses cross threads. The opaque JS tokens stay here.
use super::{modules::Modules, Ctx, HashMap, Network, SourceIssue};
use rquickjs::{promise::PromiseState, qjs, Value};
use std::{
    cell::{Cell, RefCell},
    ffi::{c_char, c_void, CStr, CString},
    ptr,
    rc::Rc,
};

// A top-level await can propagate an import() rejection unchanged. Track
// the native reason (or the loader promise that will supply it) by identity.
// No handlers are attached to the promise and no page properties are read.
struct ImportFailures<'js> {
    ctx: Ctx<'js>,
    entries: RefCell<Vec<(Value<'js>, Option<SourceIssue>)>>,
    overflow: Cell<bool>,
}

impl<'js> ImportFailures<'js> {
    // SAFETY: value must belong to this live import callback's context.
    unsafe fn remember(&self, value: qjs::JSValue, issue: SourceIssue) {
        let Ok(mut entries) = self.entries.try_borrow_mut() else {
            self.overflow.set(true);
            return;
        };
        if entries.len() == 64 {
            entries.retain(|(v, _)| {
                !v.as_promise()
                    .is_some_and(|p| p.state() == PromiseState::Resolved)
            });
            if entries.len() == 64 {
                // Never lose the distinction between a loader refusal and
                // a script error in order to keep recovering.
                self.overflow.set(true);
                return;
            }
        }
        // SAFETY: the token transfers the original reference to QuickJS.
        // The duplicate is scoped to Imports and released with this page.
        unsafe {
            let copy = qjs::JS_DupValue(self.ctx.as_raw().as_ptr(), value);
            entries.push((Value::from_raw(self.ctx.clone(), copy), Some(issue)));
        }
    }

    fn contains(&self, reason: &Value<'js>) -> bool {
        self.overflow.get()
            || self.entries.borrow().iter().any(|(entry, _)| {
                if entry == reason {
                    return true;
                }
                let Some(promise) = entry.as_promise() else {
                    return false;
                };
                if promise.state() != PromiseState::Rejected {
                    return false;
                }
                // SAFETY: a rejected native promise in the same context.
                // JS_PromiseResult returns an owned reference without throwing.
                let result = unsafe {
                    let raw = qjs::JS_PromiseResult(self.ctx.as_raw().as_ptr(), entry.as_raw());
                    Value::from_raw(self.ctx.clone(), raw)
                };
                result == *reason
            })
    }
}

struct Token<'js> {
    ctx: *mut qjs::JSContext,
    value: Option<qjs::JSValue>,
    failures: Option<Rc<ImportFailures<'js>>>,
    issue: SourceIssue,
}

impl Token<'_> {
    fn finish(mut self, url: &CStr) {
        // SAFETY: the token belongs to this live context on its page thread.
        // QuickJS owns both C strings only for the duration of JS_LoadModule.
        // Finish consumes the token and both of its remaining arguments.
        unsafe {
            let promise = qjs::JS_LoadModule(
                self.ctx,
                c"dashdom:resolved".as_ptr(),
                url.as_ptr(),
                qjs::JS_UNDEFINED,
            );
            let error = if qjs::JS_IsException(promise) {
                qjs::JS_GetException(self.ctx)
            } else {
                qjs::JS_UNDEFINED
            };
            if let Some(token) = self.value.take() {
                if let Some(failures) = &self.failures {
                    let value = if qjs::JS_IsException(promise) {
                        error
                    } else {
                        promise
                    };
                    failures.remember(value, self.issue);
                }
                qjs::JS_FinishDynamicImport(self.ctx, token, promise, error);
            }
        }
    }
}

impl Drop for Token<'_> {
    fn drop(&mut self) {
        if let Some(token) = self.value.take() {
            // SAFETY: all tokens are settled or dropped before the context
            // leaves Imports. Rejection also releases pending tokens on close.
            unsafe {
                qjs::JS_ThrowTypeError(self.ctx, c"JavaScript module unavailable".as_ptr());
                let error = qjs::JS_GetException(self.ctx);
                if let Some(failures) = &self.failures {
                    failures.remember(error, self.issue);
                }
                qjs::JS_FinishDynamicImport(self.ctx, token, qjs::JS_EXCEPTION, error);
            }
        }
    }
}

#[derive(Default)]
struct Pending<'js> {
    jobs: HashMap<String, Vec<Token<'js>>>,
    new: Vec<String>,
    count: usize,
}

struct Queue<'js> {
    modules: Modules,
    pending: RefCell<Pending<'js>>,
    failures: Option<Rc<ImportFailures<'js>>>,
}

unsafe extern "C" fn enqueue(
    ctx: *mut qjs::JSContext,
    base: *const c_char,
    name: *const c_char,
    token: qjs::JSValue,
    attributes: qjs::JSValue,
    opaque: *mut c_void,
) {
    // SAFETY: QuickJS supplies non-null strings valid during this call.
    // Imports keeps the callback data alive until it removes the hook.
    let queue = unsafe { &*opaque.cast::<Queue<'_>>() };
    let mut token = Token {
        ctx,
        value: Some(token),
        failures: queue.failures.clone(),
        issue: SourceIssue::Failed,
    };
    if !unsafe { qjs::JS_IsUndefined(attributes) } {
        return;
    }
    let (Ok(base), Ok(name)) = (
        unsafe { CStr::from_ptr(base) }.to_str(),
        unsafe { CStr::from_ptr(name) }.to_str(),
    ) else {
        return;
    };
    let Ok(mut pending) = queue.pending.try_borrow_mut() else {
        return;
    };
    if pending.count >= 32 {
        return;
    }
    let url = match queue.modules.target(base, name) {
        Ok(url) => url,
        Err(error) => {
            token.issue = error.issue.unwrap_or(SourceIssue::Failed);
            return;
        }
    };
    if !pending.jobs.contains_key(&url) {
        pending.new.push(url.clone());
    }
    pending.jobs.entry(url).or_default().push(token);
    pending.count += 1;
}

pub(super) struct Imports<'js> {
    ctx: Ctx<'js>,
    queue: Rc<Queue<'js>>,
}

impl<'js> Imports<'js> {
    pub(super) fn install(ctx: &Ctx<'js>, modules: Modules) -> Self {
        let queue = Rc::new(Queue {
            failures: modules.recovering().then(|| {
                Rc::new(ImportFailures {
                    ctx: ctx.clone(),
                    entries: RefCell::default(),
                    overflow: Cell::new(false),
                })
            }),
            modules,
            pending: RefCell::default(),
        });
        // SAFETY: each page has one context per runtime. The Rc has a stable
        // address and is never accessed from a different thread.
        unsafe {
            let vm = qjs::JS_GetRuntime(ctx.as_raw().as_ptr());
            qjs::JS_SetDynamicImportFunc(vm, Some(enqueue), Rc::as_ptr(&queue).cast_mut().cast());
        }
        Self {
            ctx: ctx.clone(),
            queue,
        }
    }

    // The native import.meta.resolve callback is installed by the loader,
    // apart from the page bindings. Keep the private marker on this runtime
    // only while the page is active. No properties are added to globalThis.
    pub(super) fn register_marker(&self, marker: rquickjs::Function<'js>) -> rquickjs::Result<()> {
        self.ctx
            .store_userdata(marker)
            .map_err(|_| rquickjs::Error::Unknown)?;
        Ok(())
    }

    pub(super) fn rejected_import(&self, reason: &Value<'js>) -> bool {
        self.queue
            .failures
            .as_ref()
            .is_some_and(|f| f.contains(reason))
    }

    pub(super) fn take_new(&self) -> Vec<String> {
        std::mem::take(&mut self.queue.pending.borrow_mut().new)
    }

    // A catch can hide a failed import from the unhandled promise tracker.
    // Count the refusal or rejected evaluation once, after the turn that
    // settled it. Never attach a new JS handler or read the error object.
    pub(super) fn report_failures(&self, network: &Network) {
        let Some(failures) = &self.queue.failures else {
            return;
        };
        for (entry, issue) in failures.entries.borrow_mut().iter_mut() {
            if entry
                .as_promise()
                .is_some_and(|p| p.state() != PromiseState::Rejected)
            {
                continue;
            }
            if let Some(issue) = issue.take() {
                issue.record(network);
            }
        }
    }

    pub(super) fn settle(&self, name: &str, linked: bool) {
        let tokens = {
            let mut pending = self.queue.pending.borrow_mut();
            let tokens = pending.jobs.remove(name).unwrap_or_default();
            pending.count -= tokens.len();
            tokens
        };
        if !linked {
            let issue = self.queue.modules.dynamic_issue(name);
            for mut token in tokens {
                token.issue = issue;
                drop(token);
            }
        } else if let Ok(url) = CString::new(name) {
            for token in tokens {
                token.finish(&url);
            }
        }
    }
}

impl Drop for Imports<'_> {
    fn drop(&mut self) {
        // SAFETY: unregister before freeing the callback data. The context
        // and all outstanding tokens still belong to this JS thread.
        unsafe {
            let vm = qjs::JS_GetRuntime(self.ctx.as_raw().as_ptr());
            qjs::JS_SetDynamicImportFunc(vm, None, ptr::null_mut());
        }
        self.queue.pending.borrow_mut().jobs.clear();
        if self.queue.failures.is_some() {
            let _ = self.ctx.remove_userdata::<rquickjs::Function>();
        }
    }
}
