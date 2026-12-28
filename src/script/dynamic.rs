//! Bridge QuickJS's native import() job to the page task loop. Only URL
//! strings and HTTP responses cross threads. The opaque JS tokens stay here.
use super::{modules::Modules, Ctx, HashMap};
use rquickjs::qjs;
use std::{
    cell::RefCell,
    ffi::{c_char, c_void, CStr, CString},
    ptr,
    rc::Rc,
};

struct Token {
    ctx: *mut qjs::JSContext,
    value: Option<qjs::JSValue>,
}

impl Token {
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
                qjs::JS_FinishDynamicImport(self.ctx, token, promise, error);
            }
        }
    }
}

impl Drop for Token {
    fn drop(&mut self) {
        if let Some(token) = self.value.take() {
            // SAFETY: all tokens are settled or dropped before the context
            // leaves Imports. Rejection also releases pending tokens on close.
            unsafe {
                qjs::JS_ThrowTypeError(self.ctx, c"JavaScript module unavailable".as_ptr());
                let error = qjs::JS_GetException(self.ctx);
                qjs::JS_FinishDynamicImport(self.ctx, token, qjs::JS_EXCEPTION, error);
            }
        }
    }
}

#[derive(Default)]
struct Pending {
    jobs: HashMap<String, Vec<Token>>,
    new: Vec<String>,
    count: usize,
}

struct Queue {
    modules: Modules,
    pending: RefCell<Pending>,
}

unsafe extern "C" fn enqueue(
    ctx: *mut qjs::JSContext,
    base: *const c_char,
    name: *const c_char,
    token: qjs::JSValue,
    attributes: qjs::JSValue,
    opaque: *mut c_void,
) {
    let token = Token {
        ctx,
        value: Some(token),
    };
    // SAFETY: QuickJS supplies non-null strings valid during this call.
    // Imports keeps the callback data alive until it removes the hook.
    let queue = unsafe { &*opaque.cast::<Queue>() };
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
    let Ok(url) = queue.modules.target(base, name) else {
        return;
    };
    if !pending.jobs.contains_key(&url) {
        pending.new.push(url.clone());
    }
    pending.jobs.entry(url).or_default().push(token);
    pending.count += 1;
}

pub(super) struct Imports<'js> {
    ctx: Ctx<'js>,
    queue: Rc<Queue>,
}

impl<'js> Imports<'js> {
    pub(super) fn install(ctx: &Ctx<'js>, modules: Modules) -> Self {
        let queue = Rc::new(Queue {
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

    pub(super) fn take_new(&self) -> Vec<String> {
        std::mem::take(&mut self.queue.pending.borrow_mut().new)
    }

    pub(super) fn settle(&self, name: &str, linked: bool) {
        let tokens = {
            let mut pending = self.queue.pending.borrow_mut();
            let tokens = pending.jobs.remove(name).unwrap_or_default();
            pending.count -= tokens.len();
            tokens
        };
        if linked {
            if let Ok(url) = CString::new(name) {
                for token in tokens {
                    token.finish(&url);
                }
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
    }
}
