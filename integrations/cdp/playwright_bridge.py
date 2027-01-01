"""Connect Playwright to a local DashDOM MCP process over a limited CDP endpoint."""

import argparse
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import secrets
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "isolation"))
import bridge
from dashdom import DashDOMError
from frames import FrameTree
from isolated_worker import Worker
from locators import LocatorRuntime, LocatorError


# These initialization requests set up domains with no rendering or downloads.
# They cannot grant permissions, intercept traffic, run client code or write files.
INITIALIZERS = {
    "Page.enable", "Page.setLifecycleEventsEnabled", "Page.setFontFamilies",
    "Log.enable", "Runtime.runIfWaitingForDebugger",
    "Inspector.enable", "Emulation.setFocusEmulationEnabled",
    "Emulation.setEmulatedMedia", "Emulation.setDeviceMetricsOverride",
    "Emulation.setVisibleSize", "Target.setAutoAttach",
}
PAGING = {"offset", "limit", "revision"}
CONTROL = {"target", "element_ref", "revision"}
TOOLS = {
    "DashDOM.text": ("dashdom_text", PAGING | {"query"}, {}),
    "DashDOM.article": ("dashdom_article", PAGING, {}),
    "DashDOM.table": ("dashdom_table", PAGING | {"index"}, {}),
    "DashDOM.controls": ("dashdom_controls", PAGING | {"role", "name"}, {}),
    "DashDOM.extract": ("dashdom_extract", {"selector", "limit"}, {"text_only": True}),
    "DashDOM.wait": ("dashdom_wait", {"selector", "text", "timeout_ms", "idle_ms"}, {"view": "text"}),
    "DashDOM.click": ("dashdom_click", CONTROL, {"view": "text"}),
    "DashDOM.fill": ("dashdom_fill", CONTROL | {"value"}, {"view": "text"}),
    "DashDOM.select": ("dashdom_select", CONTROL | {"values"}, {"view": "text"}),
    "DashDOM.press": ("dashdom_press", CONTROL | {"key"}, {"view": "text"}),
    "DashDOM.interact": ("dashdom_interact", CONTROL | {"action", "text"}, {"view": "text"}),
    "DashDOM.back": ("dashdom_go_back", set(), {}),
    "DashDOM.forward": ("dashdom_go_forward", set(), {}),
}


class ProtocolError(Exception):
    """Only fixed, non-sensitive messages may cross the protocol boundary."""


def require(condition):
    if not condition:
        raise ProtocolError("Unsupported parameters")


def identifier():
    return secrets.token_hex(12)


def read_expression(declaration):
    # Playwright 1.66 wraps title() and evaluate() in a utility function.
    # Decode only the serialized expression. Never execute any part of the wrapper.
    prefix = "(utilityScript, ...handles) => utilityScript.evaluate("
    require(isinstance(declaration, str) and declaration.startswith(prefix))
    mode, returns, rest = declaration[len(prefix):].split(", ", 2)
    require(mode in ("true", "false", "undefined") and returns == "true")
    expression, end = json.JSONDecoder().raw_decode(rest)
    require(isinstance(expression, str) and rest[end:] in (
        ", [], handles)", ', [{"v":"undefined"}], handles)', ', [{"v":"null"}], handles)'))
    return expression.removeprefix("() => ")


