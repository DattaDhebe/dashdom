({Event, EventTarget, DOMException, enqueue}, {WeakMap, Set}) => {
    // Cancellation runs before the abort event, independent of application
    // listeners (including stopImmediatePropagation and synthetic events).
    const signals = new WeakMap(), controllers = new WeakMap();
    function signalState(signal) {
        if (signal == null) return null;
        const state = signals.get(signal);
        if (!state) throw new TypeError("expected AbortSignal");
        return state;
    }
    function abortSignal(signal, reason) {
        const source = signals.get(signal);
        if (source.reason !== undefined) return;
        if (reason === undefined) reason = new DOMException("The operation was aborted.", "AbortError");
        const affected = [signal, ...source.dependents];
        for (const target of affected) {
            const state = signals.get(target);
            state.reason = reason;
            for (const parent of state.sources) parent.dependents.delete(target);
            state.sources.clear();
        }
        for (const target of affected) {
            const state = signals.get(target);
            for (const run of state.algorithms) run(reason);
            state.algorithms.clear();
            target.dispatchEvent(new Event("abort"));
        }
    }
    class AbortSignal extends EventTarget {
        constructor(key) {
            if (key !== signals) throw new TypeError("Illegal constructor");
            super();
            signals.set(this, {reason:undefined, algorithms:new Set(), sources:new Set(), dependents:new Set()});
            this.onabort = null;
        }
        get aborted() { return signals.get(this).reason !== undefined; }
        get reason() { return signals.get(this).reason; }
        throwIfAborted() {
            const {reason} = signals.get(this);
            if (reason !== undefined) throw reason;
        }
        static abort(reason) {
            const signal = new AbortSignal(signals);
            abortSignal(signal, reason);
            return signal;
        }
        static timeout(milliseconds) {
            const delay = Math.trunc(+milliseconds);
            if (!Number.isSafeInteger(delay) || delay < 0) throw new TypeError("invalid timeout");
            const signal = new AbortSignal(signals);
            enqueue({delay}, () => abortSignal(signal, new DOMException("The operation timed out.", "TimeoutError")));
            return signal;
        }
        static any(inputs) {
            const states = [];
            for (const input of inputs) {
                const state = signalState(input);
                if (!state) throw new TypeError("expected AbortSignal");
                states.push(state);
            }
            const aborted = states.find(state => state.reason !== undefined);
            if (aborted) return AbortSignal.abort(aborted.reason);
            const signal = new AbortSignal(signals), {sources} = signals.get(signal);
            for (const state of states) {
                if (state.sources.size) {
                    for (const parent of state.sources) sources.add(parent);
                } else sources.add(state);
            }
            for (const parent of sources) parent.dependents.add(signal);
            return signal;
        }
    }
    class AbortController {
        constructor() { controllers.set(this, new AbortSignal(signals)); }
        get signal() { return controllers.get(this); }
        abort(reason) { abortSignal(controllers.get(this), reason); }
    }
    return {AbortSignal, AbortController, signalState};
}
