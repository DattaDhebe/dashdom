"""Read a restricted XPath 1.0 element path from revision-bound, sanitized locator rows."""

from collections import defaultdict
import re

from locator_limits import require


# The extraction allowlist in src/document/semantics/locators.rs. Missing
# attributes outside this list cannot be distinguished from masked data.
ATTRIBUTES = frozenset("""
    id name class type alt title role placeholder for aria-label aria-labelledby
    aria-hidden aria-expanded aria-checked aria-selected aria-level aria-disabled
    aria-pressed data-testid data-test data-test-id disabled readonly checked selected
    multiple hidden required tabindex lang dir href
""".split())
AXES = {"child", "self", "parent", "ancestor", "ancestor-or-self", "descendant",
        "descendant-or-self", "preceding-sibling", "following-sibling"}
TOKEN = re.compile(r"""[ \t\r\n]*(//|::|\.\.|!=|<=|>=|[./@*\[\](),=<>-]|[0-9]{1,7}|"""
                   r"""[A-Za-z_][\w.-]*|'[^']*'|"[^"]*")""")
COMPARISONS = {"=": int.__eq__, "!=": int.__ne__, "<": int.__lt__, ">": int.__gt__,
               "<=": int.__le__, ">=": int.__ge__}


def supported(condition):
    require(condition, "Unsupported XPath selector")