class Document:
    """One isolated MCP tab per document in a flat CDP page session."""

    def __init__(self, browser, context, worker, *, parent=None):
        self.target = identifier()
        self.parent = parent
        self.depth = parent.depth + 1 if parent else 0
        self.children = {}
        self.session = parent.session if parent else identifier()
        self.context = context
        self.worker = worker
        self.tree = parent.tree if parent else FrameTree(self)
        self.tab = worker.tab(self.target)
        self.browser = browser
        self.url = "about:blank"
        self.loader = identifier()
        self.world = parent.world if parent else None
        self.epoch = self.tree.epoch()
        self.javascript = parent.javascript if parent else True
        self.locators = LocatorRuntime(self)
        self.history_supported = any(t["name"] == "dashdom_history" for t in worker.tools)
        properties = {t["name"]: t.get("inputSchema", {}).get("properties", {}) for t in worker.tools}
        self.trace_redirects = "redirects" in properties.get("dashdom_history", {})
        self.observe_routes = "document_url" in properties.get("dashdom_network", {})
        self.read_markup = "locator_markup" in properties.get("dashdom_extract", {})
        self.read_shadow = "locator_shadow" in properties.get("dashdom_extract", {})
        self.read_focus = "locator_focus" in properties.get("dashdom_extract", {})
        self.popup_supported = ("capture_popup" in properties.get("dashdom_click", {})
                                and "frame_origin" in properties.get("dashdom_navigate", {})
                                and self.history_supported)
        self.opener_id = None
        self.popup_load = None
        self.gesture_load = None
        self.navigation_load = None
        self.document_id = None
        self.history_ids = {}
        self.next_history_id = 1
        self.commands = asyncio.Queue(maxsize=32)
        self.runner = None
        self.network_supported = any(t["name"] == "dashdom_network" for t in worker.tools)
        self.network_enabled = parent.network_enabled if parent else False
        self.poll_network = False
        self.cursor = 0

    def enqueue(self, reply, method, params):
        # Every attached CDP session for this target shares one FIFO. Browser
        # control and other pages keep progressing while this worker blocks.
        if self.commands.full() or self.browser.pending >= 64:
            raise ProtocolError("Too many pending page operations")
        self.commands.put_nowait((reply, method, params))
        self.browser.pending += 1
        if self.runner is None:
            self.runner = asyncio.create_task(self.run())

    async def run(self):
        try:
            delay = 0.025
            while True:
                if self.tree.polling() and self.commands.empty():
                    try:
                        command = await asyncio.wait_for(self.commands.get(), delay)
                    except asyncio.TimeoutError:
                        await self.tree.network_events()
                        delay = min(0.25, delay * 2)
                        continue
                else:
                    command = await self.commands.get()
                try:
                    await self.browser.execute(*command)
                    if self.navigation_load is not None:
                        target, self.navigation_load = self.navigation_load, None
                        await target.finish_load()
                    if self.gesture_load is not None:
                        target, load, retired = self.gesture_load
                        self.gesture_load = None
                        await target.commit_load(*load, network=False, retired=retired)
                finally:
                    self.browser.pending -= 1
                if self.tree.polling():
                    await self.tree.network_events()
                    delay = 0.025
        except bridge.ConnectionClosed:
            pass
        except Exception:
            # Never leave a live connection waiting for replies from a dead queue.
            await self.browser.ws.close(1011, "Page worker failed")

    async def close(self):
        if self.runner is not None:
            self.runner.cancel()
            await asyncio.gather(self.runner, return_exceptions=True)
        self.browser.pending -= self.commands.qsize()
        await asyncio.to_thread(self.worker.close)

    async def network_events(self):
        self.poll_network = False
        if self.document_id is None:
            return
        try:
            options = {"document_url": True} if self.observe_routes else {}
            data = await asyncio.to_thread(self.tab.call, "dashdom_network",
                                           document_id=self.document_id, after=self.cursor, **options)
        except (DashDOMError, ValueError, OSError, TimeoutError):
            # A failed document may no longer be readable. Never replay the
            # action which triggered this optional observation.
            return
        self.cursor = data["cursor"]
        self.poll_network = data["scheduled"]
        if "document_url" in data:
            await self.update_url(data["document_url"])
        if "document_revision" in data and data["document_revision"] != self.frame_revision:
            await self.tree.refresh(self)
        for event in data["events"]:
            request_id = identifier()
            common = dict(requestId=request_id, loaderId=self.loader,
                          frameId=self.target, type=event["kind"])
            await self.emit("Network.requestWillBeSent", **common,
                            timestamp=time.monotonic(), wallTime=time.time(),
                            documentURL=self.url, initiator=dict(type="other"),
                            request=dict(url=event["url"], method=event["method"], headers={}))
            if event["status"] is None:
                await self.emit("Network.loadingFailed", requestId=request_id,
                                type=event["kind"], timestamp=time.monotonic(),
                                canceled=event["cancelled"], errorText="Request failed")
            else:
                await self.emit("Network.responseReceived", **common, timestamp=time.monotonic(),
                                hasExtraInfo=False, response=dict(url=event["url"], status=event["status"],
                                                                  statusText="", headers={}))
                await self.emit("Network.loadingFinished", requestId=request_id,
                                timestamp=time.monotonic(), encodedDataLength=0)

    def info(self):
        info = dict(type="page", targetId=self.target, title="", url=self.url, attached=True,
                    canAccessOpener=False, browserContextId=self.context)
        # Associate Playwright's page event without exposing a window handle to scripts.
        if self.opener_id and self.opener_id in self.browser.pages:
            info["openerId"] = self.opener_id
        return info

    def frame(self):
        metadata = dict(id=self.target, loaderId=self.loader, url=self.url, mimeType="text/html")
        if self.parent:
            metadata.update(parentId=self.parent.target, name=self.source["name"])
        return metadata

    def frame_tree(self):
        result = dict(frame=self.frame())
        if self.children:
            result["childFrames"] = [child.frame_tree() for child in self.children.values()]
        return result

    async def emit(self, method, **params):
        await self.browser.send(sessionId=self.session, method=method, params=params)
        # A client can attach to the page explicitly instead of using the
        # auto-attached Playwright session. Only fan out Page events to
        # explicitly enabled sessions on this same target.
        if method.startswith("Page."):
            for sid in tuple(self.browser.page_events):
                if sid != self.session and self.browser.sessions.get(sid) is self.tree.root:
                    await self.browser.send(sessionId=sid, method=method, params=params)

    async def execution_context(self, main):
        number = self.epoch if main else self.epoch + 1
        context = dict(id=number, origin="", name="" if main else self.world,
                       auxData=dict(frameId=self.target, isDefault=main))
        await self.emit("Runtime.executionContextCreated", context=context)
        return number

    async def call(self, tool, /, **params):
        if tool == "dashdom_history" and self.trace_redirects:
            params["redirects"] = True
        gesture = tool in ("dashdom_fill", "dashdom_select", "dashdom_interact",
                           "dashdom_press", "dashdom_click")
        traversal = tool in ("dashdom_go_back", "dashdom_go_forward")
        if self.network_enabled and (gesture or traversal or tool in (
            "dashdom_navigate", "dashdom_history", "dashdom_wait",
        )):
            self.poll_network = True
        if self.history_supported and (gesture or traversal):
            # Capture the target even in a child where new popups are
            # unsupported. Otherwise a _blank link could replace the child.
            capture = tool == "dashdom_click" and self.popup_supported
            if self.parent and tool == "dashdom_click" and not capture:
                raise ProtocolError("Child clicks require a worker with popup capture")
            if capture:
                params["capture_popup"] = True
            started, wall_time = time.monotonic(), time.time()
            result = await asyncio.to_thread(self.tab.call, tool, **params)
            popup = result.pop("popup_url", None) if capture else None
            # Any gesture can submit a form, including a same-URL POST from
            # an input or change handler. Check history without replaying it.
            # Only explicit history traversal has a known GET request.
            current = await self.call("dashdom_history")
            if current["document_id"] != self.document_id:
                if tool in ("dashdom_fill", "dashdom_select", "dashdom_interact"):
                    # Editing and dispatch callbacks run in the old execution
                    # context. Destroying it before the CDP reply would make
                    # Playwright retry the completed action (including POST).
                    # Retire descendant handles now. Keep blocking worker I/O
                    # out of the interval between the reply and publishing
                    # the replacement contexts, where a read can still race.
                    retired = []
                    for child in list(self.children.values()):
                        await self.tree.detach(child, retired=retired)
                    self.tree.root.gesture_load = (self, (current, started, wall_time), retired)
                else:
                    await self.commit_load(current, started, wall_time, network=traversal)
            else:
                await self.tree.refresh(self)
                if popup and not self.parent and not self.opener_id:
                    await self.browser.popup(self, popup)
            return result
        result = await asyncio.to_thread(self.tab.call, tool, **params)
        if gesture or tool == "dashdom_wait":
            await self.tree.refresh(self)
        return result

    async def navigate(self, params, *, reply_at_commit=False):
        require(params.keys() <= {"url", "frameId", "referrer", "referrerPolicy"})
        require(bridge.valid_url(params.get("url")) and not params.get("referrer"))
        require(params.get("frameId", self.target) == self.target)
        started, wall_time = time.monotonic(), time.time()
        try:
            options = {}
            if self.parent and self.document_id is None:
                options["frame_origin"] = self.tree.origin(self.parent.url)
            data = await self.call("dashdom_navigate", url=params["url"], javascript=self.javascript, **options)
        except (DashDOMError, ValueError, TimeoutError):
            return dict(frameId=self.target, errorText="Navigation blocked or failed")
        if self.history_supported:
            data = await self.call("dashdom_history")
            if data["document_id"] == self.document_id:
                await self.update_url(data["url"], force=True)
                return dict(frameId=self.target)
        await self.commit_load(data, started, wall_time, reply_at_commit=reply_at_commit)
        return dict(frameId=self.target, loaderId=self.loader)

    async def commit_load(self, data, started, wall_time, *, network=True, retired=(),
                          reply_at_commit=False):
        await self.tree.before_load(self)
        self.document_id = data.get("document_id")
        self.cursor = 0
        self.url, self.loader = data["url"], identifier()
        if not self.parent:
            await self.browser.target_event("targetInfoChanged", self)
        self.epoch = self.tree.epoch()
        self.locators = LocatorRuntime(self)
        # Playwright associates goto() with the document via matching loader
        # and request IDs. Each redirect starts another request under that ID.
        # Only expose the engine's filtered URLs and actual HTTP statuses.
        if network:
            document = dict(requestId=self.loader, loaderId=self.loader,
                            frameId=self.target, type="Document")
            previous = {}
            for hop in [*data.get("redirects", []), data]:
                url = hop["url"]
                await self.emit("Network.requestWillBeSent", **document, timestamp=started, wallTime=wall_time,
                                documentURL=url, initiator=dict(type="other"),
                                request=dict(url=url, method="GET", headers={}), **previous)
                previous = dict(redirectHasExtraInfo=False, redirectResponse=dict(
                    url=url, status=hop["status"], statusText="", headers={}))
            await self.emit("Network.responseReceived", **document, timestamp=time.monotonic(),
                            hasExtraInfo=False, response=dict(url=self.url, status=data["status"],
                                                              statusText="", headers={}))
        if not self.parent:
            await self.emit("Runtime.executionContextsCleared")
        await self.emit("Page.frameNavigated", frame=self.frame(), type="Navigation")
        if network:
            await self.emit("Network.loadingFinished", requestId=self.loader,
                            timestamp=time.monotonic(), encodedDataLength=0)
        await self.execution_context(True)
        if self.world:
            await self.execution_context(False)
        # Release old sessions before any replacements can consume their
        # slots. A disconnect closes the owning worker and all its sessions.
        for tab in retired:
            await asyncio.to_thread(tab.close)
        if reply_at_commit:
            # Page.navigate acknowledges the committed loader. Finish on this
            # same FIFO after the reply, before any subsequent page command.
            # Child discovery has no CDP caller and must finish inline.
            self.tree.root.navigation_load = self
            return
        await self.finish_load()

    async def finish_load(self):
        await self.tree.refresh(self)
        if self.poll_network:
            await self.network_events()
        for name in ("DOMContentLoaded", "load"):
            await self.emit("Page.lifecycleEvent", name=name, frameId=self.target,
                            loaderId=self.loader, timestamp=time.monotonic())
        if not self.parent:
            await self.emit("Page.loadEventFired", timestamp=time.monotonic())

    async def history(self, method, params):
        if not self.history_supported:
            raise ProtocolError("Navigation history requires dashdom_history")
        if method == "Page.getNavigationHistory":
            require(not params)
            if self.url == "about:blank":
                return dict(currentIndex=0, entries=[dict(id=0, url=self.url, userTypedURL="",
                                                          title="", transitionType="auto_toplevel")])
            data = await self.call("dashdom_history")
            # CDP requires small integer IDs. Keep only the current journal
            # and never reuse an ID for a newly branched or evicted entry.
            entries, ids = [], {}
            for entry in data["entries"]:
                number = self.history_ids.get(entry["id"])
                if number is None:
                    number = self.next_history_id
                    self.next_history_id += 1
                ids[entry["id"]] = number
                entries.append(dict(id=number, url=entry["url"], userTypedURL="",
                                    title="", transitionType="auto_toplevel"))
            self.history_ids = ids
            await self.update_url(data["url"])
            return dict(currentIndex=data["current_index"], entries=entries)

        if method == "Page.reload":
            require(not params and self.url != "about:blank")
            action = dict(action="reload")
        else:
            require(params.keys() == {"entryId"} and type(params["entryId"]) is int)
            entry_id = next((k for k, v in self.history_ids.items() if v == params["entryId"]), None)
            require(entry_id is not None)
            action = dict(action="go", entry_id=entry_id)

        started, wall_time = time.monotonic(), time.time()
        data = await self.call("dashdom_history", **action)
        if data["document_id"] == self.document_id:
            # Distinct pushState entries may have the exact same URL.
            await self.update_url(data["url"], force=True)
        else:
            await self.commit_load(data, started, wall_time)
        return {}

    async def read(self, expression):
        if not isinstance(expression, str) or expression not in bridge.READS:
            raise ProtocolError("Only bounded document reads are supported")
        if self.url == "about:blank":
            data = dict(title="", text="", url=self.url)
        else:
            data = await self.call("dashdom_snapshot")
            await self.update_url(data["url"])
        return dict(result=dict(type="string", value=data[bridge.READS[expression]]))

    async def update_url(self, url, *, force=False):
        if self.tree.root.gesture_load is not None:
            # The pending full navigation will publish the new URL.
            return
        if force or url != self.url:
            self.url = url
            if not self.parent:
                await self.browser.target_event("targetInfoChanged", self)
            await self.emit("Page.navigatedWithinDocument", frameId=self.target, url=url)

    async def handle(self, method, params):
        if not self.parent:
            if method == "DOM.getFrameOwner":
                return self.tree.owner(params.get("frameId"))
            target = self.tree.target(method, params)
            if target is not self:
                return await target.handle(method, params)
        if method == "Network.enable":
            for doc in self.tree.documents.values():
                doc.network_enabled = doc.poll_network = doc.network_supported
            return {}
        if method == "Runtime.runIfWaitingForDebugger" and self.popup_load is not None:
            # Send the verified navigation once the client has enabled its domains.
            load, self.popup_load = self.popup_load, None
            await self.commit_load(*load)
            return {}
        if method in INITIALIZERS:
            return {}
        result = await self.locators.dispatch(method, params)
        if result is not None:
            return result
        if method == "Page.getFrameTree":
            return dict(frameTree=self.frame_tree())
        if method == "Page.navigate":
            return await self.navigate(params, reply_at_commit=True)
        if method in ("Page.getNavigationHistory", "Page.navigateToHistoryEntry", "Page.reload"):
            return await self.history(method, params)
        if method == "Emulation.setScriptExecutionDisabled":
            require(type(params.get("value")) is bool)
            self.javascript = not params["value"]
            return {}
        if method == "Runtime.enable":
            await self.execution_context(True)
            return {}
        if method == "Page.addScriptToEvaluateOnNewDocument":
            require(params.get("source") == "" and isinstance(params.get("worldName"), str))
            self.world = params["worldName"]
            return dict(identifier="utility")
        if method == "Page.createIsolatedWorld":
            require(params.get("frameId") == self.target and params.get("worldName") == self.world)
            return dict(executionContextId=await self.execution_context(False))
        if method == "Runtime.evaluate":
            expression = params.get("expression")
            if (isinstance(expression, str) and "new (module.exports.UtilityScript())" in expression
                    and params.get("contextId") in (self.epoch, self.epoch + 1)):
                # Opaque marker only. Playwright's injected JavaScript never runs.
                return dict(result=dict(type="object", objectId=self.loader))
            return await self.read(expression)
        if method == "Runtime.callFunctionOn":
            require(params.get("objectId") == self.loader and params.get("returnByValue") is True
                    and params.get("arguments") == [{"objectId": self.loader}])
            return await self.read(read_expression(params.get("functionDeclaration")))
        if method in TOOLS:
            tool, fields, options = TOOLS[method]
            require(params.keys() <= fields)
            data = await self.call(tool, **params, **options)
            await self.update_url(data["url"])
            if method in ("DashDOM.back", "DashDOM.forward"):
                # Native history tools return full snapshots including editable controls.
                return {key: data[key] for key in ("url", "title", "revision", "text")}
            return data
        raise ProtocolError("Unsupported page method")


