"""One isolated generation followed by atomic line edits on a copy."""

from pathlib import Path

from ..environment.source import copy_work, diff
from ..io import digest
from .evidence import SYSTEM
from .lines import LINE_EDIT_REMINDER, LINE_EDIT_RULES, apply_line_edits

BASE = "Use only the displayed public evidence. Preserve working functionality and already valid edits. If the issue is already resolved return empty edits. Never change tests, hard-code examples or emit explanations."


def initial(r):
    return dict(
        id=r["instance_id"],
        key="root",
        parent=None,
        action="ROOT",
        work=r["source_path"],
        sha=r["source_sha256"],
        changed=[],
        patch="",
        error="",
        evidence=[],
        test=None,
        tokens=0,
        cny=0.0,
        seconds=0.0,
        calls=[],
        tests=[],
        ops=[],
        depth=0,
    )


def start(r, parent, tag, action, level=True):
    k = tag if parent["key"] == "root" else parent["key"] + "." + tag
    return dict(
        parent,
        key=k,
        parent=parent["key"],
        action=action,
        depth=parent["depth"] + int(level),
        ops=parent["ops"] + [action],
        note="",
        error=parent["error"],
    )


def prompt(c, r, s, role, instruction, view):
    txt = instruction
    feedback = ""
    if s["test"]:
        f = s["test"]
        feedback = (
            f"Current public {f['kind']} exit {f['exit']}, failed {len(f['fails'])}\n"
            + "\n".join(f["fails"][:5])[:420]
            + "\n"
            + f["excerpt"][:660]
        )
    if s["error"]:
        feedback += "\nRejected edit, source unchanged: " + s["error"][:190]
    if s.get("restart_from"):
        feedback += "\nPrevious attempt before reset:\n" + s["restart_from"][:780]
    for size in [11500, 9000, 6600, 4300, 2700] if s["evidence"] else [8300, 6600, 4500, 2800]:
        src, ranges, docs = view(r, s, size)
        issue = r["problem_statement"][:2500]
        doc = "\nREAD-ONLY PUBLIC TEST EXCERPTS\n" + docs[:1850] if docs else ""
        patch = (
            "\nEdits already applied (current source below is authoritative)\n" + s["patch"][:850]
            if s["patch"]
            else ""
        )
        evidence = "\nISSUE\n" + issue + "\n" + feedback + patch + doc + "\nCURRENT SOURCE\n" + src
        msg = BASE + "\n" + LINE_EDIT_RULES + "\n" + txt + evidence + LINE_EDIT_REMINDER
        if max(c.count(m, SYSTEM, msg) for m in ["qwen", "v32"]) <= 5450:
            return dict(message=msg, shown=ranges, evidence_hash=digest(evidence), role=role)
    raise ValueError("unpackable evidence")


def apply(work, source, r, role, api, req):
    copy_work(source["work"], work)
    patch = apply_line_edits(
        work, api["response"], list(req["shown"]), req["shown"], api["truncated"]
    )
    if patch["ok"]:
        try:
            if not patch["changed_paths"]:
                raise ValueError("no_change")
            if len(patch["changed_paths"]) > 3:
                raise ValueError("file_limit")
            if role == "SMALL":
                if patch["edits"] != 1:
                    raise ValueError("small_multiple_edits")
                delta = diff(Path(source["work"]), work, r["repository_short"]).splitlines()
                if (
                    max(
                        sum(z.startswith(sign) and not z.startswith(sign * 3) for z in delta)
                        for sign in "+-"
                    )
                    > 12
                ):
                    raise ValueError("small_size_limit")
            for path in patch["changed_paths"]:
                compile((work / path).read_bytes(), path, "exec")
        except (ValueError, SyntaxError) as e:
            patch.update(ok=False, error=str(e)[:160])

    return patch
