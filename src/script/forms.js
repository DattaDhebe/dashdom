({Event, HTMLElement, Pairs, URLSearchParams, DOMException, isSubmit, observing, rejectObservation,
    onActivePage, invoke, nodeId, node, dialogs, href, navigate}, {WeakSet}) => {
    class SubmitEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            this.submitter = init.submitter ?? null;
        }
    }
    class FormDataEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            if (!(init.formData instanceof FormData)) throw new TypeError("expected form data");
            this.formData = init.formData;
        }
    }
    function checkSubmitter(form, submitter) {
        if (!(form instanceof HTMLElement) || form.tagName !== "FORM") throw new TypeError("expected a form");
        if (submitter == null) return;
        if (!(submitter instanceof HTMLElement) || !isSubmit(submitter)) throw new TypeError("expected a submit button");
        if (submitter.form !== form) throw new DOMException("Submitter belongs to another form", "NotFoundError");
    }
    function submitForm(form, submitter) {
        if (observing) { rejectObservation(); return; }
        if (!onActivePage(form) || constructingForms.has(form)) return;
        if ((submitter?.formMethod || form.method) === "dialog") {
            const dialog = form.closest("dialog");
            if (dialog && dialog instanceof dialogs().HTMLDialogElement) dialog.close(submitter?.value);
            return;
        }
        const params = new URLSearchParams();
        const normalize = s => s.replace(/\r\n?|\n/g, "\r\n");
        for (const [key, value] of new FormData(form, submitter))
            params.append(normalize(key), normalize(value));
        const method = submitter?.formMethod || form.method;
        if (!onActivePage(form) || method === "dialog") return;
        const override = submitter?.getAttribute("formaction") ?? form.getAttribute("action");
        const action = invoke("resolveURL", -1, override || href());
        const post = method === "post", body = params.toString();
        const hash = action.includes("#") ? action.slice(action.indexOf("#")) : "";
        navigate({url:post ? action : action.split(/[?#]/)[0] + "?" + body + hash,
                      post, body:post ? body : "", content_type:"application/x-www-form-urlencoded", form:true});
    }
    const constructingForms = new WeakSet();
    class FormData extends Pairs {
        constructor(form, submitter) {
            super();
            if (form === undefined) return;
            checkSubmitter(form, submitter);
            if (constructingForms.has(form)) throw new DOMException("Already constructing form data", "InvalidStateError");
            constructingForms.add(form);
            try {
                for (const field of invoke("fields", form[nodeId]).map(node)) {
                    const type = field.type.toLowerCase();
                    if (invoke("fieldDisabled", field[nodeId]) || field.closest("datalist")) continue;
                    if (field.tagName === "INPUT" && type === "image" && field === submitter) {
                        const prefix = field.name ? field.name + "." : "";
                        this.append(prefix + "x", "0");
                        this.append(prefix + "y", "0");
                        continue;
                    }
                    if (!field.name || ["file","reset","button","image"].includes(type)) continue;
                    if ((field.tagName === "BUTTON" || type === "submit") && field !== submitter) continue;
                    if ((type === "checkbox" || type === "radio") && !field.checked) continue;
                    if (field.tagName === "SELECT") {
                        for (const index of invoke("options", field[nodeId], "enabled"))
                            this.append(field.name, node(index).value);
                    } else this.append(field.name, field.value);
                }
                form.dispatchEvent(new FormDataEvent("formdata", {bubbles:true, formData:this}));
            } finally { constructingForms.delete(form); }
        }
    }
    return {FormData, SubmitEvent, FormDataEvent, checkSubmitter, constructingForms, submitForm};
}