class Browser:
    def __init__(self, spawn, version, ws):
        self.spawn = spawn
        self.product = f"DashDOM/{version}"
        self.ws = ws
        self.contexts = {"default"}
        self.pages = {}
        self.sessions = {}
        self.parents = {}
        self.discover = False
        self.page_events = set()
        self.pending = 0
        self.opening = 0

    async def send(self, **fields):
        await self.ws.send(json.dumps(fields))

    async def target_event(self, event, page):
        if self.discover:
            params = dict(targetId=page.target) if event == "targetDestroyed" else dict(targetInfo=page.info())
            await self.send(method="Target." + event, params=params)

    async def popup(self, opener, url):
        if (not bridge.valid_url(url) or len(url) > 2048 or urlsplit(url).query
                or "=" in urlsplit(url).fragment or opener.tree.origin(url) != opener.tree.origin(opener.url)
                or sum(page.opener_id == opener.target for page in self.pages.values()) >= 4):
            return
        try:
            async with asyncio.timeout(8):
                await self.new_target(opener.context, opener, url)
        except (DashDOMError, OSError, ProtocolError, ValueError, TimeoutError):
            # A blocked popup never retries the triggering click or navigates its opener.
            return

    async def new_target(self, context, opener=None, url=None):
        # Reserve a slot before spawning. Other pages can be processing a
        # popup concurrently, even while Target.createTarget is in progress.
        require(context in self.contexts and len(self.pages) + self.opening < 32)
        self.opening += 1
        worker = None
        try:
            spawn = asyncio.create_task(asyncio.to_thread(self.spawn))
            try:
                worker = await asyncio.shield(spawn)
            except asyncio.CancelledError:
                # A thread already starting a child process cannot be cancelled.
                worker = await spawn
                raise
            page = Document(self, context, worker)
            if opener is not None:
                require(page.popup_supported and self.pages.get(opener.target) is opener)
                page.opener_id = opener.target
                page.javascript = opener.javascript
                origin = opener.tree.origin(opener.url)
                started, wall_time = time.monotonic(), time.time()
                # The new process owns fresh cookies and storage. Pin the first
                # request, redirects and all subsequent navigation in the engine.
                await page.call("dashdom_navigate", url=url, javascript=page.javascript,
                                frame_origin=origin, view="summary")
                history = await page.call("dashdom_history")
                require(bridge.valid_url(history["url"]) and page.tree.origin(history["url"]) == origin)
                page.url = history["url"]
                page.popup_load = (history, started, wall_time)
            require(context in self.contexts)
            self.pages[page.target] = page
            self.sessions[page.session] = page
            try:
                await self.target_event("targetCreated", page)
                await self.send(method="Target.attachedToTarget",
                                params=dict(sessionId=page.session, targetInfo=page.info(), waitingForDebugger=False))
            except BaseException:
                # Timeouts and disconnects during notification must release the slot.
                self.pages.pop(page.target, None)
                self.sessions.pop(page.session, None)
                raise
            worker = None  # Browser.close_page now owns cleanup.
            return dict(targetId=page.target)
        finally:
            self.opening -= 1
            if worker is not None:
                await asyncio.to_thread(worker.close)

    async def close_page(self, page):
        await page.close()
        del self.pages[page.target]
        for session, owner in list(self.sessions.items()):
            if owner is page:
                del self.sessions[session]
                self.page_events.discard(session)
                parent = self.parents.pop(session, None)
                await self.send(method="Target.detachedFromTarget",
                                params=dict(sessionId=session, targetId=page.target),
                                **({"sessionId": parent} if parent else {}))
        await self.target_event("targetDestroyed", page)

    async def handle(self, method, params, session):
        if session is not None:
            require(session in self.sessions)
            page = self.sessions[session]
            if page is not None:
                if method == "Page.enable" and session != page.session:
                    self.page_events.add(session)
                return await page.handle(method, params)
        if method == "Target.setDiscoverTargets":
            require(session is None and params.keys() == {"discover"} and type(params["discover"]) is bool)
            if params["discover"] != self.discover:
                self.discover = params["discover"]
                if self.discover:
                    for page in list(self.pages.values()):
                        await self.target_event("targetCreated", page)
            return {}
        if method == "Browser.getVersion":
            return dict(protocolVersion="1.3", product=self.product, userAgent="Headless " + self.product,
                        revision="unknown", jsVersion="QuickJS")
        if method in ("Target.setAutoAttach", "Browser.setDownloadBehavior"):
            return {}
        if method == "Target.getTargetInfo":
            if "targetId" in params:
                return dict(targetInfo=self.pages[params["targetId"]].info())
            return dict(targetInfo=dict(type="browser", targetId="browser", url="", title=self.product,
                                        attached=True, canAccessOpener=False))
        if method == "Target.getTargets":
            return dict(targetInfos=[page.info() for page in self.pages.values()])
        if method == "Target.createBrowserContext":
            require(len(self.contexts) <= 32 and params.keys() <= {"disposeOnDetach"})
            context = identifier()
            self.contexts.add(context)
            return dict(browserContextId=context)
        if method == "Target.disposeBrowserContext":
            context = params["browserContextId"]
            require(context in self.contexts and context != "default")
            self.contexts.remove(context)
            for page in list(self.pages.values()):
                if page.context == context:
                    await self.close_page(page)
            return {}
        if method == "Target.createTarget":
            require(params.get("url") == "about:blank")
            return await self.new_target(params.get("browserContextId", "default"))
        if method == "Target.closeTarget":
            await self.close_page(self.pages[params["targetId"]])
            return dict(success=True)
        if method in ("Target.attachToBrowserTarget", "Target.attachToTarget"):
            require(len(self.parents) < 64)
            page = self.pages[params["targetId"]] if method == "Target.attachToTarget" else None
            sid = identifier()
            self.parents[sid] = session
            self.sessions[sid] = page
            return dict(sessionId=sid)
        if method == "Target.detachFromTarget":
            sid = params["sessionId"]
            require(sid in self.parents and self.parents[sid] == session)
            del self.sessions[sid], self.parents[sid]
            self.page_events.discard(sid)
            return {}
        raise ProtocolError("Unsupported browser method")

    async def dispatch(self, message):
        reply = {"id": None}
        try:
            request = json.loads(message)
            require(isinstance(request, dict) and type(request.get("id")) is int
                    and 0 <= request["id"] <= 2147483647)
            reply["id"] = request["id"]
            session = request.get("sessionId")
            if session is not None:
                require(isinstance(session, str) and len(session) <= 128)
                reply["sessionId"] = session
            method, params = request["method"], request.get("params", {})
            require(isinstance(method, str) and isinstance(params, dict))
            page = self.sessions.get(session)
            if page is not None:
                page.enqueue(reply, method, params)
                return
        except (ProtocolError, LocatorError) as error:
            reply["error"] = dict(code=-32601, message=str(error))
        except (ValueError, KeyError, TypeError, RecursionError):
            reply["error"] = dict(code=-32602, message="Invalid request")
        else:
            return await self.execute(reply, method, params)
        await self.send(**reply)

    async def execute(self, reply, method, params):
        try:
            reply["result"] = await self.handle(method, params, reply.get("sessionId"))
        except (ProtocolError, LocatorError) as error:
            reply["error"] = dict(code=-32601, message=str(error))
        except (ValueError, KeyError, TypeError, RecursionError):
            reply["error"] = dict(code=-32602, message="Invalid request")
        except (DashDOMError, OSError):
            reply["error"] = dict(code=-32000, message="DashDOM operation failed")
        await self.send(**reply)