class Path:
    def __init__(self, source):
        supported(isinstance(source, str) and len(source) <= 4096)
        source = source.strip()
        supported(source)
        self.tokens = []
        at = 0
        while at < len(source):
            token = TOKEN.match(source, at)
            supported(token and len(self.tokens) < 256)
            self.tokens.append(token[1])
            at = token.end()
        self.tokens.reverse()
        self.steps = []
        grouped = self.take("(")
        self.path()
        if grouped:
            self.expect(")")
            self.steps.append(("group", "*", self.predicates()))
            if self.tokens:
                supported(self.peek() in ("/", "//"))
                self.path()
        supported(not self.tokens and len(self.steps) <= 32)

    def peek(self):
        return self.tokens[-1] if self.tokens else None

    def pop(self):
        supported(self.tokens)
        return self.tokens.pop()

    def take(self, token):
        if self.peek() == token:
            self.tokens.pop()
            return True
        return False

    def expect(self, token):
        supported(self.take(token))

    def path(self):
        while True:
            if self.take("//"):
                # //li[1] means the first matching child of *each* parent.
                self.steps.append(("expand", "*", []))
            else:
                self.take("/")
            if self.take("."):
                axis, tag = "context", "*"
            elif self.take(".."):
                axis, tag = "parent", "*"
            else:
                axis, tag = "child", self.pop()
                if self.take("::"):
                    axis, tag = tag, self.pop()
                supported(axis in AXES and (tag == "*" or re.fullmatch(r"[A-Za-z_][\w.-]*", tag)))
            predicates = self.predicates()
            supported(axis != "context" or not predicates)
            self.steps.append((axis, tag, predicates))
            if self.peek() not in ("/", "//"):
                return

    def predicates(self):
        checks = []
        while self.take("["):
            checks.append(self.predicate())
            self.expect("]")
        return checks

    def index(self):
        if self.take("last"):
            self.expect("(")
            self.expect(")")
            offset = 0
            if self.take("-"):
                num = self.pop()
                supported(num.isdecimal())
                offset = int(num)
            return lambda count: count - offset
        num = self.pop()
        supported(num.isdecimal())
        return lambda count: int(num)

    def predicate(self):
        # A flat logical expression, with XPath's "and" before "or".
        if self.peek() == "last" or (self.peek() or "").isdecimal():
            index = self.index()
            return lambda row, leaf, pos, count, tree: pos == index(count)
        groups = [[self.condition()]]
        while self.peek() in ("and", "or"):
            if self.pop() == "or":
                groups.append([])
            groups[-1].append(self.condition())
        cost = sum(len(group) for group in groups)

        def evaluate(*args):
            args[-1].charge(cost)
            return any(all(test(*args) for test in group) for group in groups)
        return evaluate

    def condition(self):
        if self.take("not"):
            self.expect("(")
            check = self.condition()
            self.expect(")")
            return lambda *args: not check(*args)
        if self.take("position"):
            self.expect("(")
            self.expect(")")
            operator = self.pop()
            supported(operator in COMPARISONS)
            index = self.index()
            return lambda row, leaf, pos, count, tree: COMPARISONS[operator](pos, index(count))
        function = None
        if self.peek() in ("contains", "starts-with"):
            function = self.pop()
            self.expect("(")
        normalize = self.take("normalize-space")
        if normalize:
            self.expect("(")
        attr, direct = None, False
        if self.take("@"):
            attr = self.pop()
            supported(attr in ATTRIBUTES)
        elif self.take("text"):
            self.expect("(")
            self.expect(")")
            direct = True
        elif not (normalize and self.peek() == ")"):
            self.expect(".")
        if normalize:
            self.expect(")")
        if function:
            self.expect(",")
        elif self.peek() in ("=", "!="):
            function = self.pop()
        else:
            supported(attr and not normalize)
            return lambda row, *_: attr in row["attributes"]
        literal = self.pop()
        supported(literal.startswith(("'", '"')))
        needle = literal[1:-1]
        if function in ("contains", "starts-with"):
            self.expect(")")

        def compare(row, leaf, pos, count, tree):
            if attr:
                value = row["attributes"].get(attr)
                if value is None:
                    if not normalize and function in ("=", "!="):
                        return False
                    value = ""
            else:
                supported(not direct or leaf)
                require(not row.get("text_truncated"), "Text query exceeded the read limit")
                value = row["text"]
                if direct and not value and not normalize and function in ("=", "!="):
                    return False
            tree.charge(len(value) // 64)
            if normalize:
                value = re.sub(r"[ \t\r\n]+", " ", value).strip(" ")
            if function == "contains":
                return needle in value
            if function == "starts-with":
                return value.startswith(needle)
            return (value == needle) == (function == "=")
        return compare


class Tree:
    """None is a virtual document parent. Every real node is a stable reference."""

    def __init__(self, rows, work):
        self.work = work
        self.nodes = {row["reference"]: row for row in rows}
        self.children = defaultdict(list)
        # XPath axes use physical DOM parents. Use a separate virtual
        # root per open tree, reachable only from a scope in that tree.
        self.parents = {}
        self.slot = {}
        self.order = {None: -1}
        for i, (ref, row) in enumerate(self.nodes.items()):
            parents = row["ancestors"]
            host = row.get("shadow_host")
            if host is not None:
                require(host in parents, "Incomplete shadow tree")
                parents = parents[:parents.index(host)]
            self.parents[ref] = parents
            parent = next(iter(parents), None if host is None else ("shadow", host))
            require(not parents or parent in self.nodes, "Incomplete locator tree")
            self.order[ref] = i
            self.slot[ref] = len(self.children[parent])
            self.children[parent].append(ref)

    def charge(self, count=1):
        self.work.xpath -= count
        require(self.work.xpath >= 0, "XPath work limit exceeded")

    def axis(self, ref, name):
        if name in ("self", "ancestor-or-self", "descendant-or-self", "expand"):
            if ref is not None or name == "expand":
                yield ref
        if name == "child":
            yield from self.children[ref]
        elif name in ("descendant", "descendant-or-self", "expand"):
            pending = list(reversed(self.children[ref]))
            while pending:
                child = pending.pop()
                yield child
                pending.extend(reversed(self.children[child]))
        elif ref is not None:
            parents = self.parents[ref]
            if name == "parent" and parents:
                yield parents[0]
            elif name in ("ancestor", "ancestor-or-self"):
                yield from parents
            elif name.endswith("-sibling"):
                host = self.nodes[ref].get("shadow_host")
                siblings = self.children[next(iter(parents), None if host is None else ("shadow", host))]
                if name == "preceding-sibling":
                    yield from reversed(siblings[:self.slot[ref]])
                else:
                    yield from siblings[self.slot[ref] + 1:]

    def filter(self, refs, predicates):
        for check in predicates:
            self.charge(len(refs))
            refs = [ref for pos, ref in enumerate(refs, 1)
                    if check(self.nodes[ref], not self.children[ref], pos, len(refs), self)]
        return refs

    def select(self, path, scope):
        current = [None] if scope is None else [scope["reference"]]
        for axis, tag, predicates in path.steps:
            if axis == "context":
                continue
            if axis == "group":
                current = self.filter([ref for ref in current if ref is not None], predicates)
                continue
            selected = set()
            for ref in current:
                self.charge()
                local = []
                for child in self.axis(ref, axis):
                    self.charge()
                    if tag == "*" or self.nodes[child]["tag"] == tag:
                        local.append(child)
                # Position predicates use axis order, e.g. nearest ancestor first.
                selected.update(self.filter(local, predicates))
            current = sorted(selected, key=self.order.get)
        return [ref for ref in current if ref is not None]

    def query(self, path, scopes=None):
        selected = set()
        for scope in [None] if scopes is None else scopes:
            selected.update(self.select(path, scope))
        return [row for ref, row in self.nodes.items() if ref in selected]
