"""Playwright utility values, DOM state checks and assertion results. No client code runs."""
import json
import re

from locator_query import normalize, require, LocatorError
from locator_limits import UNDEFINED, Work
from locator_patterns import Pattern

NO_RESULT = "--playwright--no--result--value--"


def decode(value, depth=0):
    require(depth < 40)
    if isinstance(value, list):
        if value and value[0] == "a":
            return [decode(item, depth + 1) for item in value[1:]]
        require(value and value[0] == "o" and len(value) % 2 and all(
            isinstance(k, str) for k in value[1::2]))
        return {k: decode(v, depth + 1) for k, v in zip(value[1::2], value[2::2])}
    if value == {"v": "undefined"}:
        return UNDEFINED
    if value == {"v": "null"}:
        return None
    return value


def encode(value):
    if value is UNDEFINED:
        return {"v": "undefined"}
    if value is None:
        return {"v": "null"}
    if isinstance(value, list):
        return ["a", *(encode(item) for item in value)]
    if isinstance(value, dict):
        result = ["o"]
        for key, item in value.items():
            result.extend((key, encode(item)))
        return result
    return value


def answer(value):
    if value is UNDEFINED:
        return {"result": {"type": "undefined"}}
    kind = {int: "number", str: "string", bool: "boolean"}.get(type(value), "object")
    return {"result": {"type": kind, "value": encode(value)}}


def unwrap(params):
    prefix = "(utilityScript, ...handles) => utilityScript.evaluate("
    end = ", handles)"
    source = params["functionDeclaration"]
    require(isinstance(source, str) and len(source) < 65536 and
            source.startswith(prefix) and source.endswith(end))
    mode, returns, rest = source[len(prefix):-len(end)].split(", ", 2)
    require(mode in ("true", "false", "undefined") and returns in ("true", "false"))
    expression, args = json.loads("[" + rest + "]")
    require(isinstance(expression, str) and isinstance(args, list))
    return expression, [decode(value) for value in args]


def state(row, key):
    if key == "checked":
        require(row["role"] in ("radio", "checkbox", "switch"))
        return {"matches": row["checked"], "received": "checked" if row["checked"] else "unchecked",
                "isRadio": row["role"] == "radio"}
    if key == "focused":
        return {"matches": row["focused"], "received": "focused" if row["focused"] else "unfocused"}
    if key in ("editable", "readonly"):
        require(row["tag"] in ("textarea", "input", "select"))
        ok = not (row["readonly"] or row["disabled"])
        return {"matches": ok == (key == "editable"), "received": "editable" if ok else "readOnly"}
    if key in ("disabled", "enabled"):
        got = "disabled" if row["disabled"] else "enabled"
    elif key in ("visible", "hidden"):
        got = "visible" if row["visible"] else "hidden"
    elif key == "non-inert":
        got = "inert" if "inert" in row["attributes"] else "non-inert"
    else:
        raise LocatorError("Unsupported element state")
    return {"matches": key == got, "received": got}


def select_values(row, wanted):
    require(row["tag"] == "select" and isinstance(wanted, list) and len(wanted) <= 100)
    indexes = set()
    for item in wanted:
        require(isinstance(item, dict) and item and
                item.keys() <= {"label", "value", "index", "valueOrLabel"})
        for index, option in enumerate(row["options"]):
            if all((value in (option["value"], option["label"]) if key == "valueOrLabel"
                    else value == (index if key == "index" else option[key])) for key, value in item.items()):
                if option["disabled"]:
                    return None
                indexes.add(index)
                break
        else:
            return None
    values = [row["options"][i]["value"] for i in sorted(indexes)]
    # Backend selection uses exact values. Refuse an ambiguous conversion.
    require(all(sum(o["value"] == value for o in row["options"]) == 1 for value in values),
            "Ambiguous select value")
    return values


def content(row):
    require(not row["text_truncated"], "Locator text exceeds read limit")
    return row["text"]


def inner_text(row):
    # The worker filters hidden descendants. Collapse ordinary HTML spaces
    # without pretending to calculate line breaks from a rendered layout.
    raw = content(row)
    return re.sub(r"[ \t\r\n\f]+", " ", row.get("inner_text", raw)).strip(" ")