@asynccontextmanager
async def endpoint(binary, *, allow_private_network=False, image=None, public=False,
                   linux_sandbox=False, windows_job=False):
    if (linux_sandbox or windows_job) and (image or not binary or (linux_sandbox and windows_job)):
        raise ValueError("Choose one native worker policy with a local DashDOM binary")

    def spawn():
        return Worker(binary, allow_private_network=allow_private_network, image=image, public=public,
                      linux_sandbox=linux_sandbox, windows_job=windows_job)

    if image or linux_sandbox or windows_job:
        probe = await asyncio.to_thread(spawn)
        try:
            version = probe.server_info["serverInfo"]["version"]
        finally:
            await asyncio.to_thread(probe.close)
    else:
        version = (await bridge.cli(binary, "--version")).strip().removeprefix("dashdom ")

    async def connection(ws):
        browser = Browser(spawn, version, ws)
        try:
            while True:
                message = await asyncio.wait_for(ws.recv(), timeout=120)
                if not isinstance(message, str):
                    await ws.close(1003, "Expected JSON text")
                    return
                await browser.dispatch(message)
        finally:
            await asyncio.gather(*(page.close() for page in browser.pages.values()))

    # Native Playwright sends a ~340 KiB selector utility on the first
    # locator call. It is recognized as a marker and never executed.
    async with bridge.socket_endpoint("browser", connection, 512 * 1024) as address:
        yield address


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--dashdom", type=Path)
    backend.add_argument("--image", help="Use one existing local Docker image per page")
    policy = parser.add_mutually_exclusive_group()
    policy.add_argument("--linux-sandbox", action="store_true", help="Require the native Linux worker sandbox")
    policy.add_argument("--windows-job", action="store_true", help="Require a Windows Job Object per worker")
    parser.add_argument("--public-network", action="store_true", help="Permit container egress with engine checks")
    args = parser.parse_args()
    if args.public_network and not args.image:
        parser.error("--public-network requires --image")
    if (args.linux_sandbox or args.windows_job) and args.image:
        parser.error("Native worker policies require --dashdom and cannot be combined with --image")
    async with endpoint(args.dashdom.resolve(strict=True) if args.dashdom else None,
                        image=args.image, public=args.public_network,
                        linux_sandbox=args.linux_sandbox, windows_job=args.windows_job) as address:
        print(address, flush=True)
        await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
