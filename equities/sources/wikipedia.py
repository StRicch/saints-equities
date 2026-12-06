"""Wikipedia (public API, CC BY-SA): index constituent lists, parsed from page wikitext."""
from __future__ import annotations

import re

from ..common import UA_BOT, Ctx, http_get

API = "https://en.wikipedia.org/w/api.php"
SOURCE = "Wikipedia"

# Templates whose first parameter is the ticker, e.g. {{NyseSymbol|MMM}}, {{SEHK|5}}, {{tyo2|7203}}.
SYMBOL_TEMPLATES = {
    "nysesymbol", "nasdaqsymbol", "nyse", "nasdaq", "nyse american", "cboe",
    "fwb link", "fwb", "sehk", "tyo", "tyo2", "lse", "asx", "euronext", "euronextparis",
    "euronextamsterdam", "euronextbrussels", "euronextlisbon", "euronextmilan",
    "bit", "bme", "omx", "xetra", "hkex",
}


def fetch_wikitext(ctx: Ctx, page: str) -> str:
    r = http_get(ctx, API, SOURCE, headers={"User-Agent": UA_BOT}, timeout=30, params={
        "action": "parse", "page": page, "prop": "wikitext", "format": "json",
        "formatversion": "2", "redirects": "1",
    })
    js = r.json()
    if "error" in js:
        raise ValueError(f"Wikipedia {page}: {js['error'].get('info')}")
    return wikitext_of(js)


def wikitext_of(js: dict) -> str:
    wt = js["parse"]["wikitext"]
    return wt["*"] if isinstance(wt, dict) else wt  # formatversion 1 vs 2


# --------------------------------------------------------------------------- cleaning

_REF_RE = re.compile(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>", re.S | re.I)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_TPL_RE = re.compile(r"\{\{([^{}]*)\}\}")
_LINK_RE = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]")
_EXTLINK_RE = re.compile(r"\[https?://\S+\s*([^\]]*)\]")
_TAG_RE = re.compile(r"<[^>]+>")


def strip_refs(text: str) -> str:
    return _COMMENT_RE.sub("", _REF_RE.sub("", text))


def _template(m: re.Match) -> str:
    parts = [p.strip() for p in m.group(1).split("|")]
    name = parts[0].lower()
    if name in SYMBOL_TEMPLATES and len(parts) > 1:
        pos = [p for p in parts[1:] if "=" not in p]
        return pos[0] if pos else ""
    return ""  # flags, citations, spacing templates: drop


def clean(text: str) -> str:
    t = strip_refs(text)
    for _ in range(5):  # innermost templates first
        t2 = _TPL_RE.sub(_template, t)
        if t2 == t:
            break
        t = t2
    t = re.sub(r"\[\[(?:File|Image):[^\]]*\]\]", "", t, flags=re.I)
    t = _LINK_RE.sub(r"\1", t)
    t = _EXTLINK_RE.sub(r"\1", t)
    t = _TAG_RE.sub("", t)
    t = t.replace("'''", "").replace("''", "").replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", t).strip()


# --------------------------------------------------------------------------- tables

def _split_top(line: str, sep: str) -> list[str]:
    """Split on sep outside [[...]] and {{...}}."""
    out, buf, depth, i = [], [], 0, 0
    while i < len(line):
        two = line[i : i + 2]
        if two in ("[[", "{{"):
            depth += 1
            buf.append(two)
            i += 2
            continue
        if two in ("]]", "}}"):
            depth = max(0, depth - 1)
            buf.append(two)
            i += 2
            continue
        if depth == 0 and line.startswith(sep, i):
            out.append("".join(buf))
            buf = []
            i += len(sep)
            continue
        buf.append(line[i])
        i += 1
    out.append("".join(buf))
    return out


def _cell_content(cell: str) -> str:
    """Drop a leading 'attributes |' part (style="..." | text)."""
    parts = _split_top(cell, "|")
    if len(parts) > 1:
        return "|".join(parts[1:])
    return cell


