"""Interpret Playwright's structured CSS extensions over bounded locator records."""
import json

from locator_limits import UNDEFINED, require


def normalize(value):
    return " ".join(value.replace("\u200b", "").replace("\u00ad", "").split())


class CSS:
    def __init__(self, query):
        self.query = query
        self.steps_left = 20

    def validate(self, groups, depth=0):
        """Keep plain CSS with the worker. Validate every branch of custom CSS."""
        require(isinstance(groups, list) and groups and depth <= 3, "Unsupported CSS group or depth")
        custom = False
        for group in groups:
            require(isinstance(group, dict) and isinstance(group.get("simples"), list) and group["simples"])
            steps = group["simples"]
            self.steps_left -= len(steps)
            require(self.steps_left >= 0, "CSS step limit exceeded")
            for i, step in enumerate(steps):
                selector, glue = step["selector"], step["combinator"]
                require(glue in ("", ">", "+", "~") and (not glue or i < len(steps) - 1))
                css, functions = selector.get("css", UNDEFINED), selector["functions"]
                require(isinstance(functions, list) and len(functions) <= 8)
                require((css is UNDEFINED and functions) or isinstance(css, str) and 0 < len(css) <= 4096)
                for func in functions:
                    name, args = func["name"], func["args"]
                    require(isinstance(args, list))
                    if name in ("is", "where", "not", "has"):
                        custom |= self.validate(args, depth + 1)
                        continue
                    custom = True
                    if name in ("visible", "scope"):
                        require(not args and (name != "scope" or i == 0), "Unsupported scope or visibility")
                    elif name in ("has-text", "text", "text-is", "text-matches"):
                        require((len(args) == 1 or name == "text-matches" and len(args) == 2)
                                and all(isinstance(a, str) and len(a) <= 4096 for a in args),
                                "Invalid CSS text arguments")
                        if len(args) == 2:
                            require(all(c in "imsu" for c in args[1]), "Unsupported regular expression flags")
                    elif name == "nth-match":
                        require(len(args) >= 2 and type(args[-1]) is int and args[-1] > 0,
                                "CSS nth-match requires a positive index")
                        self.validate(args[:-1], depth + 1)
                    else:
                        require(False, "Unsupported CSS function")
        return custom

    async def select(self, part, roots):
        groups = part["body"]
        if not self.validate(groups):
            matches = await self.query.css(part["source"])
            # A native selector cannot see through a shadow host. Resolve
            # relations across open roots from Playwright's parsed steps.
            if not getattr(self.query, "has_open_roots", False) or all(
                len(group["simples"]) == 1 and not group["simples"][0]["selector"]["functions"]
                for group in groups
            ):
                rows = self.query.within(roots, matches)
                if len(groups) > 1 and any(r.get("shadow_host") for r in rows):
                    return await self.query.ordered({r["reference"] for r in rows})
                return rows
        # Each chained locator has a separate scope for positions and relations.
        if roots is None or len(roots) <= 1:
            return await self.groups(groups, roots)
        refs = set()
        for root in roots:
            refs.update(row["reference"] for row in await self.groups(groups, [root]))
        return await self.query.ordered(refs)

    async def groups(self, groups, roots):
        refs = set()
        for group in groups:
            current, glue = roots, ""
            for step in group["simples"]:
                selector = step["selector"]
                functions = selector["functions"]
                css = selector.get("css", UNDEFINED)
                scoped = any(f["name"] == "scope" for f in functions)
                if scoped:
                    rows = roots if roots is not None else await self.query.css(":root")
                    if css is not UNDEFINED:
                        rows = self.intersect(rows, await self.query.css(css))
                else:
                    rows = await self.query.css(css if css is not UNDEFINED else "*")
                    if glue in ("+", "~"):
                        rows = await self.siblings(current, rows, glue)
                    else:
                        rows = self.query.within(current, rows, direct=glue == ">")
                for func in functions:
                    rows = await self.apply(rows, func["name"], func["args"], roots)
                current, glue = rows, step["combinator"]
            if len(groups) == 1:
                return current
            refs.update(row["reference"] for row in current)
        return await self.query.ordered(refs)

    def intersect(self, rows, matches, negate=False):
        self.query.spend(len(matches) + len(rows))
        refs = {row["reference"] for row in matches}
        return [r for r in rows if (r["reference"] in refs) != negate]

    async def siblings(self, current, candidates, glue):
        # Include non-matching elements when testing immediate adjacency.
        document = await self.query.css("*")
        self.query.spend(len(document) + len(current))
        refs = {r["reference"] for r in current}
        parents, following = set(), []
        for row in document:
            if row["ancestors"]:
                # Host children and top-level shadow children are separate
                # sibling lists, even though both can match a child step.
                parent = (row.get("shadow_host"), row["ancestors"][0])
                if parent in parents:
                    following.append(row)
                if row["reference"] in refs:
                    parents.add(parent)
                elif glue == "+":
                    parents.discard(parent)
        return self.intersect(candidates, following)

    async def apply(self, rows, name, args, roots):
        self.query.spend(1 + len(rows))
        if name == "scope":
            return rows
        if name == "visible":
            return [row for row in rows if row["visible"]]
        if name in ("has-text", "text-is"):
            needle = normalize(args[0])
            rows = [r for r in rows if r["tag"] not in ("script", "style", "head", "template")]
            require(not any(r["text_truncated"] for r in rows), "Text query exceeded the read limit")
            if name == "text-is":
                # A missing key means one direct run equal to the whole text.
                # An empty list means all text came from descendants.
                require(all(r.get("text_runs", []) is not None for r in rows),
                        "Direct text run limit exceeded")
                return [r for r in rows if any(normalize(s) == needle
                        for s in r.get("text_runs", [r["text"]]) or [""])]
            require(not any(r.get("match_truncated") for r in rows), "Text query exceeded the read limit")
            needle = needle.casefold()
            return [r for r in rows if needle in normalize(r.get("match_text", r["text"])).casefold()]
        if name in ("text", "text-matches"):
            if name == "text-matches":
                pattern = "/" + args[0] + "/" + (args[1] if len(args) == 2 else "")
            else:
                pattern = json.dumps(args[0], ensure_ascii=False) + "i"
            return self.intersect(rows, await self.query.semantic("text", pattern, None))
        if name == "has":
            return [row for row in rows if await self.groups(args, [row])]
        if name == "nth-match":
            matches = await self.groups(args[:-1], roots)
            return self.intersect(rows, matches[args[-1] - 1:args[-1]])
        require(name in ("is", "not", "where"))
        return self.intersect(rows, await self.groups(args, roots), negate=name == "not")
