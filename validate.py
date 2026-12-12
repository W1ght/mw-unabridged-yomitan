"""Fast structural check of a built zip against Yomitan's term-bank schema rules.

Usage: python validate.py <dict.zip> [term-bank-schema.json]
Allowed keys per tag and style properties are read from the official schema
(ext/data/schemas/dictionary-term-bank-v3-schema.json); the full jsonschema run is
too slow on deeply nested structured content.
"""
import json
import sys
import zipfile

sys.stdout.reconfigure(encoding="utf-8")
zpath = sys.argv[1]
schema = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 else None
ALLOWED, STYLE = {}, set()
if schema:
    def walk(o):
        if isinstance(o, dict):
            props = o.get("properties", {})
            if "tag" in props:
                t = props["tag"]
                for name in ([t["const"]] if "const" in t else t.get("enum", [])):
                    ALLOWED[name] = set(props)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(schema)
    STYLE = set(schema["definitions"]["structuredContentStyle"]["properties"])

errors = []


def check(node, path):
    if isinstance(node, str):
        return
    if isinstance(node, list):
        for i, c in enumerate(node):
            check(c, path + [i])
        return
    if not isinstance(node, dict) or "tag" not in node:
        errors.append((path, "bad node", str(node)[:80]))
        return
    tag = node["tag"]
    if ALLOWED and tag not in ALLOWED:
        errors.append((path, "tag", tag))
    elif ALLOWED and set(node) - ALLOWED[tag]:
        errors.append((path, "keys", tag, sorted(set(node) - ALLOWED[tag])))
    if STYLE and set(node.get("style", {})) - STYLE:
        errors.append((path, "style", sorted(set(node["style"]) - STYLE)))
    for k, v in node.get("data", {}).items():
        if not isinstance(v, str):
            errors.append((path, "data", k))
    if "content" in node:
        check(node["content"], path + ["content"])


z = zipfile.ZipFile(zpath)
n = 0
for name in z.namelist():
    if not name.startswith("term_bank"):
        continue
    for r in json.loads(z.read(name)):
        n += 1
        if len(r) != 8 or not isinstance(r[5], list) or not r[5]:
            errors.append((r[0], "row shape"))
            continue
        for d in r[5]:
            if isinstance(d, dict) and d.get("type") == "structured-content":
                check(d["content"], [r[0]])
            elif isinstance(d, list):
                if len(d) != 2 or not isinstance(d[0], str) or not isinstance(d[1], list):
                    errors.append((r[0], "formOf shape"))
print("rows", n, "errors", len(errors))
for e in errors[:20]:
    print(e)
sys.exit(1 if errors else 0)
