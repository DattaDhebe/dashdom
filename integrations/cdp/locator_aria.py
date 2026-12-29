"""Bounded, markup-based accessibility snapshots for Playwright and AI clients."""
import json
import re

from locator_patterns import Pattern
from locator_query import aria_ref, normalize, require
from locator_values import UNDEFINED, content


def describe(row, role, *, active, assertions=False):
    node = {"role": role}
    if row.get("name"):
        node["name"] = row["name"]
    attrs = row["attributes"]
    if role == "heading":
        level = attrs.get("aria-level", row["tag"][1:])
        if re.fullmatch("[1-9][0-9]?", level):
            node["level"] = int(level)
    if row["focused"] and active:
        node["active"] = True
    if row["disabled"] or assertions and row["tag"] in ("button", "input", "textarea", "select", "option"):
        node["disabled"] = row["disabled"]
    if role in ("checkbox", "switch", "radio"):
        node["checked"] = row["checked"]
    if "required" in attrs or assertions and row["tag"] in ("input", "textarea", "select"):
        node["required"] = "required" in attrs
    for key in ("expanded", "pressed", "selected"):
        value = attrs.get("aria-" + key)
        if value in ("true", "false"):
            node[key] = value == "true"
    if attrs.get("aria-checked") == "mixed" and role == "checkbox" and row["tag"] != "input":
        node["checked"] = "mixed"
    if attrs.get("aria-pressed") == "mixed" and role == "button":
        node["pressed"] = "mixed"
    if "selected" in row:
        node["selected"] = row["selected"]
    if role == "link" and attrs.get("href"):
        node["url"] = attrs["href"]
    if attrs.get("placeholder"):
        node["placeholder"] = attrs["placeholder"]
    return node


async def snapshot(query, root, options, *, assertions=False):
    mode = options.get("mode", "default")
    require(mode in ("default", "ai") and options.get("boxes") is not True,
            "Only layout-free accessibility snapshots are available")
    maximum = options.get("depth", UNDEFINED)
    if maximum is UNDEFINED:
        maximum = 32
    require(type(maximum) is int and 0 <= maximum <= 32, "Invalid accessibility depth")
    rows = await query.css("*")
    root_id = root["reference"]
    nodes = {}
    result = []
    parents = {row["ancestors"][0] for row in rows if row["ancestors"]}
    for row in rows:
        ref = row["reference"]
        if not row["visible"] or (ref != root_id and root_id not in row["ancestors"]):
            continue
        parent = next((nodes[r] for r in row["ancestors"] if r in nodes), None)
        depth = parent[1] + 1 if parent else 0
        if depth > maximum:
            continue
        role = row.get("role")
        if role and re.fullmatch("[a-z][a-z0-9-]{0,48}", role) and role not in ("none", "presentation"):
            node = describe(row, role, active=options.get("doNotRenderActive") is not True,
                            assertions=assertions)
            if mode == "ai":
                node["ref"] = aria_ref(row, query.revision)
            nodes[ref] = (node, depth)
            if ref not in parents and row["tag"] not in ("input", "textarea"):
                text = normalize(content(row))
                if text and text != node.get("name"):
                    node["text"] = text
        else:
            # Only text leaves are unambiguous. Flattening an ancestor would
            # repeat descendants and include text from hidden subtrees.
            if ref in parents or row["tag"] in ("textarea", "input"):
                continue
            text = normalize(content(row))
            if not text or (parent and text == parent[0].get("name")):
                continue
            node = {"role": "text", "text": text}
        children = parent[0].setdefault("children", []) if parent else result
        children.append(node)
    return result


def match_snapshot(tree, template, work):
    """Compare Playwright's parsed ARIA template to the same tree used by aria_snapshot().

    A fragment matches an ordered group of siblings. In contain mode the
    matching siblings may have unrelated nodes between them.
    """
    states = {"checked", "disabled", "expanded", "level", "pressed", "required", "selected"}
    nodes = 128
    comparisons = 25_000

    def text_test(value):
        require(isinstance(value, dict), "Invalid ARIA text")
        raw, normalized = value["raw"], value["normalized"]
        require(isinstance(raw, str) and isinstance(normalized, str))
        pattern = None
        if len(raw) > 1 and raw.startswith("/") and raw.endswith("/"):
            pattern = Pattern(raw[1:-1], work=work)
        return lambda text: text in (raw, normalized) or bool(pattern and pattern.search(text))

    def prepare(spec, depth=0):
        nonlocal nodes
        nodes -= 1
        require(nodes >= 0 and depth <= 12, "ARIA template exceeds the node or depth limit")
        require(isinstance(spec, dict), "Invalid ARIA template")
        if spec.get("kind") == "text":
            require(spec.keys() == {"kind", "text"})
            test = text_test(spec["text"])
            return lambda current, deep: current["role"] == "text" and test(current["text"])
        require(spec.get("kind") == "role" and spec.keys() <= states | {
            "kind", "role", "name", "children", "props", "containerMode"}, "Unsupported ARIA template")
        role, name = spec["role"], spec.get("name", "")
        require(isinstance(role, str) and isinstance(name, (str, dict)))
        if isinstance(name, dict):
            require(name.keys() == {"pattern"})
            pattern = Pattern(name["pattern"], work=work)
            name_test = lambda text: bool(text) and pattern.search(text)
        else:
            name_test = lambda text: not name or text == name
        props = spec.get("props", {})
        require(isinstance(props, dict) and props.keys() <= {"url", "placeholder"},
                "Unsupported ARIA property")
        properties = {k: text_test(v) for k, v in props.items()}
        fields = spec.keys() & states
        children = spec.get("children", [])
        require(isinstance(children, list))
        expected = [prepare(child, depth + 1) for child in children]
        mode = spec.get("containerMode")
        require(mode in (None, "contain", "equal", "deep-equal"), "Unsupported ARIA children mode")

        def test(current, deep):
            if current["role"] == "text" or role not in ("fragment", current["role"]):
                return False
            if not name_test(current.get("name", "")):
                return False
            if any(current.get(key) != spec[key] for key in fields):
                return False
            if any(key not in current or not check(current[key]) for key, check in properties.items()):
                return False
            effective = mode or ("deep-equal" if deep else "contain")
            actual = children_of(current)
            if effective == "contain":
                sequence = iter(actual)
                return all(any(compare(check, child, False) for child in sequence) for check in expected)
            return len(expected) == len(actual) and all(
                compare(check, child, effective == "deep-equal") for check, child in zip(expected, actual))
        return test

    def children_of(node):
        if node["role"] != "text" and "text" in node:
            return [{"role": "text", "text": node["text"]}]
        return node.get("children", [])

    def compare(check, current, deep):
        nonlocal comparisons
        comparisons -= 1
        require(comparisons >= 0, "ARIA comparison limit exceeded")
        return check(current, deep)

    test = prepare(template)
    pending = [{"role": "fragment", "children": tree}]
    while pending:
        current = pending.pop()
        if compare(test, current, False):
            return True
        pending.extend(reversed(children_of(current)))
    return False


async def expect_snapshot(query, root, options):
    tree = await snapshot(query, root, {}, assertions=True)
    matches = match_snapshot(tree, options["expectedValue"], query.work)
    raw = ""
    if matches == options["isNot"]:
        raw = json.dumps(tree, ensure_ascii=False, separators=(",", ":"))[:4096]
    return {"matches": matches, "log": "", "received": {"value": {"raw": raw}}}