def field_value(row):
    require("value" in row, "Private or non-editable input value is unavailable")
    return row["value"]


def element_property(row, prop):
    tag, attrs = row["tag"], row["attributes"]
    if prop == "innerText":
        return inner_text(row)
    if prop == "textContent":
        return content(row)
    if prop == "value":
        return field_value(row)
    if prop in ("tagName", "nodeName"):
        return row["tag"].upper()
    if prop == "localName":
        return row["tag"]
    if prop == "nodeType":
        return 1
    if prop == "checked":
        require(tag == "input")
        return row["checked"]
    if prop in ("length", "selectedIndex"):
        require(tag == "select" and "options" in row, "Select options are unavailable")
        if prop == "length":
            return len(row["options"])
        return next((i for i, option in enumerate(row["options"]) if option["selected"]), -1)
    if prop == "disabled":
        require(tag in ("button", "fieldset", "input", "optgroup", "option", "select", "textarea"))
        return "disabled" in attrs
    if prop == "required":
        require(tag in ("input", "select", "textarea"))
        return "required" in attrs
    if prop == "multiple":
        require(tag in ("input", "select"))
        return "multiple" in attrs
    if prop == "href":
        return row.get("resolved_href", attrs.get("href", ""))
    if prop in ("id", "className", "title"):
        return row["attributes"].get("class" if prop == "className" else prop, "")
    if prop == "readOnly":
        require(row["tag"] in ("input", "textarea"))
        return "readonly" in row["attributes"]
    if prop == "name":
        require(tag in ("button", "fieldset", "form", "input", "output", "select", "textarea"))
        return attrs.get("name", "")
    if prop == "placeholder":
        require(tag in ("input", "textarea"))
        return attrs.get("placeholder", "")
    if prop == "alt":
        require(tag in ("img", "area", "input"))
        return attrs.get("alt", "")
    raise LocatorError("Unsupported element property")


def property_read(rows, expression, many):
    """Recognize a small grammar of property projections. Never evaluate JavaScript."""
    identifier = r"[A-Za-z_$][A-Za-z0-9_$]{0,48}"
    # Node wraps its single arrow parameter in parentheses. Python omits
    # them. Require a matching pair and the same identifier on both sides.
    arrow = rf"(?P<open>\()?(?P<name>{identifier})(?(open)\))\s*=>\s*(?P=name)\."
    if many:
        if re.fullmatch(arrow + "length", expression):
            return len(rows)
        mapping = re.fullmatch(arrow + r"map\((?P<projection>.+)\)", expression)
        require(mapping, "Unsupported collection read")
        expression = mapping["projection"]
    projection = re.fullmatch(arrow + r"(?P<property>.+)", expression)
    require(projection, "Unsupported element read")
    prop = projection["property"]
    attribute = re.fullmatch(r"""getAttribute\((['"])([\w:-]+)\1\)""", prop)

    def read(row):
        if attribute:
            return row["attributes"].get(attribute[2].lower())
        return element_property(row, prop)

    return [read(row) for row in rows] if many else read(rows[0])


def callback(row, args):
    method, data = args["callbackText"], args.get("taskData")
    if "result: element3.innerHTML" in method:
        require("inner_html" in row, "Locator markup support required")
        return row["inner_html"]
    if "result: element3.innerText" in method:
        return inner_text(row)
    if "result: element3.textContent" in method:
        return content(row)
    if "result: element3.value" in method:
        return field_value(row)
    if "result: element3.getAttribute(data.name)" in method:
        return row["attributes"].get(data["name"].lower())
    if "result: injected.elementState(element3, data.state)" in method:
        return state(row, data["state"])
    raise LocatorError("Unsupported locator read")


def expect_text(got, spec, work=None):
    require(isinstance(got, str))
    if isinstance(spec.get("regexSource"), str):
        flags = spec.get("regexFlags", "")
        require(isinstance(flags, str), "Unsupported regular expression")
        if spec.get("ignoreCase") is True and "i" not in flags:
            flags += "i"
        if spec.get("ignoreCase") is False:
            flags = flags.replace("i", "")
        return Pattern(spec["regexSource"], flags, work).search(got)
    require(isinstance(spec.get("string"), str), "Unsupported text expectation")
    expected = spec["string"]
    if spec.get("normalizeWhiteSpace"):
        got, expected = normalize(got), normalize(expected)
    if spec.get("ignoreCase") is True:
        got, expected = got.casefold(), expected.casefold()
    return expected in got if spec.get("matchSubstring") else expected == got


