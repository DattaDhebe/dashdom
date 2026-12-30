// IndexedDB and dedicated workers share a bounded subset of structured
// cloning. Reject holes, cycles and aliases a JSON round trip would change.
fail => {
    "use strict";
    const stringify = JSON.stringify;
    return function copyRecord(value, options) {
        const transfer = Array.isArray(options) ? options : options?.transfer;
        if (transfer !== undefined && (!Array.isArray(transfer) || transfer.length))
            fail("NotSupportedError");
        const seen = new Set();
        let count = 0, size = 0;
        function check(item, depth) {
            if (++count > 512 || depth > 16) fail("QuotaExceededError");
            if (Object.is(item, -0)) fail("DataCloneError");
            if (typeof item === "string") size += item.length;
            else if (item !== null && typeof item !== "boolean" && !Number.isFinite(item)) {
                if (typeof item !== "object" || seen.has(item)) fail("DataCloneError");
                seen.add(item);
                const array = Array.isArray(item);
                if (!array && ![Object.prototype, null].includes(Object.getPrototypeOf(item)))
                    fail("DataCloneError");
                const fields = Object.keys(item);
                if (array && fields.length !== item.length) fail("DataCloneError");
                if (fields.length + count > 512) fail("QuotaExceededError");
                const copy = array ? [] : Object.create(null);
                for (const [i, field] of fields.entries()) {
                    if (array && field !== String(i)) fail("DataCloneError");
                    const desc = Object.getOwnPropertyDescriptor(item, field);
                    if (!("value" in desc)) fail("DataCloneError");
                    size += field.length;
                    if (size > 16384) fail("QuotaExceededError");
                    copy[field] = check(desc.value, depth + 1);
                }
                return copy;
            }
            if (size > 16384) fail("QuotaExceededError");
            return item;
        }
        const copy = check(value, 0);
        if (stringify(copy).length > 16384) fail("QuotaExceededError");
        return copy;
    };
}
