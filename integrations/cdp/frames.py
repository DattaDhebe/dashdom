"""Bounded same-origin child documents within one flat CDP page session."""

import asyncio
import secrets
from urllib.parse import urlsplit

from dashdom import DashDOMError
from locator_limits import require
from locator_query import Query


class FrameTree:
    """Every document owns one MCP session and two unique execution contexts."""

    def __init__(self, root):
        self.root = root
        self.documents = {root.target: root}
        self.next_context = 1
        self.remaining = 8
        self.pointer = None
        self.focus = root
        tools = {t["name"]: t.get("inputSchema", {}).get("properties", {}) for t in root.worker.tools}
        self.enabled = ("frame_origin" in tools.get("dashdom_navigate", {}) and
                        "frame_sources" in tools.get("dashdom_extract", {}))

    def epoch(self):
        epoch = self.next_context
        self.next_context += 2
        return epoch

    @staticmethod
    def origin(url):
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    def target(self, method, params):
        # A child shares its parent's CDP session, never the parent's handles.
        if method in ("Page.createIsolatedWorld", "Page.navigate"):
            target = self.documents.get(params.get("frameId", self.root.target))
            require(target is not None, "Unknown frame")
            return target
        if method == "Input.dispatchMouseEvent" and self.pointer is not None:
            return self.pointer
        if method in ("Input.dispatchKeyEvent", "Input.insertText"):
            require(self.focus is not None, "Focused frame was removed")
            return self.focus
        context = params.get("executionContextId" if method == "DOM.resolveNode" else "contextId")
        if context is not None and method in ("Runtime.evaluate", "DOM.resolveNode"):
            require(type(context) is int)
            target = next((d for d in self.documents.values() if context in (d.epoch, d.epoch + 1)), None)
            require(target is not None, "Stale execution context")
            return target
        key = params.get("objectId")
        if key is not None and method.startswith(("Runtime.", "DOM.")):
            require(isinstance(key, str))
            for doc in self.documents.values():
                if key == doc.loader or key in doc.locators.handles:
                    return doc
        return self.root

    def polling(self):
        return any(doc.poll_network for doc in self.documents.values())

    async def network_events(self):
        # Frame lifecycle and network reports share the page's single FIFO.
        # A parent refresh may remove later documents in this snapshot.
        for doc in list(self.documents.values()):
            if doc.poll_network and doc.target in self.documents:
                await doc.network_events()

    def owner(self, frame_id):
        child = self.documents.get(frame_id)
        require(child and child.parent is not None, "Unknown child frame")
        return {"backendNodeId": child.owner_id}

    def owner_point(self, parent, row):
        # Playwright maps a point through each ancestor before accepting a
        # click. Only an owner on this gesture's actual path can participate.
        doc = self.pointer
        while doc is not None and doc.parent is not parent:
            doc = doc.parent
        require(doc is not None and row["tag"] == "iframe" and row["visible"]
                and not row.get("inert") and doc.source["reference"] == row["reference"],
                "No active point inside this frame")
        return self.pointer.locators.point

    async def resolve_owner(self, parent, backend_id):
        child = next((d for d in parent.children.values() if d.owner_id == backend_id), None)
        if child is None:
            return None
        query = Query(parent)
        rows = await query.css("iframe")
        row = next((r for r in rows if r["reference"] == child.source["reference"]), None)
        require(row is not None, "Detached frame")
        return parent.locators.store("node", row, query.revision)["result"]

    async def detach(self, doc, *, retired=None):
        for child in list(doc.children.values()):
            await self.detach(child, retired=retired)
        if self.pointer is doc:
            self.pointer = None
        if self.focus is doc:
            self.focus = None
        doc.parent.children.pop(doc.source["reference"], None)
        del self.documents[doc.target]
        if doc.document_id is not None:
            await self.destroy_contexts(doc)
            await doc.emit("Page.frameDetached", frameId=doc.target, reason="remove")
        if retired is None:
            await asyncio.to_thread(doc.tab.close)
        else:
            retired.append(doc.tab)

    @staticmethod
    async def destroy_contexts(doc):
        await doc.emit("Runtime.executionContextDestroyed", executionContextId=doc.epoch)
        if doc.world:
            await doc.emit("Runtime.executionContextDestroyed", executionContextId=doc.epoch + 1)

    async def before_load(self, doc):
        doc.denied_frames = {}
        doc.frame_revision = None
        for child in list(doc.children.values()):
            await self.detach(child)
        if self.pointer is doc:
            self.pointer = None
        if doc is self.root:
            self.remaining = 8
            self.focus = doc
        elif doc.document_id is None:
            await doc.emit("Page.frameAttached", frameId=doc.target, parentFrameId=doc.parent.target)
        else:
            await self.destroy_contexts(doc)

    async def refresh(self, doc):
        if not self.enabled or doc.depth >= 2 or doc.document_id is None:
            return
        try:
            data = await asyncio.to_thread(doc.tab.call, "dashdom_extract", selector="iframe",
                                           locator=True, frame_sources=True)
            sources = {item["reference"]: item for item in data["frames"]}
            doc.frame_revision = data["revision"]
        except (DashDOMError, OSError, TimeoutError, ValueError):
            # An unreadable owner cannot authorize continued frame access.
            sources = {}
        for ref, child in list(doc.children.items()):
            # Playwright snapshots Frame.name at creation. A later change
            # to the owner's name is visible via its DOM attributes only.
            if ref not in sources or sources[ref]["url"] != child.source["url"]:
                await self.detach(child)
        # A blocked response (e.g. frame-ancestors 'none') must not be
        # requested again on each unrelated mutation of the same document.
        doc.denied_frames = {ref: url for ref, url in doc.denied_frames.items()
                             if ref in sources and sources[ref]["url"] == url}
        for ref, source in sources.items():
            if ref in doc.children or ref in doc.denied_frames or len(self.documents) >= 5 or self.remaining == 0:
                continue
            # Native discovery checks frame policy and excludes private URLs.
            # Independently require a matching origin before delegating the GET.
            parent = urlsplit(doc.url)
            target = urlsplit(source["url"])
            if (target.scheme, target.netloc) != (parent.scheme, parent.netloc) or source["url"] == doc.url:
                continue
            self.remaining -= 1
            child = type(doc)(doc.browser, doc.context, doc.worker, parent=doc)
            child.source = source
            child.owner_id = secrets.randbelow(2**52) + 1
            doc.children[ref] = self.documents[child.target] = child
            result = await child.navigate({"url": source["url"]})
            if "errorText" in result:
                doc.denied_frames[ref] = source["url"]
                await self.detach(child)
