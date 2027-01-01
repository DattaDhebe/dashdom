({invoke, node, nodeId, Event, URL, textField, editedByUser, isSubmit}, {WeakMap, define, keysOf}) => {
    const validationMessages = new WeakMap(), validityStates = new WeakMap(), validityFields = new WeakMap();
    const messages = {
        valueMissing:"Please fill out this field.",
        typeMismatch:"Please enter a valid value.",
        patternMismatch:"Please match the requested format.",
        tooLong:"Please shorten this text.",
        tooShort:"Please lengthen this text.",
        rangeUnderflow:"The value is below the minimum.",
        rangeOverflow:"The value is above the maximum.",
        stepMismatch:"Please enter a value matching the allowed step.",
        badInput:"Please enter a number."
    };
    function candidate(field) {
        const tag = field.tagName, type = field.type.toLowerCase();
        if (tag === "BUTTON" && !isSubmit(field)) return false;
        if (tag === "INPUT" && ["hidden", "button", "reset", "image"].includes(type)) return false;
        if ((tag === "INPUT" || tag === "TEXTAREA") && field.readOnly) return false;
        return ["BUTTON","INPUT","SELECT","TEXTAREA"].includes(tag) &&
            !invoke("fieldDisabled", field[nodeId]) && !field.closest("datalist");
    }
    function numeric(value) {
        if (!/^-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(value)) return NaN;
        const number = Number(value);
        return Number.isFinite(number) ? number : NaN;
    }
    function numericIssues(field, value, issues) {
        const n = numeric(value), min = numeric(field.min), max = numeric(field.max);
        issues.rangeUnderflow = n < min;
        issues.rangeOverflow = n > max;
        if (field.step.toLowerCase() === "any") return;
        const initial = numeric(field.getAttribute("value"));
        const base = Number.isFinite(min) ? min : Number.isFinite(initial) ? initial : 0;
        const step = numeric(field.step), units = (n - base) / (step > 0 ? step : 1);
        // Decimal steps such as 0.1 cannot be represented exactly.
        issues.stepMismatch = Math.abs(units - Math.round(units)) > 1e-8;
    }
    const emailAddress = /^[a-z0-9.!#$%&'*+\/=?^_\x60{|}~-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$/i;
    function textIssues(field, type, value, issues) {
        if (editedByUser.has(field)) {
            const min = field.getAttribute("minlength"), max = field.getAttribute("maxlength");
            issues.tooShort = /^\d+$/.test(min) && value.length < Number(min);
            issues.tooLong = /^\d+$/.test(max) && value.length > Number(max);
        }
        if (field.tagName !== "INPUT") return;
        const values = type === "email" && field.multiple ? value.split(",").map(v => v.trim()) : [value];
        if (type === "email") issues.typeMismatch = values.some(v => !emailAddress.test(v));
        if (type === "url") issues.typeMismatch = !URL.canParse(value);
        const pattern = field.getAttribute("pattern");
        if (pattern == null) return;
        if (pattern.length > 1024 || value.length > 8192) throw new RangeError("form pattern limit exceeded");
        let expression;
        try { expression = new RegExp("^(?:" + pattern + ")$", "u"); }
        catch { return; } // An invalid pattern imposes no constraint.
        issues.patternMismatch = values.some(v => !expression.test(v));
    }
    function validity(field) {
        const issues = {customError:validationMessages.has(field)};
        const tag = field.tagName, type = field.type.toLowerCase();
        if (tag === "INPUT" && type === "radio") {
            issues.valueMissing = invoke("radioMissing", field[nodeId]);
        } else if (tag === "SELECT") {
            issues.valueMissing = field.required && invoke("selectMissing", field[nodeId]);
        } else if (tag === "INPUT" && type === "checkbox") {
            issues.valueMissing = field.required && !field.checked;
        } else if (tag === "TEXTAREA" || (tag === "INPUT" && !["hidden","button","submit","reset","image","range","color"].includes(type))) {
            const value = field.value;
            issues.valueMissing = field.required && value === "" && candidate(field);
            if (value && tag === "INPUT" && type === "number") numericIssues(field, value, issues);
            else if (value && textField(field)) textIssues(field, type, value, issues);
        }
        issues.valid = !Object.values(issues).some(Boolean);
        return issues;
    }
    class ValidityState {
        constructor(token, field) {
            if (token !== validityFields) throw new TypeError("Illegal constructor");
            validityFields.set(this, field);
        }
    }
    // Keep one live ValidityState per control, including after form edits.
    function flag(key) {
        define(ValidityState.prototype, key, {__proto__:null,
            enumerable:true, get() { return !!validity(validityFields.get(this))[key]; }
        });
    }
    const keys = keysOf(messages);
    for (let i = 0; i < keys.length; i++) flag(keys[i]);
    flag("customError");
    flag("valid");
    function validate(subject, report) {
        const form = subject.tagName === "FORM";
        const fields = form ? invoke("fields", subject[nodeId]).map(node) : [subject];
        let valid = true, focus = null;
        for (const field of fields) {
            if ((form && field.form !== subject) || !candidate(field) || validity(field).valid) continue;
            valid = false;
            const unhandled = field.dispatchEvent(new Event("invalid", {cancelable:true}));
            if (report && unhandled && !focus && invoke("focusable", field[nodeId])) focus = field;
        }
        if (focus) focus.focus();
        return valid;
    }
    function state(field) {
        if (!validityStates.has(field)) validityStates.set(field, new ValidityState(validityFields, field));
        return validityStates.get(field);
    }
    function validationMessage(field) {
        if (!candidate(field)) return "";
        if (validationMessages.has(field)) return validationMessages.get(field);
        const issues = validity(field);
        for (let i = 0; i < keys.length; i++) {
            const key = keys[i];
            if (issues[key]) return messages[key];
        }
        return "";
    }
    function setCustomValidity(field, message) {
        message = String(message);
        if ((validationMessages.get(field) || "") === message) return;
        invoke("customValidity", field[nodeId], message);
        if (message) validationMessages.set(field, message);
        else validationMessages.delete(field);
    }
    return {ValidityState, numeric, state, validationMessage, setCustomValidity, candidate, validate};
}
