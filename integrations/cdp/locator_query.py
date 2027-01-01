"""Resolve Playwright's parsed selector parts on one bounded DashDOM revision."""

import json
import re

from locator_limits import LocatorError, Work, require
from locator_css import CSS, normalize
from locator_patterns import Pattern
from locator_xpath import Path, Tree


def aria_ref(row, revision):
    # Preserve the revision as a string so large identities survive a
    # JavaScript client. The last seven digits are the DOM element index.
    index = row["reference"].rsplit("-e", 1)[1]
    require(index.isdecimal() and len(index) <= 7 and type(revision) is int)
    return f"e{revision}{index.zfill(7)}"


def matcher(expression, work=None):
    """Playwright encodes its string selectors as a JSON string and i/s suffix."""
    require(isinstance(expression, str) and len(expression) <= 4096)
    if expression.startswith("/"):
        end = expression.rfind("/")
        require(end > 0, "Unsupported regular expression")
        return Pattern(expression[1:end], expression[end+1:], work).search
    if expression.startswith('"'):
        needle, end = json.JSONDecoder().raw_decode(expression)
        suffix = expression[end:]
        require(suffix in ("", "i", "s"))
        if suffix != "i":
            return lambda value: normalize(value) == normalize(needle)
    else:
        needle = expression
    return lambda value: normalize(needle).casefold() in normalize(value).casefold()


def matches(value, expression):
    return matcher(expression)(value)


# Supersets of the native roles in document/semantics/locators.rs. Explicit
# roles can occur on any tag. Never interpolate a client's role into CSS.
ROLE_TAGS = {
    "button": "button,input", "checkbox": "input", "radio": "input",
    "textbox": "input,textarea", "searchbox": "input", "spinbutton": "input",
    "listbox": "select", "combobox": "select", "option": "select,option",
    "heading": "h1,h2,h3,h4,h5,h6", "link": "a", "img": "img",
    "list": "ol,ul", "listitem": "li", "paragraph": "p", "navigation": "nav",
    "row": "tr", "cell": "td", "rowheader": "th", "columnheader": "th",
    "main": "main", "article": "article", "dialog": "dialog", "table": "table", "form": "form",
}


def role_filter(source, work=None):
    name = source.partition("[")[0]
    require(re.fullmatch(r"[a-zA-Z][\w-]{0,48}", name))
    rest = source[len(name):]
    attrs = {}
    while rest:
        attr = re.match(r'\[([a-z-]+)(?:=("(?:[^"\\]|\\.)*"[is]?|/(?:[^/\\]|\\.)*/[imsu]*|true|false|\d+))?\]', rest)
        require(attr and attr[1] in ("checked", "disabled", "selected", "pressed", "expanded",
                                     "level", "include-hidden", "name"))
        attrs[attr[1]] = attr[2] or "true"
        rest = rest[attr.end():]

    test_name = matcher(attrs["name"], work) if "name" in attrs else None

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
                if not test_name(row["name"]):
                    return False
            elif key == "level":
                if row["attributes"].get("aria-level", tag[1:]) != target:
                    return False
            else:
                if (key == "pressed" or (key == "checked" and tag != "input")) and (
                        row["attributes"].get("aria-" + key) == "mixed"):
                    return False
                actual = row.get(key)
                if actual is None:
                    actual = row["attributes"].get("aria-" + key) == "true"
                if bool(actual) != (target == "true"):
                    return False
        return True
    tags = ROLE_TAGS.get(name)
    return (tags + ",[role]" if tags else "*"), keep


LABELABLE = ("button", "input", "meter", "output", "progress", "select", "textarea")
LABEL_SELECTOR = ",".join((*LABELABLE, "label", "[id]", "[aria-label]", "[aria-labelledby]"))
ATTRIBUTE_SELECTORS = {key: f"[{key}]" for key in (
    "alt", "title", "placeholder", "data-testid", "data-test", "data-test-id",
)}


def attribute_filter(source, work):
    attr = re.fullmatch(r'\[([\w:-]+)=(.+)\]', source)
    require(attr)
    key, test = attr[1], matcher(attr[2], work)
    # Never insert client-provided names or patterns into worker CSS.
    selector = ATTRIBUTE_SELECTORS.get(key, "*")
    return selector, lambda row: key in row["attributes"] and test(row["attributes"][key])


