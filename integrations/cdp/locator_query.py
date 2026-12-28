"""Resolve Playwright's parsed selector parts on one bounded DashDOM revision."""

import json
import re


class LocatorError(Exception):
    """Only fixed messages may be sent back to the client."""


def require(condition, message="Unsupported locator operation"):
    if not condition:
        raise LocatorError(message)


def normalize(value):
    return " ".join(value.replace("\u200b", "").replace("\u00ad", "").split())


def aria_ref(row, revision):
    # Preserve the revision as a string so large identities survive a
    # JavaScript client. The last seven digits are the DOM element index.
    index = row["reference"].rsplit("-e", 1)[1]
    require(index.isdecimal() and len(index) <= 7 and type(revision) is int)
    return f"e{revision}{index.zfill(7)}"


def matches(value, expression):
    """Playwright encodes its string selectors as a JSON string and i/s suffix."""
    require(isinstance(expression, str) and len(expression) <= 4096)
    if expression.startswith("/"):
        # Accept literal patterns with ^/$ anchors, but never execute an
        # arbitrary client-supplied regular expression in the bridge.
        end = expression.rfind("/")
        require(end > 0 and expression[end+1:] in ("", "i", "u", "iu"))
        needle = expression[1:end]
        start, finish = needle.startswith("^"), needle.endswith("$")
        needle = needle.removeprefix("^").removesuffix("$")
        require(not any(c in needle for c in r"\.*?+|(){}[]^$"), "Unsupported regular expression")
        if "i" in expression[end+1:]:
            value, needle = value.casefold(), needle.casefold()
        return (value == needle if start and finish else value.startswith(needle) if start
                else value.endswith(needle) if finish else needle in value)
    if expression.startswith('"'):
        needle, end = json.JSONDecoder().raw_decode(expression)
        suffix = expression[end:]
        require(suffix in ("", "i", "s"))
        if suffix != "i":
            return normalize(value) == normalize(needle)
    else:
        needle = expression
    return normalize(needle).casefold() in normalize(value).casefold()


def role_filter(source):
    name = source.partition("[")[0]
    require(re.fullmatch(r"[a-zA-Z][\w-]{0,48}", name))
    rest = source[len(name):]
    attrs = {}
    while rest:
        attr = re.match(r'\[([a-z-]+)(?:=("(?:[^"\\]|\\.)*"[is]?|/[^/]+/[iu]*|true|false|\d+))?\]', rest)
        require(attr and attr[1] in ("checked", "disabled", "selected", "pressed", "expanded",
                                     "level", "include-hidden", "name"))
        attrs[attr[1]] = attr[2] or "true"
        rest = rest[attr.end():]

    def keep(row):
        if not row["visible"] and attrs.get("include-hidden") != "true":
            return False
        tag = row["tag"]
        if row.get("role") != name:
            return False
        for key, target in attrs.items():
            if key == "include-hidden":
                continue
            if key == "name":
                if not matches(row["name"], target):
                    return False
            elif key == "level":
                if row["attributes"].get("aria-level", tag[1:]) != target:
                    return False
            else:
                actual = row.get(key)
                if actual is None:
                    actual = row["attributes"].get("aria-" + key) == "true"
                if bool(actual) != (target == "true"):
                    return False
        return True
    return keep


def filter_rows(rows, name, source):
    if name in ("internal:role", "role"):
        keep = role_filter(source)
        return [row for row in rows if keep(row)]
    if name == "internal:label":
        return [row for row in rows
                if (row["tag"] in ("input", "textarea", "select", "button")
                    or row["attributes"].get("aria-label") or row["attributes"].get("aria-labelledby"))
                and matches(row["name"], source)]
    if name in ("internal:attr", "internal:testid"):
        attr = re.fullmatch(r'\[([\w:-]+)=(.+)\]', source)
        require(attr)
        return [row for row in rows if attr[1] in row["attributes"]
                and matches(row["attributes"][attr[1]], attr[2])]
    if name in ("internal:text", "text", "internal:has-text", "internal:has-not-text"):
        require(not any(row.get("text_truncated") for row in rows), "Text query exceeded the read limit")
        chosen = [row for row in rows if row["tag"] not in ("script", "style", "head", "template")
                  and matches(row["text"], source) != (name == "internal:has-not-text")]
        if name in ("internal:text", "text"):
            # Text engines prefer the smallest matching element.
            ancestors = {ref for row in chosen for ref in row["ancestors"]}
            chosen = [row for row in chosen if row["reference"] not in ancestors]
        return chosen
    if name == "visible":
        return [row for row in rows if row["visible"] == (source == "true")]
    raise LocatorError("Unsupported selector engine")


