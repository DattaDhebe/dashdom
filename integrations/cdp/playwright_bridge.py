"""Connect Playwright to a local DashDOM MCP process over a limited CDP endpoint."""

import argparse
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "isolation"))
import bridge
from dashdom import DashDOMError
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
    """One flat CDP page session owns exactly one isolated MCP tab."""

    def __init__(self, browser, context, worker):
        self.target = identifier()
        self.session = identifier()
        self.context = context
        self.worker = worker
        self.tab = worker.tab(self.target)
        self.browser = browser
        self.url = "about:blank"
        self.loader = identifier()
        self.world = None
        self.epoch = 1
        self.javascript = True
        self.locators = LocatorRuntime(self)
        self.history_supported = any(t["name"] == "dashdom_history" for t in worker.tools)
        self.document_id = None
        self.history_ids = {}
        self.next_history_id = 1
        self.commands = asyncio.Queue(maxsize=32)
        self.runner = None
        self.network_supported = any(t["name"] == "dashdom_network" for t in worker.tools)
        self.network_enabled = self.poll_network = False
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
                if self.poll_network and self.commands.empty():
                    try:
                        command = await asyncio.wait_for(self.commands.get(), delay)
                    except asyncio.TimeoutError:
                        await self.network_events()
                        delay = min(0.25, delay * 2)
                        continue
                else:
                    command = await self.commands.get()
                try:
                    await self.browser.execute(*command)
                finally:
                    self.browser.pending -= 1
                if self.poll_network:
                    await self.network_events()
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
            data = await asyncio.to_thread(self.tab.call, "dashdom_network",
                                           document_id=self.document_id, after=self.cursor)
        except (DashDOMError, ValueError, OSError, TimeoutError):
            # A failed document may no longer be readable. Never replay the
            # action which triggered this optional observation.
            return
        self.cursor = data["cursor"]
        self.poll_network = data["scheduled"]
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
        return dict(type="page", targetId=self.target, title="", url=self.url, attached=True,
                    canAccessOpener=False, browserContextId=self.context)

    def frame(self):
        return dict(id=self.target, loaderId=self.loader, url=self.url, mimeType="text/html")

    async def emit(self, method, **params):
        await self.browser.send(sessionId=self.session, method=method, params=params)

    async def execution_context(self, main):
        number = self.epoch if main else self.epoch + 1
        context = dict(id=number, origin="", name="" if main else self.world,
                       auxData=dict(frameId=self.target, isDefault=main))
        await self.emit("Runtime.executionContextCreated", context=context)
        return number

    async def call(self, tool, /, **params):
        if self.network_enabled and tool in (
            "dashdom_navigate", "dashdom_fill", "dashdom_select", "dashdom_interact",
            "dashdom_press", "dashdom_click", "dashdom_go_back", "dashdom_go_forward",
            "dashdom_history", "dashdom_wait",
        ):
            self.poll_network = True
        if self.history_supported and tool in ("dashdom_click", "dashdom_press",
                                                "dashdom_go_back", "dashdom_go_forward"):
            started, wall_time = time.monotonic(), time.time()
            result = await asyncio.to_thread(self.tab.call, tool, **params)
            # A link or form can replace the document even at the same URL.
            # Explicit history traversal uses GET. A form may use POST, so
            # never guess its request method or synthesize a response.
            current = await self.call("dashdom_history")
            if current["document_id"] != self.document_id:
                await self.commit_load(current, started, wall_time,
                                       network=tool in ("dashdom_go_back", "dashdom_go_forward"))
            return result
        return await asyncio.to_thread(self.tab.call, tool, **params)

    async def navigate(self, params):
        require(params.keys() <= {"url", "frameId", "referrer", "referrerPolicy"})
        require(bridge.valid_url(params.get("url")) and not params.get("referrer"))
        require(params.get("frameId", self.target) == self.target)
        started, wall_time = time.monotonic(), time.time()
        try:
            data = await self.call("dashdom_navigate", url=params["url"], javascript=self.javascript)
        except (DashDOMError, ValueError, TimeoutError):
            return dict(frameId=self.target, errorText="Navigation blocked or failed")
        if self.history_supported:
            data = await self.call("dashdom_history")
            if data["document_id"] == self.document_id:
                await self.update_url(data["url"], force=True)
                return dict(frameId=self.target)
        await self.commit_load(data, started, wall_time)
        return dict(frameId=self.target, loaderId=self.loader)

    async def commit_load(self, data, started, wall_time, *, network=True):
        self.document_id = data.get("document_id")
        self.cursor = 0
        self.url, self.loader = data["url"], identifier()
        self.epoch += 2
        self.locators = LocatorRuntime(self)
        # Playwright associates goto() with the document via matching loader
        # and request IDs. Only expose the engine's final redacted URL and
        # actual HTTP status. No request headers, redirect chain or body.
        if network:
            document = dict(requestId=self.loader, loaderId=self.loader,
                            frameId=self.target, type="Document")
            await self.emit("Network.requestWillBeSent", **document, timestamp=started, wallTime=wall_time,
                            documentURL=self.url, initiator=dict(type="other"),
                            request=dict(url=self.url, method="GET", headers={}))
            await self.emit("Network.responseReceived", **document, timestamp=time.monotonic(),
                            hasExtraInfo=False, response=dict(url=self.url, status=data["status"],
                                                              statusText="", headers={}))
        await self.emit("Runtime.executionContextsCleared")
        await self.emit("Page.frameNavigated", frame=self.frame(), type="Navigation")
        if network:
            await self.emit("Network.loadingFinished", requestId=self.loader,
                            timestamp=time.monotonic(), encodedDataLength=0)
        await self.execution_context(True)
        if self.world:
            await self.execution_context(False)
        for name in ("DOMContentLoaded", "load"):
            await self.emit("Page.lifecycleEvent", name=name, frameId=self.target,
                            loaderId=self.loader, timestamp=time.monotonic())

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
        if force or url != self.url:
            self.url = url
            await self.emit("Page.navigatedWithinDocument", frameId=self.target, url=url)

    async def handle(self, method, params):
        if method == "Network.enable":
            self.network_enabled = self.poll_network = self.network_supported
            return {}
        if method in INITIALIZERS:
            return {}
        result = await self.locators.dispatch(method, params)
        if result is not None:
            return result
        if method == "Page.getFrameTree":
            return dict(frameTree=dict(frame=self.frame()))
        if method == "Page.navigate":
            return await self.navigate(params)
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
        self.pending = 0

    async def send(self, **fields):
        await self.ws.send(json.dumps(fields))

    async def close_page(self, page):
        await page.close()
        del self.pages[page.target]
        for session, owner in list(self.sessions.items()):
            if owner is page:
                del self.sessions[session]
                parent = self.parents.pop(session, None)
                await self.send(method="Target.detachedFromTarget",
                                params=dict(sessionId=session, targetId=page.target),
                                **({"sessionId": parent} if parent else {}))

    async def handle(self, method, params, session):
        if session is not None:
            require(session in self.sessions)
            page = self.sessions[session]
            if page is not None:
                return await page.handle(method, params)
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
            for page in list(self.pages.values()):
                if page.context == context:
                    await self.close_page(page)
            self.contexts.remove(context)
            return {}
        if method == "Target.createTarget":
            context = params.get("browserContextId", "default")
            require(params.get("url") == "about:blank" and context in self.contexts
                    and len(self.pages) < 32)
            worker = await asyncio.to_thread(self.spawn)
            try:
                page = Document(self, context, worker)
            except BaseException:
                await asyncio.to_thread(worker.close)
                raise
            self.pages[page.target] = page
            self.sessions[page.session] = page
            await self.send(method="Target.attachedToTarget",
                            params=dict(sessionId=page.session, targetInfo=page.info(), waitingForDebugger=False))
            return dict(targetId=page.target)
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
