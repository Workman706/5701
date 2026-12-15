"""One-way importer for a sealed 5701 Beam experiment. Never copy worktrees or trusted tests."""

import ast
import difflib
from pathlib import Path

from ..io import below, check, digest, load, save, sha, write_rows


def apply_diff(work, base, changes):
    # The legacy string join loses line boundaries when the source has no final newline.
    hunks = []
    for name in sorted(changes):
        before = below(base, name).read_text().splitlines(True)
        after = below(work, name).read_text().splitlines(True)
        for line in difflib.unified_diff(before, after, fromfile="a/" + name, tofile="b/" + name):
            hunks.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(hunks)


def syntax_version(work, base, changes):
    diff = {}
    for name in changes:

        def tree(root):
            return ast.dump(ast.parse(below(root, name).read_bytes()), include_attributes=False)

        new = tree(work)
        if new != tree(base):
            diff[name] = new
    return digest(diff) if diff else None


def convert(raw, dest):
    raw = Path(raw).resolve()
    dest = Path(dest)
    check(not dest.exists() or not any(dest.iterdir()), "Choose a new empty destination")
    seals = [
        "sealed",
        "round3_seal",
        "variants_bundle",
        "variants_seal",
        "extra_bundle",
        "extra_seal",
        "extra_grade",
    ]
    for seal in seals:
        for name, expected in load(raw / (seal + ".json")).items():
            check(sha(below(raw, name)) == expected, "Seal mismatch " + name)
    public = load(raw / "public_tasks.json")
    check(sha(raw / "public_tasks.json") == load(raw / "ready.json")["public"], "Bad task manifest")
    tasks = {r["instance_id"]: r for r in public}
    nodes = []
    patches = {}
    tests = {}
    calls = []
    requests = {}
    ends = []
    labels = []
    blind = []
    files = load(raw / "extra_seal.json")
    for key in sorted(files):
        if not key.endswith("/node.json"):
            continue
        node = load(below(raw, key))
        t = node["id"]
        row = tasks[t]
        path = Path(node.pop("work")).resolve()
        check(
            path.is_relative_to(raw / "tasks") or path.is_relative_to(raw / "public"),
            "Unexpected worktree",
        )
        patch = node.pop("patch")
        k = (t, node["sha"])
        if k not in patches:
            from ..environment.source import source_digest

            check(
                source_digest(path, row["repository_short"]) == node["sha"],
                "Changed product source",
            )
            patches[k] = dict(
                task=t,
                sha=node["sha"],
                diff=patch,
                ast=syntax_version(path, row["source_path"], node["changed"]),
            )
            normalized = apply_diff(path, row["source_path"], node["changed"])
            if normalized != patch:
                patches[k]["apply_diff"] = normalized
        check(patches[k]["diff"] == patch, "Patch mismatch")
        v = node.pop("test")
        if v:
            check(v["sha"] == node["sha"], "Stale public result")
            tests[v["ref"]] = v
            node["test_ref"] = v["ref"]
        nodes.append(node)
    for t in tasks:
        task = below(raw, "tasks/" + t)
        verify = load(task / "blind/frozen.json")
        check(
            sha(task / "blind/frozen.json") == load(raw / "blind_seal.json")[t],
            "Blind test seal mismatch",
        )
        check(sha(task / "blind/api_call.json") == verify["api_sha"], "Blind call mismatch")
        blind.append(dict(task=t, status=verify["status"]))
        for fp in sorted((task / "results").glob("*/*.json")):
            ends.append(dict(task=t, parent=fp.parent.name, action=fp.stem, **load(fp)))
        for fp in [
            task / "blind/api_call.json",
            *sorted((task / "tree").glob("*/call/api_call.json")),
        ]:
            ref = fp.relative_to(raw).as_posix()
            check(ref in files or fp.parent.name == "blind", "Unsealed request")
            data = load(fp)
            check(data["status"] == "completed", "Incomplete record")
            req = data["request"]
            rid = digest(req)
            check(
                set(req)
                <= set(
                    "messages model temperature max_tokens stream top_k top_p enable_thinking".split()
                ),
                "Unrecognized request fields",
            )
            shown = (
                {} if fp.parent.name == "blind" else load(fp.parents[1] / "prompt.json")["shown"]
            )
            requests[rid] = dict(key=rid, request=req, shown=shown)
            calls.append(
                dict(
                    ref=ref,
                    request_id=rid,
                    **{
                        key: data[key]
                        for key in (
                            "stage",
                            "model",
                            "input_tokens",
                            "output_tokens",
                            "total_tokens",
                            "cost_cny",
                            "response",
                            "truncated",
                            "finish_reason",
                        )
                    },
                )
            )
    for t, h in sorted(patches):
        label = raw / "grades" / t / (h + ".label.json")
        check(
            label.relative_to(raw).as_posix() in load(raw / "extra_grade.json"),
            "Undocumented label",
        )
        labels.append(dict(task=t, sha=h, **load(label)))
    meter = load(raw / "meter.json")
    check(abs(meter["inflight_reservations_cny"]) < 1e-7, "Collection in progress")
    reserved = sum(
        load(p).get("unknown_usage_reserved_cny", 0.0)
        for p in raw.glob("interrupted/**/api_call.json")
    )
    check(
        abs(sum(c["cost_cny"] for c in calls) + reserved - meter["charged_or_reserved_unknown_cny"])
        < 1e-7,
        "Meter mismatch",
    )
    order = list(dict.fromkeys(s["id"] for s in load(raw / "second_plan.json")))
    check(set(order) == set(tasks), "Task coverage mismatch")
    public = [tasks[t] for t in order]
    for row in public:
        row.pop("source_path")
    counts = {}
    for name, data in [
        ("tasks", public),
        ("trajectories", nodes),
        ("patches", patches.values()),
        ("public_tests", tests.values()),
        ("model_calls", calls),
        ("requests", requests.values()),
        ("endpoints", ends),
        ("grades", labels),
        ("blind", blind),
    ]:
        write_rows(dest / (name + ".jsonl"), data)
        counts[name] = len(data)
    for name in ["late_decisions", "variants_decisions", "extra_decisions"]:
        save(dest / (name + ".json"), load(raw / (name + ".json")))
    save(
        dest / "manifest.json",
        dict(
            format=1,
            counts=counts,
            unknown_cny=reserved,
            original_seals={s: sha(raw / (s + ".json")) for s in seals},
            hashes={f.name: sha(f) for f in sorted(dest.iterdir()) if f.is_file()},
        ),
    )
    return counts