class Query:
    """One evaluation only. Each extra CSS query and each page must match its revision."""
    def __init__(self, page):
        self.page = page
        self.revision = None
        self.cache = {}
        self.remaining = 32

    async def css(self, selector):
        if selector in self.cache:
            return self.cache[selector]
        rows = []
        while True:
            self.remaining -= 1
            require(self.remaining >= 0 and len(rows) < 1000, "Locator scan limit exceeded")
            args = dict(selector=selector, locator=True, limit=100)
            if self.revision is not None:
                args["revision"] = self.revision
            if rows:
                args["offset"] = len(rows)
            data = await self.page.call("dashdom_extract", **args)
            require("revision" in data and "truncated" in data, "DashDOM locator support required")
            if self.revision is None:
                self.revision = data["revision"]
                await self.page.update_url(data["url"])
            require(self.revision == data["revision"], "Locator revision changed")
            rows.extend(data["elements"])
            if not data["truncated"]:
                break
            require(data["elements"] and data.get("next_offset") == len(rows), "Incomplete locator scan")
        if selector == "*":
            # The live selection belongs to the select control. A static
            # selected attribute can be out of date after select_option().
            options = {row["reference"]: iter(row["options"]) for row in rows if "options" in row}
            for row in rows:
                if row["tag"] == "option":
                    owner = next((options[r] for r in row["ancestors"] if r in options), None)
                    if owner is not None:
                        option = next(owner, None)
                        require(option is not None, "Incomplete select options")
                        row["selected"] = option["selected"]
        self.cache[selector] = rows
        return rows

    async def resolve(self, parsed, depth=0):
        require(depth <= 3 and isinstance(parsed, dict))
        parts = parsed.get("parts")
        require(isinstance(parts, list) and 0 < len(parts) <= 20)
        rows = None
        for part in parts:
            require(isinstance(part, dict))
            name, source = part["name"], part["source"]
            require(isinstance(name, str) and isinstance(source, str) and len(source) <= 4096)
            if name == "internal:describe":
                require(rows is not None)
            elif name == "aria-ref":
                require(rows is None and re.fullmatch(r"e[0-9]{8,26}", source))
                rows = [r for r in await self.css("*") if r["visible"]
                        and r.get("role") and aria_ref(r, self.revision) == source]
                require(len(rows) == 1, "Stale accessibility reference")
            elif name == "nth":
                require(rows is not None and re.fullmatch(r"-?\d{1,8}", source))
                at = int(source)
                rows = [rows[at]] if -len(rows) <= at < len(rows) else []
            elif name in ("internal:has", "internal:has-not", "internal:and", "internal:or"):
                require(rows is not None)
                subset = await self.resolve(part["body"]["parsed"], depth + 1)
                if name in ("internal:has", "internal:has-not"):
                    parents = {ref for row in subset for ref in row["ancestors"]}
                    rows = [row for row in rows if
                            (row["reference"] in parents) == (name == "internal:has")]
                else:
                    refs = {row["reference"] for row in subset}
                    if name == "internal:and":
                        rows = [row for row in rows if row["reference"] in refs]
                    else:
                        refs.update(row["reference"] for row in rows)
                        rows = [row for row in await self.css("*") if row["reference"] in refs]
            elif name in ("internal:has-text", "internal:has-not-text", "visible"):
                require(rows is not None)
                rows = filter_rows(rows, name, source)
            else:
                visible = name == "css" and source.endswith(":visible")
                if visible:
                    source = source[:-8] or "*"
                candidates = await self.css(source if name == "css" else "*")
                if rows is not None:
                    parents = {row["reference"] for row in rows}
                    candidates = [row for row in candidates if parents.intersection(row["ancestors"])]
                if visible:
                    candidates = [row for row in candidates if row["visible"]]
                rows = candidates if name == "css" else filter_rows(candidates, name, source)
        return rows