def expectation(rows, options, document=None):
    expr = options["expression"]
    values = options.get("expectedText") or []
    work = Work()
    text = inner_text if options.get("useInnerText") else content
    if expr in ("to.have.title", "to.have.url"):
        got = document["title" if expr == "to.have.title" else "url"]
        matches = expect_text(got, values[0], work)
    elif expr == "to.have.count":
        got = len(rows)
        matches = got == options["expectedNumber"]
    elif expr in ("to.contain.class", "to.contain.class.array", "to.have.class.array"):
        got = [row["attributes"].get("class", "") for row in rows]
        if expr == "to.have.class.array":
            matches = len(got) == len(values) and all(expect_text(a, b, work) for a, b in zip(got, values))
        else:
            matches = len(got) == len(values) and all(set(v["string"].split()) <= set(a.split())
                                                       for a, v in zip(got, values))
    elif expr in ("to.have.text.array", "to.contain.text.array", "to.have.values"):
        if expr == "to.have.values":
            got = [o["value"] for o in rows[0]["options"] if o["selected"]] if rows else []
        else:
            got = [text(row) for row in rows]
        if expr == "to.contain.text.array":
            actual = iter(got)
            matches = all(any(expect_text(item, v, work) for item in actual) for v in values)
        else:
            matches = len(got) == len(values) and all(expect_text(a, b, work) for a, b in zip(got, values))
    elif not rows:
        got = UNDEFINED
        matches = expr in ("to.be.hidden", "to.be.detached")
    else:
        row = rows[0]
        if expr in ("to.be.attached", "to.be.detached"):
            got = "attached"
            matches = expr == "to.be.attached"
        elif expr == "to.be.empty":
            got = field_value(row) if row["tag"] in ("input", "textarea") else content(row)
            matches = not got.strip()
        elif expr.startswith("to.be."):
            match = state(row, expr.removeprefix("to.be."))
            got, matches = match["received"], match["matches"]
            if expr == "to.be.checked" and options.get("expectedValue") is not UNDEFINED:
                requested = options.get("expectedValue", {})
                require(isinstance(requested, dict), "Invalid checkbox options")
                # Node sends absent optional properties as explicit undefined.
                # Their omission in the Python client has the same semantics.
                wanted = {k: v for k, v in requested.items() if v is not UNDEFINED}
                require(wanted.keys() <= {"checked", "indeterminate"}
                        and all(type(value) is bool for value in wanted.values()),
                        "Invalid checkbox options")
                mixed = (row["tag"] != "input" and row["role"] == "checkbox"
                         and row["attributes"].get("aria-checked") == "mixed")
                if wanted.get("indeterminate"):
                    require("checked" not in wanted, "Indeterminate and checked cannot be combined")
                    require(row["tag"] != "input", "Native input indeterminate state is unavailable")
                    matches = mixed
                else:
                    matches = not mixed and matches == wanted.get("checked", True)
                if mixed:
                    got = "mixed"
        elif expr == "to.have.attribute" and not values:
            got = row["attributes"].get(options["expressionArg"])
            matches = got is not None
        elif expr == "to.have.property":
            got = element_property(row, options["expressionArg"])
            expected = options["expectedValue"]
            matches = type(got) is type(expected) and got == expected
        else:
            if expr == "to.have.text":
                got = text(row)
            elif expr == "to.have.value":
                got = field_value(row)
            elif expr == "to.have.accessible.name":
                got = row.get("name")
            elif expr == "to.have.accessible.description":
                got = row["description"]
            elif expr == "to.have.role":
                got = row.get("role")
            else:
                key = {"to.have.id": "id", "to.have.class": "class",
                       "to.have.attribute.value": options.get("expressionArg")}.get(expr)
                require(key)
                got = row["attributes"].get(key)
            matches = got is not None and bool(values) and expect_text(got, values[0], work)
    return {"matches": matches, "log": "", "received": {"value": got, "ariaSnapshot": UNDEFINED}}
