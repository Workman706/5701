"""Alternative public INSPECT view. Rank code identifiers, then follow one call in either direction."""

import re
from collections import Counter
from math import log
from pathlib import Path

from .evidence import catalog, render

IGNORE = set(
    "the and not using for that def class self this from can method get set should could with without import throw fail when return code are default true false value test will t str int none have optionals".split()
)


def terms(txt):
    parts = re.findall("[a-zA-Z]{3,}", re.sub(r"([a-z])([A-Z])", r"\1 \2", txt).lower())
    return {x[:-1] if x.endswith("s") and len(x) > 4 else x for x in parts if x not in IGNORE}


def rank(r, s):
    work = Path(s["work"])
    entries = catalog(work, r["repository_short"])
    files = {x["path"]: (work / x["path"]).read_text().splitlines(True) for x in entries}
    issue = r["problem_statement"]
    examples = "\n".join(v for e in s["evidence"] for v in e["tests"].values())
    title = terms(issue.splitlines()[0])
    tokens = terms(issue)
    quoted = set(re.findall(r"`([a-zA-Z_]\w*)`", issue))
    identifiers = set(re.findall(r"\b[a-zA-Z_]\w{2,}\b", issue))
    anchors = {x for x in identifiers if "_" in x or re.search("[a-z][A-Z]", x)} | quoted
    calls = set(re.findall(r"\b([a-zA-Z_]\w*)\s*\(", issue))
    docs = terms(examples)
    index = []
    for item in entries:
        path, name, a, b = (item[k] for k in ("path", "symbol", "start", "end"))
        text = "".join(files[path][a:b])
        if item["is_class"] and len(text) > 1800:
            continue
        ids = set(re.findall(r"\b[a-zA-Z_]\w{2,}\b", text))
        refs = set(re.findall(r"\b([a-zA-Z_]\w*)\s*\(", text))
        index.append((path, name, a, b, ids, refs, terms(text)))
    df = Counter(z for row in index for z in row[-1])

    def weight(xs):
        return sum(log((len(index) + 1) / (df[w] + 1)) for w in sorted(xs))

    ranking = []
    for path, name, a, b, ids, refs, body in index:
        sym = name.split(".")[-1]
        symterms = terms(sym)
        filename = Path(path).stem
        score = 70 * (sym in anchors) + 35 * (sym in quoted) + 12 * (sym in calls)
        score += 22 * any(x in anchors for x in name.split(".")[:-1]) + 14 * (filename in anchors)
        score += min(52, 17 * len(anchors & ids)) + min(28, weight(terms(filename) & title) * 3)
        score += weight(symterms & title) * 5 + weight(symterms & tokens) * 2
        score += (
            min(38, 1.7 * weight(title & body))
            + min(14, 0.36 * weight(body & tokens))
            + 0.35 * weight(symterms & docs)
        )
        score -= min(14, (b - a) * 0.18)
        ranking.append((score, path, name, a, b, refs))
    top = sorted(ranking, reverse=True)[:6]
    names = {z[2].split(".")[-1] for z in top}
    related = {w for z in top for w in z[-1] if len(w) >= 5}
    scored = []
    for score, path, name, a, b, refs in ranking:
        sym = name.split(".")[-1]
        score += (
            26 * bool((refs - {sym}) & names)
            + 39 * bool(sym in related - names)
            + 68
            * any(
                path == z[1]
                and sym in z[-1]
                and sym.startswith("_")
                and not sym.startswith("__")
                and z[2].split(".")[-1] != sym
                for z in top
            )
        )
        if b - a > 74:
            pos = max(
                range(a, b),
                key=lambda i: (
                    len(anchors & set(re.findall(r"\w+", files[path][i]))),
                    weight(title & terms(files[path][i])),
                ),
            )
            a = max(a, min(pos - 21, b - 53))
            b = min(b, a + 53)
        scored.append((-score, path, a, b, name))
    ordered = [z[1:] for z in sorted(scored)]
    # Reserve two slots for private helpers invoked by the most relevant public entry points.
    seeds = {(x[0], x[3]) for x in ordered[:7]}
    calls = {
        (file, name)
        for _, file, func, _, _, refs in ranking
        if (file, func) in seeds
        for name in refs
        if name.startswith("_") and not name.startswith("__") and name != func.split(".")[-1]
    }
    helpers = [z for z in ordered[3:] if (z[0], z[3].split(".")[-1]) in calls]
    return files, list(dict.fromkeys(ordered[:3] + helpers[:2] + ordered[:26])), examples


def focused(r, s, allowance):
    assert s["key"] == "INSPECT"
    files, order, docs = rank(r, s)
    source, ranges = render(files, order, allowance)
    assert ranges
    return source, ranges, docs
