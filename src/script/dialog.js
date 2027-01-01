// One state record per wrapper. Native code owns modal membership and
// action eligibility, including cleanup on removal or adoption.
({HTMLElement, DOMException, Event, document, onActivePage, enqueue,
    canFocus, setModal, isModal, installToggle}) => {
    const dialogs = new WeakMap();
    function state(dialog) {
        const data = dialogs.get(dialog);
        if (!data) throw new TypeError("Expected a dialog");
        return data;
    }
    class ToggleEvent extends Event {
        constructor(type, init = {}) {
            super(type, init ?? {});
            Object.defineProperties(this, {
                oldState:{value:String(init?.oldState ?? ""), enumerable:true},
                newState:{value:String(init?.newState ?? ""), enumerable:true},
                source:{value:init?.source ?? null, enumerable:true}
            });
        }
    }
    installToggle?.(ToggleEvent);

    function toggle(dialog, name, oldState, newState, cancelable = false) {
        return dialog.dispatchEvent(new ToggleEvent(name, {oldState, newState, cancelable}));
    }
    function queueToggle(dialog, data, oldState, newState) {
        // A burst of transitions has one pending toggle. Keep the first
        // previous state and update just the final state until delivery.
        if (data.toggle) {
            data.toggle.newState = newState;
            return;
        }
        enqueue({delay:0}, () => {
            const transition = data.toggle;
            data.toggle = null;
            toggle(dialog, "toggle", transition.oldState, transition.newState);
        });
        data.toggle = {oldState, newState};
    }

    function focusDialog(dialog) {
        if (!dialog.hasAttribute("autofocus")) {
            for (const selector of ["[autofocus]", "button, input, select, textarea, a[href], [tabindex], [contenteditable]"]) {
                for (const el of dialog.querySelectorAll(selector)) {
                    if (canFocus(el) && el.closest("dialog") === dialog) {
                        el.focus();
                        return;
                    }
                }
            }
        }
        dialog.focus();
    }
    function show(dialog, modal) {
        const data = state(dialog);
        if (dialog.open) {
            if (modal === isModal(dialog)) return;
            throw new DOMException("Dialog already open in another mode", "InvalidStateError");
        }
        if (modal && !onActivePage(dialog))
            throw new DOMException("Modal dialog requires an active document", "InvalidStateError");
        if (!toggle(dialog, "beforetoggle", "closed", "open", true)) return;
        // A listener can open or detach the dialog before the default action.
        if (dialog.open || (modal && !onActivePage(dialog))) return;
        const active = onActivePage(dialog);
        const previous = active ? document.activeElement : null;
        dialog.open = true;
        if (modal) setModal(dialog, true);
        data.previous = previous;
        queueToggle(dialog, data, "closed", "open");
        if (active) focusDialog(dialog);
    }
    function close(dialog, data, value) {
        if (!dialog.open || data.closing) return;
        data.closing = true;
        try {
            toggle(dialog, "beforetoggle", "open", "closed");
            if (!dialog.open) return;
            const modal = isModal(dialog);
            const previous = data.previous;
            const restore = previous && onActivePage(dialog) &&
                (modal || dialog.contains(document.activeElement));
            dialog.open = false;
            if (modal) setModal(dialog, false);
            if (value !== undefined) data.result = value;
            queueToggle(dialog, data, "open", "closed");
            if (restore && onActivePage(previous)) previous.focus();
            enqueue({delay:0}, () => dialog.dispatchEvent(new Event("close")));
        } finally {
            data.closing = false;
        }
    }
    return class HTMLDialogElement extends HTMLElement {
        constructor(...args) {
            super(...args);
            dialogs.set(this, {result:"", previous:null, toggle:null, generation:0});
        }
        get open() { return this.hasAttribute("open"); }
        set open(value) {
            if (value) this.setAttribute("open", "");
            else this.removeAttribute("open");
        }
        removeAttribute(name) {
            const key = `${name}`;
            super.removeAttribute(key);
            if (key.toLowerCase() === "open") {
                const data = state(this);
                data.previous = null;
                ++data.generation;
            }
        }
        get returnValue() { return state(this).result; }
        set returnValue(value) { state(this).result = `${value}`; }
        get closedBy() {
            const key = this.getAttribute("closedby")?.toLowerCase();
            if (key === "any" || key === "closerequest" || key === "none") return key;
            return isModal(this) ? "closerequest" : "none";
        }
        set closedBy(value) { this.setAttribute("closedby", `${value}`); }
        show() { show(this, false); }
        showModal() { show(this, true); }
        close(value = undefined) {
            close(this, state(this), value === undefined ? undefined : `${value}`);
        }
        requestClose(value = undefined) {
            const data = state(this);
            const result = value === undefined ? undefined : `${value}`;
            if (!this.open || !onActivePage(this) || data.requesting) return;
            const generation = data.generation;
            data.requesting = true;
            try {
                if (this.dispatchEvent(new Event("cancel", {cancelable:true})) &&
                    data.generation === generation && onActivePage(this))
                    close(this, data, result);
            } finally {
                data.requesting = false;
            }
        }
    };
}