def filter_rows(rows, name, source, work=None):
    if name in ("internal:has-text", "internal:has-not-text"):
        require(not any(row.get("text_truncated") or row.get("match_truncated") for row in rows), "Text query exceeded the read limit")
        test = matcher(source, work)
        return [row for row in rows if row["tag"] not in ("script", "style", "head", "template")
                and test(row.get("match_text", row["text"])) != (name == "internal:has-not-text")]
    if name == "visible":
        return [row for row in rows if row["visible"] == (source == "true")]
    raise LocatorError("Unsupported selector engine")


class Query:
    """One evaluation only. Each extra CSS query and each page must match its revision."""
    def __init__(self, page, *, attribute=None, markup=False):
        self.page = page
        self.attribute = attribute
        self.markup = markup
        self.revision = None
        self.cache = {}
        self.remaining = 32
        self.scoped_candidates = 250_000
        self.work = Work()
        self.tree = None
        self.has_open_roots = False

    async def xpath(self, source, rows, mode=None):
        path = Path(source)
        if self.tree is None:
            self.tree = Tree(await self.css("*"), self.work)
        if mode:
            return [row for row in rows if bool(self.tree.select(path, row)) == (mode == "internal:has")]
        return self.tree.query(path, rows)

    async def batches(self, selector, *, filtered=False):
        if selector in self.cache:
            yield self.cache[selector]
            return
        offset = 0
        # Option positions only make sense in a scan that also includes
        # every sibling option and its owning select.
        options = selector in ("*", ROLE_TAGS["option"] + ",[role]", "input,select,option")
        selections = {}
        while True:
            self.remaining -= 1
            require(self.remaining >= 0 and (filtered or offset < 1000), "Locator scan limit exceeded")
            args = dict(selector=selector, locator=True, limit=100)
            if self.attribute is not None:
                args["locator_attribute"] = self.attribute
            if getattr(self.page, "read_shadow", False):
                args["locator_shadow"] = True
            if self.markup:
                args["locator_markup"] = True
            if self.revision is not None:
                args["revision"] = self.revision
            if offset:
                args["offset"] = offset
            data = await self.page.call("dashdom_extract", **args)
            require("revision" in data and "truncated" in data, "DashDOM locator support required")
            if self.revision is None:
                self.revision = data["revision"]
                await self.page.update_url(data["url"])
            require(self.revision == data["revision"], "Locator revision changed")
            if data.get("has_open_roots"):
                self.has_open_roots = True
            rows = data["elements"]
            require(len(rows) <= 100, "Invalid locator page")
            offset += len(rows)
            if data["truncated"]:
                require(rows and data.get("next_offset") == offset, "Incomplete locator scan")
            if options:
                # A select may be on an earlier page than its options. Keep
                # only the live state, never the static selected attribute.
                for row in rows:
                    if "options" in row:
                        selections[row["reference"]] = iter([o["selected"] for o in row["options"]])
                    elif row["tag"] == "option":
                        owner = next((selections[r] for r in row["ancestors"] if r in selections), None)
                        if owner is not None:
                            selected = next(owner, None)
                            require(selected is not None, "Incomplete select options")
                            row["selected"] = selected
            yield rows
            if not data["truncated"]:
                break

    async def css(self, selector):
        if selector in self.cache:
            return self.cache[selector]
        if selector.lower() in ("input:checked", "option:checked", ":checked"):
            # Use live checkbox and selection state, including changes made
            # since parsing. The static checked/selected attributes can differ.
            tag = selector.lower().split(":")[0]
            rows = await self.css("input,select,option")
            return [row for row in rows if (not tag or row["tag"] == tag) and (
                row["tag"] == "option" and row.get("selected") or
                row["tag"] == "input" and row["attributes"].get("type", "").lower() in
                ("checkbox", "radio") and row["checked"])]
        rows = []
        async for batch in self.batches(selector):
            rows.extend(batch)
            require(len(rows) <= 1000, "Locator scan limit exceeded")
        self.cache[selector] = rows
        return rows

    async def description(self, row):
        attrs = row["attributes"]
        refs = list(dict.fromkeys(attrs.get("aria-describedby", "").split()))
        require(len(refs) <= 16, "Too many description references")
        if refs:
            labels = {}
            for item in await self.css("[id]"):
                if item.get("shadow_host") != row.get("shadow_host"):
                    continue
                key = item["attributes"].get("id")
                if key in refs and key not in labels:
                    require(not item["text_truncated"], "Description exceeds the read limit")
                    labels[key] = item["text"]
            if labels:
                value = normalize(" ".join(labels[key] for key in refs if key in labels))
                require(len(value) <= 4000, "Description exceeds the read limit")
                return value
        hint = attrs.get("aria-description") or attrs.get("title", "")
        return normalize(hint) if "aria-description" in attrs or hint != row.get("name") else ""

    async def labels(self, source):
        # Resolve associations across batches, including labels after their
        # controls and names supplied by nodes outside a locator's scope.
        # ID references and implicit labels stay inside one physical root.
        identifiers, targets, wrapping = {}, set(), set()
        candidates = []
        test = matcher(source, self.work)
        async for batch in self.batches(LABEL_SELECTOR, filtered=True):
            for row in batch:
                attrs, ref, tag = row["attributes"], row["reference"], row["tag"]
                tree = row.get("shadow_host")
                if attrs.get("id"):
                    identifiers.setdefault((tree, attrs["id"]), ref)
                if tag == "label":
                    if "for" in attrs:
                        targets.add((tree, attrs["for"]))
                    else:
                        wrapping.add((tree, ref))
                native = tag in LABELABLE and not (
                    tag == "input" and attrs.get("type", "").lower() == "hidden")
                wrapped = wrapping.intersection((tree, r) for r in row["ancestors"]) if native else set()
                # Consume the first labelable descendant even when its name
                # does not match. Never transfer the label to a later field.
                wrapping.difference_update(wrapped)
                direct = bool(wrapped or attrs.get("aria-label", "").strip())
                target = (tree, attrs["id"]) if native and attrs.get("id") else None
                if (direct or target or attrs.get("aria-labelledby")) and test(row["name"]):
                    candidates.append((row, direct, target))
                    require(len(candidates) <= 1000, "Locator scan limit exceeded")
        return [row for row, direct, target in candidates
                if direct or (target in targets and identifiers.get(target) == row["reference"])
                or any((row.get("shadow_host"), key) in identifiers
                       for key in row["attributes"].get("aria-labelledby", "").split())]

    async def semantic(self, name, source, roots):
        # Inspect up to the shared call budget without materializing a full
        # document. Always finish the scan before deciding strictness.
        key = (name, source)
        text = name in ("internal:text", "text")
        if key not in self.cache and name == "internal:label":
            self.cache[key] = await self.labels(source)
        if key not in self.cache:
            if text:
                selector = "*"
                test = matcher(source, self.work)

                def keep(row):
                    return row["tag"] not in ("script", "style", "head", "template") and (
                        row["text_truncated"] or row.get("match_truncated") or test(row.get("match_text", row["text"])))
            elif name in ("internal:attr", "internal:testid"):
                selector, keep = attribute_filter(source, self.work)
            else:
                selector, keep = role_filter(source, self.work)
            rows = []
            async for batch in self.batches(selector, filtered=True):
                rows.extend(row for row in batch if keep(row))
                require(len(rows) <= 1000, "Locator scan limit exceeded")
            if text:
                # Even a truncated ancestor cannot be the smallest match
                # when a known matching descendant appears on a later page.
                ancestors = {ref for row in rows if not (row["text_truncated"] or row.get("match_truncated"))
                             for ref in row["ancestors"]}
                rows = [row for row in rows if row["reference"] not in ancestors]
            self.cache[key] = rows
        rows = self.within(roots, self.cache[key])
        if text:
            require(not any(row["text_truncated"] or row.get("match_truncated") for row in rows), "Text query exceeded the read limit")
        return rows

    def spend(self, visits):
        self.scoped_candidates -= visits
        require(self.scoped_candidates >= 0, "Scoped locator scan limit exceeded")

    def within(self, roots, candidates, direct=False):
        if roots is None:
            return candidates
        self.spend(len(candidates) + len(roots))
        parents = {row["reference"] for row in roots}
        if direct:
            return [row for row in candidates if row["ancestors"] and row["ancestors"][0] in parents]
        return [row for row in candidates if parents.intersection(row["ancestors"])]

    async def ordered(self, refs):
        # Element IDs can predate a DOM move. Read document order on the
        # pinned revision without retaining unrelated rows.
        require(len(refs) <= 1000, "Locator scan limit exceeded")
        rows = []
        order = {}
        if refs:
            async for batch in self.batches("*", filtered=True):
                self.spend(len(batch))
                for row in batch:
                    order[row["reference"]] = len(order)
                rows.extend(row for row in batch if row["reference"] in refs)
                if len(rows) == len(refs):
                    break
            require(len(rows) == len(refs), "Incomplete locator union")
            if any(r.get("shadow_host") for r in rows):
                # A union visits each host's shadow children immediately after
                # its light children, before the next sibling. A single selector
                # instead visits the document first, then open roots.
                self.spend(sum(len(r["ancestors"]) + 1 for r in rows))
                rows.sort(key=lambda r: [order[a] for a in reversed(r["ancestors"])]
                          + [order[r["reference"]]])
        return rows

    async def resolve(self, parsed, depth=0, root=None):
        require(depth <= 3 and isinstance(parsed, dict))
        parts = parsed.get("parts")
        require(isinstance(parts, list) and 0 < len(parts) <= 20)
        rows = [root] if root is not None else None
        for part in parts:
            require(isinstance(part, dict))
            name, source = part["name"], part["source"]
            require(isinstance(name, str) and isinstance(source, str) and len(source) <= 4096)
            if name == "internal:describe":
                require(rows is not None)
            elif name == "xpath":
                rows = await self.xpath(source, rows)
            elif name == "aria-ref":
                require(rows is None and re.fullmatch(r"e[0-9]{8,26}", source))
                rows = [r for r in await self.css("*") if r["visible"]
                        and r.get("role") and aria_ref(r, self.revision) == source]
                require(len(rows) == 1, "Stale accessibility reference")
            elif name == "nth":
                require(rows is not None and re.fullmatch(r"-?\d{1,8}", source))
                at = int(source)
                rows = [rows[at]] if -len(rows) <= at < len(rows) else []
            elif name in ("internal:chain", "internal:has", "internal:has-not", "internal:and", "internal:or"):
                require(rows is not None)
                nested = part["body"]["parsed"]
                require(isinstance(nested, dict) and isinstance(nested.get("parts"), list)
                        and nested["parts"] and isinstance(nested["parts"][0], dict))
                if name in ("internal:has", "internal:has-not") and nested["parts"][0]["name"] == "xpath":
                    require(len(nested["parts"]) == 1, "Unsupported scoped XPath filter")
                    rows = await self.xpath(nested["parts"][0]["source"], rows, name)
                    continue
                if name == "internal:chain":
                    joined = {}
                    for parent in rows:
                        for child in await self.resolve(nested, depth + 1, root=parent):
                            joined.setdefault(child["reference"], child)
                    rows = list(joined.values())
                    continue
                if name in ("internal:has", "internal:has-not") and (
                        len(nested["parts"]) > 1 or nested["parts"][0]["source"].startswith((":scope", ">"))):
                    # Positions and chains have to be evaluated for each
                    # candidate, so first/last refer to its own descendants.
                    rows = [row for row in rows if bool(await self.resolve(nested, depth + 1, root=row))
                            == (name == "internal:has")]
                    continue
                subset = await self.resolve(nested, depth + 1, root=root)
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
                        rows = await self.ordered(refs)
            elif name in ("internal:has-text", "internal:has-not-text", "visible"):
                require(rows is not None)
                rows = filter_rows(rows, name, source, self.work)
            elif name in ("internal:role", "role", "internal:text", "text",
                          "internal:label", "internal:attr", "internal:testid"):
                rows = await self.semantic(name, source, rows)
            elif name == "css":
                rows = await CSS(self).select(part, rows)
            else:
                raise LocatorError("Unsupported selector engine")
        return rows
