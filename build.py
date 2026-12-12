"""Build a Yomitan dictionary from the Merriam-Webster Unabridged 2024 MDX (MWU Online 2024.07).

Usage:  python build.py <MWU2024.mdx> [out_dir]

The MDX bundles four dictionaries; only the Unabridged pages (keys without a
collegiate_ / thesaurus_ / medical_ / table_ prefix) are used. Each page is a scrape of
unabridged.merriam-webster.com made of <mean> blocks, one per homograph, and a page also
carries the blocks of related entries ("gave" carries all of "give"), so the same block
appears on many pages. This builder works per block, in two streaming passes:

1. metadata: every distinct block's headword and part of speech, verb inflections, and which
   headwords each page key leads to
2. output: each distinct block once, under its own headword, written straight into the zip

- page keys that are not a headword of their own ("takes") and the MDX's @@@LINK keys become
  Yomitan formOf rows pointing at the headword
- irregular past forms inside phrases ("gave up", "came across")
- site chrome (tabs, sound buttons, rhymes, pictures) is dropped; origin and related-word
  sections become collapsible <details>
- styles.css follows the Yomitan theme: colours are derived from --text-color, never fixed
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

from lxml import html as lhtml
from mdict_utils.base.readmdict import MDX

REVISION = "2026.12.12"
REPO = "W1ght/mw-unabridged-yomitan"
ZIP_NAME = "mw-unabridged-yomitan.zip"
TITLE = "Merriam-Webster Unabridged (2024)"
HERE = Path(__file__).resolve().parent
BANK = 4000

SPLIT = re.compile(rb'<mean show="\d+">(.*?)</mean>', re.S)
PREFIXED = re.compile(r"^[a-z]+_")
DROP_CLASS = {"search-toolbar", "play-pron", "audio-icon", "toggle-icon", "rhymes", "illustrations",
              "first-slash", "last-slash"}
DROP_TAG = {"link", "script", "style", "img", "hr"}
UNWRAP_CLASS = {"page-content", "well", "wordclick", "left-content", "col-12", "col", "row", "def-wrapper",
                "sub-well", "mw_t_a_link", "breakpoints", "breakpoint", "sb-0", "sb-1", "sb-2", "sb-3",
                "sb-4", "sb-5", "sb-6", "sb-7", "sb-8", "def-accordion-sections", "section-content",
                "text-uppercase", "text-lowercase", "ex-sent-group", "accordion", "accordion-group",
                "accordion-body", "vg-ins", "wordclick"}
# classes that styles.css uses; every other class is dropped to keep the banks small
KEEP_CLASS = {"hword", "fl", "prs", "pr", "if", "il", "ix", "vg", "sb", "sense", "sn", "num", "letter",
              "sub-num", "dt", "mw_t_bc", "ex-sent", "aq", "auth", "source", "aqdate", "mw_t_wi",
              "mw_t_sp", "mw_t_it", "mw_t_sx", "mw_t_dxt", "mw_t_mat", "mw_t_sc", "mw_t_d_link",
              "mw_t_et_link", "sl", "sd", "sdsense", "lb", "lbs", "sls", "wsls", "et", "snote", "note-txt",
              "cxl", "cxt", "cxl-ref", "dro", "drp", "uro", "ure", "va", "vl", "vr", "vrs", "wva", "wvl",
              "wvrs", "un", "unText", "uns", "ca", "intro", "cat", "syn", "sr", "srefs", "vd", "entry-attr",
              "entry-status", "mdash", "spl", "mw", "vis", "vi", "t", "utxt", "pun", "entry-header",
              "headword-row", "section", "custom-accordion", "toggle", "ix", "plural", "or", "also", "pseq",
              "dx-jump", "mw_t_qword", "bionw", "l", "caption", "synonym-discussion", "widget"}
TAG_STYLE = {"strong": {"fontWeight": "bold"}, "b": {"fontWeight": "bold"}, "em": {"fontStyle": "italic"},
             "i": {"fontStyle": "italic"}, "sup": {"fontSize": "0.7em", "verticalAlign": "super"},
             "sub": {"fontSize": "0.7em", "verticalAlign": "sub"}}
CLASS_STYLE = {"hword": {"fontWeight": "bold", "fontSize": "1.25em"}, "num": {"fontWeight": "bold"},
               "letter": {"fontWeight": "bold"}, "mw_t_bc": {"fontWeight": "bold"}}
KEEP = {"span", "div", "ol", "ul", "li", "details", "summary", "a", "br"}
BLOCK = {"h1", "h2", "h3", "p", "blockquote", "dl", "dt", "dd", "mwu", "mean"}
POS_RULE = {"verb": "v", "transitive verb": "v", "intransitive verb": "v", "noun": "n", "adjective": "adj",
            "adverb": "adv", "noun plural": "n", "plural noun": "n", "phrasal verb": "v_phr"}
PLACEHOLDERS = {"someone", "something", "somebody", "one's", "oneself", "someone's", "something's"}

sys.stdout.reconfigure(encoding="utf-8")
TAGRE = re.compile(r"<[^>]+>")


def ws(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "")


def norm_hw(s: str) -> str:
    return ws(s).replace("·", "").replace("‧", "").replace("ˈ", "").replace("ˌ", "").replace("–", "-").strip()


def block_meta(b: bytes):
    """(headword, homograph number, part-of-speech labels, inflections) from raw block HTML."""
    s = b.decode("utf-8", "replace")
    m = re.search(r'<h1 class="hword"[^>]*>(.*?)</h1>', s, re.S)
    hw_html = m.group(1) if m else ""
    hom = re.search(r"<sup>(.*?)</sup>", hw_html)
    hw = norm_hw(TAGRE.sub("", re.sub(r"<sup>.*?</sup>", "", hw_html)))
    head = s[: s.find('data-id="definition"')] if 'data-id="definition"' in s else s[:3000]
    fls = {ws(TAGRE.sub("", f)).strip() for f in re.findall(r'<span class="fl">(.*?)</span>', head, re.S)}
    ifs = [norm_hw(TAGRE.sub("", f)) for f in re.findall(r'<span class="if">(.*?)</span>', head, re.S)]
    cxl = re.findall(r'<a href="entry://([^"#]+)[^"]*" class="cxt">', s)
    return hw, (TAGRE.sub("", hom.group(1)).strip() if hom else ""), fls, ifs, cxl


def rules_for(hw: str, fls: set[str], verbs: set[str]) -> str:
    r = {POS_RULE[f] for f in fls if f in POS_RULE}
    if " " in hw:
        first = hw.split()[0]
        if "v" in r or first in verbs:
            return "v_phr"
        return "n" if "n" in r else ""
    return " ".join(sorted(r)) if r else ""


# ---------------------------------------------------------------- HTML -> structured content

class Converter:
    def node(self, el):
        tag = el.tag if isinstance(el.tag, str) else None
        if tag is None or tag in DROP_TAG:
            return None
        cls = (el.get("class") or "").split()
        if DROP_CLASS & set(cls):
            return None
        if UNWRAP_CLASS & set(cls) and not ({"custom-accordion"} & set(cls)):
            return self.children(el)  # list: spliced by the caller
        if "custom-accordion" in cls:  # origin / related-to -> collapsible details
            title = el.xpath("./h2")
            summary = ws(title[0].text_content()).replace("[+]", "").strip() if title else ""
            for h in title:
                h.getparent().remove(h)
            body = self.children(el)
            if not body:
                return None
            return {"tag": "details", "data": {"class": "mw-acc"}, "content": [
                {"tag": "summary", "data": {"class": "mw-acc-title"}, "content": summary}, *body]}
        name = tag if tag in KEEP else ("div" if tag in BLOCK else "span")
        kept = [c for c in cls if c in KEEP_CLASS]
        out: dict = {"tag": name}
        if kept:
            out["data"] = {"class": " ".join("mw-" + c for c in kept)}
        style = dict(TAG_STYLE.get(tag, {}))
        for c in kept:
            style.update(CLASS_STYLE.get(c, {}))
        if tag in ("ul", "ol"):
            style.update({"listStyleType": "none", "paddingLeft": "0", "margin": "0"})
        if style:
            out["style"] = style
        content = self.children(el)
        if tag == "a":
            href = el.get("href") or ""
            target = href[len("entry://"):].split("#")[0].strip() if href.startswith("entry://") else ""
            if not content:
                return None
            if not target or PREFIXED.match(target):
                return content
            inner = {"tag": "span", "content": content}
            if "data" in out:
                inner["data"] = out["data"]
            return {"tag": "a", "href": "?query=" + target + "&wildcards=off", "content": [inner]}
        if not content:
            return None
        if name == "span" and "data" not in out and "style" not in out:
            return content
        out["content"] = content
        return out

    def children(self, el) -> list:
        items: list = []

        def add(x):
            if isinstance(x, str):
                if not x:
                    return
                if items and isinstance(items[-1], str):
                    items[-1] = ws(items[-1] + x)
                elif x.strip() or (items and not _is_block(items[-1])):
                    items.append(ws(x))
            elif isinstance(x, list):
                for y in x:
                    add(y)
            elif x is not None:
                if _is_block(x) and items and isinstance(items[-1], str) and not items[-1].strip():
                    items.pop()
                items.append(x)

        add(ws(el.text) if el.text else "")
        for ch in el:
            add(self.node(ch))
            add(ws(ch.tail) if ch.tail else "")
        while items and isinstance(items[-1], str) and not items[-1].strip() \
                and (not isinstance(el.tag, str) or el.tag not in INLINE_TAGS):
            items.pop()
        if items and isinstance(items[0], str) and (not isinstance(el.tag, str) or el.tag not in INLINE_TAGS):
            items[0] = items[0].lstrip()  # block level only: inline " — W. W. Pierson" keeps its space
            if not items[0]:
                items.pop(0)
        return items


INLINE_TAGS = {"span", "a", "em", "strong", "b", "i", "sup", "sub", "small"}


def _is_block(n) -> bool:
    return isinstance(n, dict) and n.get("tag") in ("div", "ul", "ol", "li", "details")


def run_on_groups(dro):
    """Split a .dro div into (names, elements) per defined run-on: each .drp starts a group."""
    groups, cur = [], None
    for el in dro:
        if not isinstance(el.tag, str):
            continue
        if "drp" in (el.get("class") or "").split():
            names = [norm_hw(ws((el.text or "")))] + [norm_hw(ws(v.text_content())) for v in el.xpath(".//*[@class='va']")]
            cur = ([n.strip(" ,;") for n in names if " " in n.strip()], [el])
            groups.append(cur)
        elif cur is not None:
            cur[1].append(el)
    return [g for g in groups if g[0]]


# ---------------------------------------------------------------- build

def pages(mdx):
    limit = int(__import__("os").environ.get("LIMIT", "0"))
    for n, (kb, vb) in enumerate(mdx.items()):
        if limit and n >= limit:
            return
        k = ws(kb.decode("utf-8", "replace")).strip()
        if PREFIXED.match(k):
            continue
        yield k, vb


def main() -> None:
    src = sys.argv[1]
    out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else HERE / "dist")
    out_dir.mkdir(parents=True, exist_ok=True)

    # pass 1: metadata
    links: dict[str, str] = {}
    key_hws: dict[str, list[str]] = {}
    hw_fls: dict[str, set[str]] = {}
    infl: dict[str, set[str]] = {}
    cross: dict[str, list[str]] = {}
    run_ons: dict[str, set[str]] = {}  # defined run-on phrases ("beat around the bush") -> headword
    for k, vb in pages(MDX(src)):
        if vb.startswith(b"@@@LINK="):
            t = ws(vb[8:].decode("utf-8", "replace")).strip()
            if not PREFIXED.match(t):
                links.setdefault(k, t)
            continue
        blocks = SPLIT.findall(vb)
        hws = []
        if not blocks:  # "colour": "See: color"
            t = re.findall(rb'href="entry://(?:[a-z]+_)?([^"#]+)', vb)
            if t:
                cross[k] = [ws(x.decode("utf-8", "replace")).strip() for x in t[:3]]
            continue
        for b in blocks:
            hw, _, fls, ifs, cxl = block_meta(b)
            if not hw:
                continue
            hws.append(hw)
            hw_fls.setdefault(hw, set()).update(fls)
            for seg in re.findall(rb'<span[^>]*class="drp"[^>]*>(.*?)(?=<div|$)', b, re.S):
                seg = seg.decode("utf-8", "replace")
                names = [seg.split("<span", 1)[0]]
                names += re.findall(r'class="va">(.*?)</span>', seg)
                for name in names:
                    phrase = norm_hw(TAGRE.sub("", name)).strip(" ,;")
                    if " " in phrase:
                        run_ons.setdefault(phrase, set()).add(hw)
            if fls & {"verb", "transitive verb", "intransitive verb"}:
                infl.setdefault(hw, set()).update(ifs)
            if cxl and hw.lower() == k.lower():
                cross.setdefault(k, []).extend(c.strip() for c in cxl)
        key_hws[k] = list(dict.fromkeys(hws))
    verbs = {h for h, f in hw_fls.items() if f & {"verb", "transitive verb", "intransitive verb"}}
    canonical = {h: rules_for(h, f, verbs) for h, f in hw_fls.items()}
    print("pass 1:", len(key_hws), "pages,", len(canonical), "headwords,", len(links), "links", flush=True)

    # pass 2: blocks -> term banks, written as they fill
    out = out_dir / ZIP_NAME
    zf = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9)
    bank: list = []
    nbank = 0
    nrows = 0

    def flush(final=False):
        nonlocal bank, nbank
        while len(bank) >= BANK or (final and bank):
            nbank += 1
            zf.writestr(f"term_bank_{nbank}.json",
                        json.dumps(bank[:BANK], ensure_ascii=False, separators=(",", ":")))
            bank = bank[BANK:]

    conv = Converter()
    runon_done: set[str] = set()
    runon_rules: dict[str, str] = {}
    seen: set[bytes] = set()
    seq = 0
    for k, vb in pages(MDX(src)):
        if vb.startswith(b"@@@LINK="):
            continue
        for b in SPLIT.findall(vb):
            h = hashlib.md5(b).digest()
            if h in seen:
                continue
            seen.add(h)
            hw, hom, fls, _, _ = block_meta(b)
            if not hw:
                continue
            tree = lhtml.fromstring("<div>" + b.decode("utf-8", "replace") + "</div>")
            for dro in tree.xpath("//div[contains(concat(' ',@class,' '),' dro ')]"):
                for names, group in run_on_groups(dro):
                    body = []
                    for el in group:
                        n = conv.node(el)
                        if isinstance(n, list):
                            body += n
                        elif n is not None:
                            body.append(n)
                    if not body:
                        continue
                    back = {"tag": "div", "data": {"class": "mw-back"}, "content": [
                        "→ ", {"tag": "a", "href": "?query=" + hw + "&wildcards=off",
                               "content": [{"tag": "span", "data": {"class": "mw-mw_t_sx"}, "content": hw}]}]}
                    for name in names:
                        if name in canonical or name in runon_done:
                            continue
                        runon_done.add(name)
                        seq += 1
                        rules = "v_phr" if name.split()[0] in verbs else ("n" if "n" in canonical.get(hw, "") else "")
                        sc = {"type": "structured-content", "content": {"tag": "div", "data": {"class": "mw"},
                                                                        "content": [*body, back]}}
                        bank.append([name, "", "", rules, 0, [sc], seq, ""])
                        runon_rules[name] = rules
                        nrows += 1
                        flush()
            content = conv.children(tree)
            if not content:
                continue
            seq += 1
            sc = {"type": "structured-content", "content": {"tag": "div", "data": {"class": "mw"}, "content": content}}
            bank.append([hw, "", "", canonical.get(hw, ""), 0, [sc], seq, ""])
            nrows += 1
            flush()
    print("pass 2:", nrows, "blocks", flush=True)

    # aliases
    produced: set = set()
    n_alias = 0

    def alias(form: str, target: str, rules: str | None = None):
        nonlocal n_alias
        form = ws(form).strip()
        if not form or form == target or (form, target) in produced or target not in canonical:
            return
        produced.add((form, target))
        bank.append([form, "", "", canonical[target] if rules is None else rules, 0, [[target, []]], 0, ""])
        n_alias += 1
        flush()

    for k, hws in key_hws.items():
        if k in canonical:
            for c in cross.get(k, []):  # "gave" -> give
                alias(k, norm_hw(c))
            continue
        for hw in hws[:1]:
            alias(k, hw)
    for k, cs in cross.items():
        if k not in key_hws:
            for c in cs:
                alias(k, norm_hw(c))
    for k, t in links.items():
        if k in canonical:
            continue
        tgt = t if t in canonical else (key_hws.get(t) or [None])[0]
        if tgt:
            alias(k, tgt)
    n_runon = 0
    canonical.update(runon_rules)
    for phrase in run_ons:
        if phrase not in runon_rules:
            continue
        stripped = ws(re.sub(r"\b(one's|oneself|someone|something)\b", "", phrase)).strip()
        if stripped != phrase and " " in stripped and stripped not in canonical:
            alias(stripped, phrase)
            n_runon += 1
    print("run-on terms:", len(runon_rules), "variant aliases", n_runon, flush=True)
    # irregular past forms inside phrases
    irregular: dict[str, set[str]] = {}
    for v, forms in infl.items():
        if " " in v:
            continue
        for f in forms:
            f = f.strip(" ;,")
            if f.isalpha() and f != v and not f.endswith(("s", "ing")) and \
                    not re.fullmatch(re.escape(v.rstrip("e")) + r"\w?e?d", f):
                irregular.setdefault(v, set()).add(f)
    n_irr = 0
    for hw in sorted(canonical):
        if " " not in hw:
            continue
        first, rest = hw.split(" ", 1)
        for irr in sorted(irregular.get(first, ())):
            form = irr + " " + rest
            if form not in canonical:
                alias(form, hw, "v_phr")
                n_irr += 1
    flush(final=True)

    index = {
        "title": TITLE,
        "revision": REVISION,
        "format": 3,
        "author": "Merriam-Webster; MDX: MWU Online 2024.07; Yomitan conversion: W1ght",
        "description": "Merriam-Webster's Unabridged Dictionary (online edition, crawled 2024.07). "
                       "One entry per homograph with senses, verbal illustrations and quotations; "
                       "origin and related words fold into collapsible sections.",
        "attribution": "Merriam-Webster's Unabridged Dictionary (Merriam-Webster, Inc.); "
                       "MDX source: MWU Online 2024.07 (huggingface.co/buckets/Birudo/yomitan-dict-source-data).",
        "url": f"https://github.com/{REPO}",
        "sequenced": False,
        "isUpdatable": True,
        "indexUrl": f"https://raw.githubusercontent.com/{REPO}/main/index.json",
        "downloadUrl": f"https://github.com/{REPO}/releases/latest/download/{ZIP_NAME}",
        "sourceLanguage": "en",
        "targetLanguage": "en",
    }
    zf.writestr("index.json", json.dumps(index, ensure_ascii=False, indent=2))
    zf.write(HERE / "styles.css", "styles.css")
    zf.close()
    (HERE / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"blocks": nrows, "aliases": n_alias, "irregular": n_irr, "banks": nbank}),
          "->", out, out.stat().st_size)


if __name__ == "__main__":
    main()
