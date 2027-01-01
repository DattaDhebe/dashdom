({HTMLElement, invoke, nodeId, urlParts, urlOperation}, {define, defineMany, stringify}) => {
    class HTMLAnchorElement extends HTMLElement {}
    class HTMLAreaElement extends HTMLElement {}
    // Hyperlinks share the URL parser but have no independent URL state.
    // Only a successful component write turns a relative href into an absolute one.
    function install(prototype) {
        defineMany(prototype, {
            toString: {__proto__:null, enumerable:true, configurable:true, writable:true,
                value() { return invoke("href", this[nodeId]); }},
            origin: {__proto__:null, enumerable:true, configurable:true,
                get() { return invoke("href", this[nodeId], "fields")?.origin ?? ""; }}
        });
        for (let i = 0; i < urlParts.length; i++) {
            const key = urlParts[i];
            define(prototype, key, {__proto__:null,
                enumerable:true, configurable:true,
                get() {
                    const fields = invoke("href", this[nodeId], "fields");
                    return fields?.[key] ?? (key === "protocol" ? ":" : "");
                },
                set(value) {
                    const text = `${value}`;
                    const fields = invoke("href", this[nodeId], "fields");
                    if (!fields) return;
                    if ((key === "username" || key === "password" || key === "port") &&
                        (!fields.hostname || fields.protocol === "file:")) return;
                    // Opaque paths cannot be replaced and have no host.
                    if ((key === "host" || key === "hostname" || key === "pathname") &&
                        fields.href[fields.protocol.length] !== "/") return;
                    const next = urlOperation("setURL", fields.href, stringify([key, text]));
                    invoke("set", this[nodeId], "href", next.href);
                }
            });
        }
    }
    install(HTMLAnchorElement.prototype);
    install(HTMLAreaElement.prototype);
    return {HTMLAnchorElement, HTMLAreaElement};
}
