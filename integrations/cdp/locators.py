"""Non-rendering selector and action protocol for Playwright 1.66.1.

The injected script and function declarations are never executed. Only the
structured selector data and the bounded operations below reach DashDOM.
"""

import json
import re
import secrets
from dataclasses import dataclass

from locator_aria import snapshot
from locator_query import LocatorError, Query, require
from locator_values import (NO_RESULT, UNDEFINED, answer, callback, expectation,
                            property_read, select_values, state, unwrap)


@dataclass
class Handle:
    kind: str
    value: object
    revision: int | None
    size: int
    backend_id: int | None = None


class LocatorRuntime:
    def __init__(self, page):
        self.page = page
        self.handles = {}
        self.retained = 0
        self.pointer = None
        self.point = None
        self.down = False
        self.trial = None
        self.next_point = 0

    def store(self, kind, value=None, revision=None):
        require(len(self.handles) < 256, "Too many pending locator handles")
        size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
        require(self.retained + size <= 4 * 1024 * 1024, "Pending locator data exceeds limit")
        key = secrets.token_hex(16)
        self.handles[key] = Handle(kind, value, revision, size)
        self.retained += size
        result = dict(type="object", objectId=key, className="Object")
        if kind == "node":
            result.update(subtype="node", description=value["tag"])
        if kind == "list":
            result.update(subtype="array", className="Array", description=f"Array({len(value)})")
        return {"result": result}

    def lookup(self, key, kind=None):
        handle = self.handles.get(key)
        require(handle and (kind is None or handle.kind == kind), "Stale locator handle")
        return handle

    async def dispatch(self, method, params):
        try:
            if method == "Runtime.evaluate":
                expr = params["expression"]
                if (isinstance(expr, str) and "new (module.exports.InjectedScript())" in expr
                        and params.get("contextId") in (self.page.epoch, self.page.epoch + 1)):
                    return self.store("injected")
            elif method == "Runtime.releaseObject":
                handle = self.handles.pop(params["objectId"], None)
                if handle:
                    self.retained -= handle.size
                    if self.pointer is handle:
                        self.pointer = self.point = None
                        self.down = False
                        self.trial = None
                return {}
            elif method == "Runtime.callFunctionOn":
                return await self.function(params)
            elif method == "DOM.describeNode":
                handle = self.lookup(params["objectId"], "node")
                if handle.backend_id is None:
                    handle.backend_id = secrets.randbelow(2**52) + 1
                return {"node": {"backendNodeId": handle.backend_id, "nodeType": 1,
                                 "nodeName": handle.value["tag"].upper()}}
            elif method == "DOM.resolveNode":
                require(params["executionContextId"] in (self.page.epoch, self.page.epoch + 1))
                key = params["backendNodeId"]
                require(type(key) is int)
                handle = next((h for h in self.handles.values() if h.backend_id == key), None)
                require(handle, "Stale node")
                return {"object": self.store("node", handle.value, handle.revision)["result"]}
            elif method == "Runtime.getProperties":
                handle = self.lookup(params["objectId"], "list")
                require(params.get("ownProperties") is True and len(handle.value) <= 100
                        and len(handle.value) + len(self.handles) <= 256
                        and self.retained + handle.size <= 4 * 1024 * 1024, "Element handle limit exceeded")
                return {"result": [{"name": str(i), "enumerable": True, "configurable": True,
                                    "value": self.store("node", row, handle.revision)["result"]}
                                   for i, row in enumerate(handle.value)]}
            elif method in ("DOM.scrollIntoViewIfNeeded", "DOM.getContentQuads"):
                target = self.lookup(params["objectId"], "node")
                if method == "DOM.scrollIntoViewIfNeeded":
                    return {}
                # The CDP pointer handshake needs a point. These are virtual
                # target slots, not measured CSS pixels. Only the previously
                # resolved handle can be activated by its matching event.
                self.next_point = (self.next_point + 1) % 4096
                x = 8 + 8 * (self.next_point % 64)
                y = 8 + 8 * (self.next_point // 64)
                self.pointer, self.point = target, (x, y)
                self.down = False
                self.trial = None
                return {"quads": [[x-2, y-2, x+2, y-2, x+2, y+2, x-2, y+2]]}
            elif method == "Input.dispatchMouseEvent":
                return await self.mouse(params)
            elif method == "Input.dispatchKeyEvent":
                return await self.key(params)
            elif method == "Input.insertText":
                require(params.keys() == {"text"} and isinstance(params["text"], str))
                return await self.edit("insert_text", text=params["text"])
        except (IndexError, AttributeError, OverflowError) as error:
            raise LocatorError("Malformed locator request") from error
        return None

    async def mouse(self, params):
        # Forced gestures skip Playwright's interceptor, including its trial
        # flag. Do not activate a control without that explicit handshake.
        require(self.pointer and self.trial is not None and self.point == (params["x"], params["y"]))
        kind = params["type"]
        if kind == "mouseMoved":
            return {}
        require(params["button"] == "left" and params["clickCount"] == 1 and not params.get("modifiers"))
        if kind == "mousePressed":
            require(not self.down)
            self.down = True
            return {}
        require(kind == "mouseReleased" and self.down)
        handle, self.pointer, self.down = self.pointer, None, False
        if not self.trial:
            await self.act(handle, "click")
        return {}

    async def edit(self, action, **options):
        # Keyboard events do not carry an element handle. The engine applies
        # each edit to the current focus, which scripts or Tab may change.
        data = await self.page.call("dashdom_interact", action=action, view="text", **options)
        await self.page.update_url(data["url"])
        return {}

    async def key(self, params):
        kind = params["type"]
        key = params["key"]
        modifiers = params.get("modifiers", 0)
        require(isinstance(key, str) and key and type(modifiers) is int)
        require(kind in ("rawKeyDown", "keyDown", "keyUp"))
        # The engine sends keydown and keyup together for each keypress.
        if kind == "keyUp" or key in ("Shift", "Control", "Meta"):
            return {}
        if modifiers in (2, 4) and key in ("a", "A"):
            return await self.edit("select_text")
        if modifiers == 8 and key == "Tab":
            key = "Shift+Tab"
        elif len(key) == 1 and key != " ":
            require(kind == "keyDown" and modifiers in (0, 8) and params.get("text") == key
                    and key.isprintable(), "Unsupported keyboard input")
            return await self.edit("type", text=key)
        else:
            require(modifiers == 0, "Unsupported keyboard shortcut")
        if key in ("Backspace", "Delete"):
            return await self.edit(key.lower())
        require(key in ("Enter", " ", "Tab", "Shift+Tab", "Escape",
                        "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"), "Unsupported key")
        query = Query(self.page)
        active = [row for row in await query.css("*") if row["focused"]]
        require(len(active) == 1, "No focused control")
        row = active[0]
        data = await self.page.call("dashdom_press", key="Space" if key == " " else key,
                                    element_ref=row["reference"], revision=query.revision, view="text")
        await self.page.update_url(data["url"])
        return {}

    async def act(self, handle, operation, **kwargs):
        row = handle.value
        require(row["visible"] and not row["disabled"], "Element is hidden or disabled")
        result = await self.page.call("dashdom_" + operation, element_ref=row["reference"],
                                      revision=handle.revision, view="text", **kwargs)
        await self.page.update_url(result["url"])

    async def function(self, params):
        args = params["arguments"]
        require(params.get("objectId") == self.page.loader and isinstance(args, list)
                and args and args[0] == {"objectId": self.page.loader} and len(args) <= 4)
        expression, data = unwrap(params)
        if len(args) == 1:
            if expression == "() => ({ width: innerWidth, height: innerHeight })" and self.pointer:
                return answer({"width": 1024, "height": 768})
            return None
        handles = [self.lookup(arg["objectId"]) for arg in args[1:]]
        item = handles[0]
        if item.kind == "injected":
            if "injected2.querySelectorAll(params2.info.parsed" in expression:
                require(len(handles) == 1 or (len(handles) == 2 and handles[1].kind == "node"))
                try:
                    return await self.resolve(data[1], handles[1] if len(handles) == 2 else None)
                except LocatorError as error:
                    # Playwright retries transport failures. Deliver selector
                    # errors as a terminal exception, including strictness.
                    remote = {"type": "object", "subtype": "error", "className": "Error",
                              "description": "Error: " + str(error)}
                    return {"result": remote, "exceptionDetails": {
                        "text": "Uncaught", "exception": remote, "lineNumber": 0, "columnNumber": 0}}
            require(len(handles) == 2 and handles[1].kind == "node")
            return await self.on_node(handles[1], expression, data)
        if item.kind == "result":
            row = item.value
            if expression == "(r) => r.element":
                return self.store("node", row, item.revision) if row else answer(UNDEFINED)
            if expression == "(r) => ({ log: r.log, visible: r.visible, attached: r.attached })":
                return answer({"log": "", "visible": bool(row and row["visible"]), "attached": bool(row)})
            if expression == "(r) => ({ log: r.log, success: r.success, box: r.box })":
                return answer({"log": "", "success": bool(row), "box": UNDEFINED})
        if item.kind in ("list", "node"):
            require(len(handles) == 1 and params.get("returnByValue") is True)
            if expression == "ee => ee.map(e => e.textContent || '')":
                expression = "ee => ee.map(e => e.textContent)"
            many = item.kind == "list"
            if not many:
                require((await self.page.call("dashdom_snapshot"))["revision"] == item.revision,
                        "Stale locator handle")
            return answer(property_read(item.value if many else [item.value], expression, many))
        if item.kind == "interceptor" and expression == "(h) => h.stop()":
            return answer("done")
        raise LocatorError("Unsupported handle operation")

    async def resolve(self, params, scope=None):
        query = Query(self.page)
        info = params["info"]
        if scope is not None:
            parts = info["parsed"]["parts"]
            require(len(parts) == 1 and parts[0]["name"] == "css" and parts[0]["source"] == ":scope",
                    "Only direct reads and actions are available on handles")
            require((await self.page.call("dashdom_snapshot"))["revision"] == scope.revision,
                    "Stale locator handle")
            query.revision = scope.revision
            rows = [scope.value]
        else:
            rows = await query.resolve(info["parsed"])
        if info["strict"] and len(rows) > 1:
            raise LocatorError(f"strict mode violation: locator resolved to {len(rows)} elements")
        if not rows and params.get("callWithoutMatches") is not True:
            return answer(NO_RESULT)
        expression, args = params["functionText"], params.get("arg")
        row = rows[0] if rows else None
        if expression == "({ elements }) => elements.length":
            return answer(len(rows))
        if expression == "({ elements }) => elements[0]":
            return self.store("node", row, query.revision) if row else answer(UNDEFINED)
        if expression == "({ elements }) => elements":
            require(len(rows) <= 1000)
            return self.store("list", rows, query.revision)
        if "injected.expect(elements[0]" in expression:
            document = None
            if args["expression"] in ("to.have.title", "to.have.url"):
                document = await self.page.call("dashdom_snapshot")
                require(document["revision"] == query.revision, "Locator revision changed")
            return answer(expectation(rows, args, document))
        if "injected.ariaSnapshotJSON(elements[0]" in expression:
            tree = await snapshot(query, row, args)
            return answer({"json": tree, "iframeRefs": [], "iframeDepths": {}, "baseURI": self.page.url})
        if "injected.eval(callbackText2)" in expression:
            return answer({"log": "", "success": True, "value": {"result": callback(row, args)}})
        if "return injected.elementState(elements[0], \"visible\"" in expression:
            return answer(bool(row and row["visible"]))
        if "attached: !!element4" in expression or "success: !!element4" in expression:
            return self.store("result", row, query.revision)
        raise LocatorError("Unsupported query operation")

    async def on_node(self, handle, expression, data):
        row = handle.value
        if 'injected.previewNode(e)' in expression:
            return answer("JSHandle@<" + row["tag"] + ">")
        if "injected.markTargetElements(" in expression:
            return answer(UNDEFINED)
        if 'injected.elementState(node, "checked")' in expression:
            # A post-click assertion must inspect the current revision.
            current = await Query(self.page).css(row["tag"])
            fresh = next((r for r in current if r["reference"] == row["reference"]), None)
            if not fresh:
                return answer({"received": "error:notconnected", "matches": False})
            return answer(state(fresh, "checked"))
        require(len(data) == 1 and isinstance(data[0], list) and len(data[0]) == 3)
        args = data[0][2]
        if "injected.ariaSnapshotJSON(element3, opts)" in expression:
            query = Query(self.page)
            query.revision = handle.revision
            return answer(await snapshot(query, row, args))
        if "injected.generateSelectorSimple(node)" in expression:
            return answer(await self.normalized_selector(handle))
        if "injected.focusNode(node," in expression:
            require(args is True or args is UNDEFINED)
            await self.act(handle, "interact", action="focus")
            return answer("done")
        if expression == "([injected, node]) => injected.blurNode(node)":
            await self.act(handle, "interact", action="blur")
            return answer("done")
        if "injected.setupHitTargetInterceptor(" in expression:
            point = args["hitPoint"]
            require(self.pointer is handle and self.point == (point["x"], point["y"])
                    and args["actionType"] == "mouse")
            trial = args.get("trial")
            require(trial is UNDEFINED or isinstance(trial, bool))
            self.trial = trial is True
            return self.store("interceptor")
        require("injected.checkElementStates(" in expression)
        states = args.get("elementStates", ["visible", "enabled", "non-inert"])
        for key in states:
            if key != "stable" and not state(row, key)["matches"]:
                return answer({"missingState": key})
        if "injected.selectText(node)" in expression:
            require(row["tag"] in ("input", "textarea"), "Text selection requires an input or textarea")
            await self.act(handle, "interact", action="select_text")
            return answer("done")
        if "injected.fill(node," in expression:
            if not state(row, "editable")["matches"]:
                return answer({"missingState": "editable"})
            require(isinstance(args["value"], str))
            await self.act(handle, "fill", value=args["value"])
            return answer("done")
        if "injected.selectOptions(node," in expression:
            values = select_values(row, args["optionsToSelect"])
            if values is None:
                return answer("error:optionsnotfound")
            await self.act(handle, "select", values=values)
            return answer(values)
        require("elementStates2" in expression)
        return answer(UNDEFINED)

    async def normalized_selector(self, handle):
        query = Query(self.page)
        query.revision = handle.revision
        row = handle.value
        # Emit only a selector we have checked against the same revision.
        # Never inject unescaped markup from a page into selector syntax.
        for attribute in ("data-testid", "id", "name"):
            value = row["attributes"].get(attribute, "")
            if re.fullmatch("[A-Za-z0-9_:-]{1,128}", value):
                candidate = f'[{attribute}="{value}"]'
                found = await query.css(candidate)
                if len(found) == 1 and found[0]["reference"] == row["reference"]:
                    return candidate
        tag = row["tag"]
        require(re.fullmatch("[a-z][a-z0-9-]{0,63}", tag))
        siblings = await query.css(tag)
        for index, candidate in enumerate(siblings):
            if candidate["reference"] == row["reference"]:
                return tag if len(siblings) == 1 else f"{tag} >> nth={index}"
        raise LocatorError("Stale locator handle")