def find_table(wikitext: str, header_re: str, table_id: str | None = "constituents") -> str | None:
    """Return the body of the first wikitable with id=table_id, else the first table whose
    header matches header_re."""
    tables = []
    for m in re.finditer(r"^\{\|.*?^\|\}", wikitext, re.S | re.M):
        tables.append(m.group(0))
    if table_id:
        for t in tables:
            first = t.split("\n", 1)[0]
            if re.search(r'id\s*=\s*"?' + re.escape(table_id), first):
                return t
    for t in tables:
        head = "\n".join(l for l in t.split("\n")[:8] if l.startswith("!"))
        if re.search(header_re, strip_refs(head), re.I):
            return t
    return None


def parse_table(table: str) -> tuple[list[str], list[list[str]]]:
    """Wikitable -> (headers, rows of cleaned cells)."""
    table = strip_refs(table)
    headers: list[str] = []
    rows: list[list[str]] = []
    cur: list[str] | None = None
    for raw in table.split("\n")[1:]:
        line = raw.rstrip()
        if line.startswith("|}"):
            break
        if line.startswith("|-"):
            if cur:
                rows.append(cur)
            cur = []
            continue
        if line.startswith("|+"):
            continue
        if line.startswith("!"):
            for c in _split_top(line[1:], "!!"):
                for c2 in _split_top(c, "||"):
                    headers.append(clean(_cell_content(c2)))
            continue
        if line.startswith("|"):
            body = line[1:]
            if cur is None:
                cur = []
            for c in _split_top(body, "||"):
                cur.append(clean(_cell_content(c)))
            continue
        if cur:  # continuation of the previous cell
            cur[-1] = (cur[-1] + " " + clean(line)).strip()
    if cur:
        rows.append(cur)
    rows = [r for r in rows if any(r)]
    return headers, rows


def _col(headers: list[str], *patterns: str, avoid: str | None = None) -> int | None:
    for p in patterns:
        for i, h in enumerate(headers):
            if re.search(p, h, re.I) and not (avoid and re.search(avoid, h, re.I)):
                return i
    return None


def table_records(wikitext: str, header_re: str, sym_pats, name_pats, sector_pats,
                  table_id: str | None = "constituents", sector_avoid: str | None = r"sub") -> list[dict]:
    table = find_table(wikitext, header_re, table_id)
    if table is None:
        raise ValueError("constituents table not found")
    headers, rows = parse_table(table)
    si = _col(headers, *sym_pats)
    ni = _col(headers, *name_pats)
    ci = _col(headers, *sector_pats, avoid=sector_avoid) if sector_pats else None
    if si is None or ni is None:
        raise ValueError(f"columns not found in headers {headers}")
    out = []
    for r in rows:
        # Some rows start with an empty cell ("|| {{NyseSymbol|MMM}}"): drop it to realign.
        if len(r) == len(headers) + 1 and r[0] == "":
            r = r[1:]
        if len(r) <= max(si, ni):
            continue
        out.append({
            "raw_sym": r[si].strip(),
            "name": r[ni].strip(),
            "raw_sector": r[ci].strip() if ci is not None and ci < len(r) else "",
        })
    return out


# --------------------------------------------------------------------------- Nikkei (bullet lists)

def nikkei_records(wikitext: str) -> list[dict]:
    """The Nikkei 225 page lists components as bullets under '===Sector===' headings:
    *[[Toyota|Toyota Motor]] Corp. ({{tyo2|7203}})"""
    start = re.search(r"^==\s*Components\s*==", wikitext, re.M | re.I)
    if not start:
        raise ValueError("Nikkei components section not found")
    body = wikitext[start.end():]
    sector = ""
    out = []
    for line in body.split("\n"):
        h = re.match(r"^===\s*(.+?)\s*===\s*$", line)
        if h:
            sector = clean(h.group(1))
            continue
        if re.match(r"^==[^=]", line) and out:
            break
        m = re.search(r"\{\{\s*(?:tyo2|tyo)\s*\|\s*([0-9A-Z]{4})\s*\}\}", line, re.I)
        if m and line.startswith("*"):
            name = clean(re.sub(r"\(\s*\{\{.*$", "", line[1:]))
            out.append({"raw_sym": m.group(1), "name": name, "raw_sector": sector})
    return out
