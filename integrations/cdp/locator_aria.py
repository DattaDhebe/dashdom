"""Bounded, markup-based accessibility snapshots for Playwright and AI clients."""
import re

from locator_query import aria_ref, normalize, require
from locator_values import UNDEFINED, content


def describe(row, role, *, active):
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
    if row["disabled"]:
        node["disabled"] = True
    if role in ("checkbox", "switch", "radio"):
        node["checked"] = row["checked"]
    if "required" in attrs:
        node["required"] = True
    for key in ("expanded", "pressed", "selected"):
        value = attrs.get("aria-" + key)
        if value in ("true", "false"):
            node[key] = value == "true"
    if "selected" in row:
        node["selected"] = row["selected"]
    if role == "link" and attrs.get("href"):
        node["url"] = attrs["href"]
    if attrs.get("placeholder"):
        node["placeholder"] = attrs["placeholder"]
    return node


async def snapshot(query, root, options):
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
            node = describe(row, role, active=options.get("doNotRenderActive") is not True)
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
