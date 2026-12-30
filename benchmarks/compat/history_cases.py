"""Local History API cases. All actual traversals stay between entries of this document."""
from web_api_cases import case


# DashDOM dispatches during the call. Other engines may deliver a later event.
# Subscribe first, including the failure deadline, and never retry a traversal.
EVENT = """
    const observe = (type, action) => new Promise((resolve, reject) => {
        const cleanup = () => {
            clearTimeout(timer);
            window.removeEventListener(type, receive);
        };
        const receive = event => { cleanup(); resolve(event); };
        const timer = setTimeout(() => { cleanup(); reject(new Error("event timeout")); }, 1200);
        window.addEventListener(type, receive);
        try { action(); } catch (error) { cleanup(); reject(error); }
    });
"""

PAIR = EVENT + """
    const start = location.href, count = history.length;
    history.replaceState({view:"list"}, "", start);
    history.pushState({view:"detail"}, "", start);
    if (history.length !== count + 1) throw new Error("missing local entry");
"""


def cases():
    yield case("history-router", [True, True, "detail", "summary", 1, True], """
        const prior = History.prototype.pushState, calls = [], start = location.href;
        const count = history.length;
        History.prototype.pushState = function(state, ...rest) {
            calls.push(state.view);
            return prior.call(this, state, ...rest);
        };
        try {
            history.pushState({view:"detail"}, "", start);
            History.prototype.replaceState.call(history, {view:"summary"}, "", start);
        } finally {
            History.prototype.pushState = prior;
        }
        return [history instanceof History, Object.getPrototypeOf(history) === History.prototype,
                ...calls, history.state.view, history.length - count, location.href === start];
    """)
    yield case("history-live-state", [True, True, "north", True, "east", True], """
        const route = {filters:{station:"north"}};
        history.replaceState(route, "");
        route.filters.station = "south";
        const active = history.state, captured = active.filters.station;
        active.filters.station = "east";
        const result = [active !== route, active.filters !== route.filters, captured,
                        active === history.state, history.state.filters.station];
        history.replaceState({filters:{station:"west"}}, "");
        return [...result, active !== history.state];
    """)
    yield case("history-rejected-state", [True, True, True, True, "list"], """
        const count = history.length, start = location.href;
        history.replaceState({view:"list"}, "");
        const active = history.state;
        const rejectedWrite = thrown(() => history.pushState({callback:() => 1}, ""));
        return [rejectedWrite !== "none", history.state === active, history.length === count,
                location.href === start, history.state.view];
    """)
    yield case("history-event-constructors", [True, True, True, None, True, "old", "new"], """
        const route = {key:3};
        const event = new PopStateEvent("popstate", {state:route});
        const change = new HashChangeEvent("hashchange", {oldURL:"old", newURL:"new"});
        let same = false;
        window.addEventListener("popstate", e => { same = e.state === route; }, {once:true});
        window.dispatchEvent(event);
        return [event instanceof Event, event instanceof PopStateEvent, same,
                new PopStateEvent("popstate").state, change instanceof Event, change.oldURL, change.newURL];
    """)
    yield case("history-back", [True, True, True, "list", True, True], PAIR + """
        const previous = history.state;
        const event = await observe("popstate", () => history.back());
        return [event instanceof PopStateEvent, event.state === history.state,
                previous !== history.state, event.state.view,
                document.querySelector("main") === root, location.href === start];
    """)
    yield case("history-forward", ["list", "detail", True, True, 1], PAIR + """
        const back = await observe("popstate", () => history.go(-1));
        const forward = await observe("popstate", () => history.forward());
        return [back.state.view, forward.state.view, forward instanceof PopStateEvent,
                forward.state === history.state, history.length - count];
    """)
    yield case("history-nested-fragment", [True, "#tab#one", "#tab#two", True], EVENT + """
        const start = location.href;
        const event = await observe("hashchange", () => {
            // Restore the fixture URL synchronously, before the runner checks it.
            history.replaceState(null, "", "#tab#one");
            try { location.hash = "tab#two"; }
            finally { history.replaceState(null, "", start); }
        });
        return [event instanceof HashChangeEvent, event.oldURL.slice(start.length),
                event.newURL.slice(start.length), location.href === start];
    """)
    yield case("history-scroll-mode", ["manual", "auto", "manual", True], EVENT + """
        const count = history.length, start = location.href;
        history.scrollRestoration = "manual";
        history.pushState({view:"preview"}, "", start);
        if (history.length !== count + 1) throw new Error("missing local entry");
        const inherited = history.scrollRestoration;
        history.scrollRestoration = "auto";
        history.replaceState({view:"detail"}, "", start);
        const changed = history.scrollRestoration;
        await observe("popstate", () => history.back());
        return [inherited, changed, history.scrollRestoration, location.href === start];
    """)
