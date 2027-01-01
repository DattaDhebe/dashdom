// Focus and submission state may change during a page event handler.
({Event, invoke, nodeId, node, document, onActivePage, textField, range, setRange, isSubmit,
    refusal, edited, editedByUser, submissions, navigating}, {Set}) => {
    // document.activeElement exposes the outer host. Native key dispatch
    // needs the focused control inside its own tree, including after Tab.
    function activeTarget() {
        return node(invoke("active")) || document.body || document;
    }
    class KeyboardEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            this.key = init.key ?? "";
            this.code = init.code ?? "";
            this.shiftKey = !!init.shiftKey;
            this.altKey = !!init.altKey;
            this.ctrlKey = !!init.ctrlKey;
            this.metaKey = !!init.metaKey;
            this.repeat = !!init.repeat;
            this.isComposing = !!init.isComposing;
            this.location = Number(init.location) >>> 0;
            this.keyCode = this.which = init.keyCode ?? 0;
        }
        getModifierState(key) {
            switch (key) {
                case "Control": return this.ctrlKey;
                case "Shift": return this.shiftKey;
                case "Alt": return this.altKey;
                case "Meta": return this.metaKey;
                default: return false;
            }
        }
    }
    function blocksSubmit(type) {
        switch (type) {
            case "": case "text": case "search": case "url": case "tel": case "email": case "password":
            case "date": case "month": case "week": case "time": case "datetime-local": case "number":
                return true;
            default: return false;
        }
    }
    function implicitSubmit(el) {
        const form = el.form;
        if (!form) return;
        const fields = invoke("fields", form[nodeId]).map(node);
        // A disabled first submitter blocks the action, including any later button.
        const first = fields.find(isSubmit);
        if (first) first.click();
        else if (fields.filter(f => f.tagName === "INPUT" && blocksSubmit(f.type.toLowerCase())).length <= 1)
            form.requestSubmit();
    }
    // Selection offsets are UTF-16 units. A single delete at a normal
    // caret removes a whole code point, including a surrogate pair.
    function stepCaret(value, at, delta) {
        let i = Math.max(0, Math.min(value.length, at + delta));
        if (i > 0 && i < value.length && value.charCodeAt(i) >= 0xdc00 &&
            value.charCodeAt(i) <= 0xdfff && value.charCodeAt(i-1) >= 0xd800 &&
            value.charCodeAt(i-1) <= 0xdbff) i += delta;
        return i;
    }
    function editSelection(el, data, inputType, current) {
        const writable = () => current() && onActivePage(el) && !el.hasAttribute("readonly") &&
            !invoke("fieldDisabled", el[nodeId]) && textField(el);
        if (!writable()) return;
        const before = Object.assign(new Event("beforeinput", {bubbles:true, cancelable:true}), {inputType, data});
        if (!el.dispatchEvent(before) || !writable()) return;
        const value = el.value;
        let {start, end} = range(el);
        if (start === end) {
            if (inputType === "deleteContentBackward") start = stepCaret(value, start, -1);
            if (inputType === "deleteContentForward") end = stepCaret(value, end, 1);
        }
        let replacement = data ?? "";
        if (inputType === "insertLineBreak") replacement = "\n";
        if (el.tagName === "INPUT") replacement = replacement.replace(/[\r\n]/g, "");
        else replacement = replacement.replace(/\r\n?/g, "\n");
        const maximum = el.getAttribute("maxlength");
        if (maximum != null && /^\d+$/.test(maximum)) {
            const room = Math.max(0, Number(maximum) - value.length + end - start);
            if (replacement.length > room) {
                replacement = replacement.slice(0, room);
                if (/[\uD800-\uDBFF]$/.test(replacement)) replacement = replacement.slice(0,-1);
            }
        }
        if (start === end && replacement === "") return;
        const next = value.slice(0,start) + replacement + value.slice(end);
        if (next.length > 65536) throw refusal(Error("field length limit exceeded"));
        if (!edited.has(el)) edited.set(el, value);
        el.value = next;
        editedByUser.add(el);
        setRange(el, start + replacement.length, start + replacement.length);
        el.dispatchEvent(Object.assign(new Event("input", {bubbles:true}), {inputType, data}));
    }
    const heldShifts = new Set();
    function interact(el, action, text) {
        if (action === "dispatch_event") {
            if (!onActivePage(el) || invoke("fieldDisabled", el[nodeId])) return "control changed before dispatch";
            el.dispatchEvent(new Event(text, {bubbles:true, cancelable:true, composed:true}));
            return "";
        }
        if (!onActivePage(el) || !invoke("focusable", el[nodeId])) return "control cannot be focused";
        if (action === "blur") { el.blur(); return ""; }
        const shift = action === "shift_down" || action === "shift_up";
        if (action !== "focus" && !shift && !textField(el)) return "expected a text field";
        el.focus();
        const origin = submissions();
        const current = () => activeTarget() === el && !navigating() && submissions() === origin;
        if (!current()) return "control lost focus before dispatch";
        if (action === "focus") return "";
        if (shift) {
            const down = action === "shift_down", code = text || "ShiftLeft";
            const repeat = down && heldShifts.has(code);
            if (down) heldShifts.add(code);
            else heldShifts.delete(code);
            el.dispatchEvent(new KeyboardEvent(down ? "keydown" : "keyup", {
                key:"Shift", code, keyCode:16, location:code === "ShiftRight" ? 2 : 1, repeat,
                shiftKey:heldShifts.size > 0, bubbles:true, cancelable:true, composed:true
            }));
            return "";
        }
        if (action === "select_text") { el.select(); return ""; }
        if (el.hasAttribute("readonly")) return "control is read-only";
        if (action === "insert_text") {
            editSelection(el, text, "insertText", current);
            return "";
        }
        const erase = action === "backspace" || action === "delete";
        const keys = erase ? [action === "backspace" ? "Backspace" : "Delete"] : text;
        for (const key of keys) {
            if (!current()) return "control lost focus while typing";
            const code = erase ? key : /^[a-z]$/i.test(key) ? "Key" + key.toUpperCase() :
                /^[0-9]$/.test(key) ? "Digit" + key : key === " " ? "Space" : "";
            const keyCode = erase ? (key === "Backspace" ? 8 : 46) : key.toUpperCase().charCodeAt(0);
            const fire = (target, type) => target.dispatchEvent(new KeyboardEvent(type, {
                key, code, shiftKey:heldShifts.size > 0 || /^[A-Z]$/.test(key), bubbles:true, cancelable:true,
                keyCode:type === "keypress" ? key.charCodeAt(0) : keyCode
            }));
            if (fire(el, "keydown") && current() && (erase || fire(el, "keypress")) && current()) {
                editSelection(el, erase ? null : key, !erase ? "insertText" :
                    key === "Backspace" ? "deleteContentBackward" : "deleteContentForward", current);
            }
            fire(activeTarget(), "keyup");
        }
        return "";
    }
    const keyCodes = {Tab:9, Enter:13, Escape:27, Space:32, ArrowLeft:37, ArrowUp:38, ArrowRight:39, ArrowDown:40};
    function press(el, gesture) {
        const shiftKey = gesture === "Shift+Tab";
        const code = shiftKey ? "Tab" : gesture;
        const key = code === "Space" ? " " : code;
        const dispatch = (target, type) => target.dispatchEvent(new KeyboardEvent(type, {
            key, code, shiftKey, keyCode:keyCodes[code], bubbles:true, cancelable:true
        }));
        const start = submissions();
        const current = () => activeTarget() === el && !navigating() && submissions() === start;
        const down = dispatch(el, "keydown");
        const type = el.type.toLowerCase();
        const button = el.tagName === "BUTTON" || (el.tagName === "INPUT" && ["button","submit","reset"].includes(type));
        const radio = el.tagName === "INPUT" && type === "radio";
        const checkbox = el.tagName === "INPUT" && type === "checkbox";
        if (down && current()) {
            if (key === "Escape") {
                const top = node(invoke("topModal"));
                if (top && top.closedBy !== "none") top.requestClose();
            } else if (key === "Tab" || (radio && key.startsWith("Arrow"))) {
                const next = node(invoke("step", el[nodeId], gesture));
                if (next && next !== el) {
                    next.focus();
                    if (key !== "Tab" && activeTarget() === next && !next.checked) next.click();
                }
            } else if (textField(el) && (key === "ArrowLeft" || key === "ArrowRight")) {
                const {start, end} = range(el);
                const left = key === "ArrowLeft";
                const pos = start === end ? stepCaret(el.value, start, left ? -1 : 1) : left ? start : end;
                setRange(el, pos, pos);
            } else if ((key === "Enter" || key === " ") && dispatch(el, "keypress") && current()) {
                const line = key === "Enter";
                const text = el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && blocksSubmit(type));
                if (text && !el.hasAttribute("readonly")) {
                    const inputType = line ? "insertLineBreak" : "insertText";
                    const data = line ? null : " ";
                    if (line && el.tagName === "INPUT") {
                        const before = Object.assign(new Event("beforeinput", {bubbles:true, cancelable:true}), {inputType, data});
                        if (el.dispatchEvent(before) && current()) implicitSubmit(el);
                    } else editSelection(el, data, inputType, current);
                } else if (line && (button || el.tagName === "A")) el.click();
                else if (line && (radio || checkbox || text)) implicitSubmit(el);
            }
        }
        const up = dispatch(activeTarget(), "keyup");
        if (down && up && key === " " && current() && (button || checkbox || (radio && !el.checked)))
            el.click();
    }
    return {KeyboardEvent, interact, press};
}
