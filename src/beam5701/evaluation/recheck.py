"""Rehydrate a hash-verified version from a trusted local snapshot, then execute tests in isolation."""

import json
import os
import subprocess
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from ..environment.sandbox import run_pytest
from ..environment.source import copy_work, source_digest, source_files, visible_success
from ..io import below, check, load, rows, save, unique

_click = threading.Lock()


def isolated(work, targets, site):
    if not (work / "src/click").is_dir():
        return run_pytest(work, targets, template_path=site)
    with _click:
        affinity = os.sched_getaffinity(0)
        try:
            os.sched_setaffinity(0, {min(affinity)})
            return run_pytest(work, targets, template_path=site)
        finally:
            os.sched_setaffinity(0, affinity)


def rebuild(base, dest, task, patch):
    repo = task["repository_short"]
    check(source_digest(base, repo) == task["source_sha256"], "Baseline hash mismatch")
    check(not any(p.is_symlink() for p in base.rglob("*")), "Snapshot includes symlinks")
    copy_work(base, dest)
    delta = patch.get("apply_diff", patch["diff"])
    if delta:
        paths = set(source_files(dest, repo))
        names = [s[6:] for s in delta.splitlines() if s.startswith(("--- a/", "+++ b/"))]
        check(names and set(names) <= paths, "Patch outside product files")
        subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            input=delta.encode(),
            cwd=dest,
            check=True,
            capture_output=True,
            timeout=15,
        )
    check(source_digest(dest, repo) == patch["sha"], "Restored hash mismatch " + patch["sha"])


def failures(result):
    return sorted(k for k, v in result["outcomes"].items() if v in ("failed", "error"))


def complete(result):
    return (
        result["exit_code"] in (0, 1) and not result["timed_out"] and not result["output_truncated"]
    )


def score(result, task, stable):
    required = []
    for key in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        group = task[key]
        required.extend(json.loads(group) if isinstance(group, str) else group)
    ok = (
        result["exit_code"] == 0
        and complete(result)
        and all(result["outcomes"].get(n) == "passed" for n in required)
    )
    return dict(
        ok=ok,
        abnormal=not complete(result),
        regression=any(result["outcomes"].get(n) != "passed" for n in stable),
    )


def recheck(bundle, snapshots, site, out, full=False):
    tasks = unique(rows(bundle / "tasks.jsonl"), lambda r: r["instance_id"])
    patches = rows(bundle / "patches.jsonl")
    public = defaultdict(list)
    for case in rows(bundle / "public_tests.jsonl"):
        public[(case["ref"].split("/")[1], case["sha"])].append(case)
    labels = unique(rows(bundle / "grades.jsonl"), lambda x: (x["task"], x["sha"]))
    if full:
        trusted = unique(load(snapshots / "private_tasks.json"), lambda r: r["instance_id"])
        stable = {}
        for t in tasks:
            v = load(below(snapshots / "validation", t + ".json"))
            check(v["admissible"], "Unvalidated baseline")
            stable[t] = {
                n
                for n, s in v["full"]["outcomes"].items()
                if s == "passed" and v["full_repeat"]["outcomes"].get(n) == "passed"
            }
            check(stable[t], "Empty baseline")

    def run(patch):
        t = patch["task"]
        h = patch["sha"]
        task = tasks[t]
        pub = []
        full_checks = []
        with TemporaryDirectory(prefix="beam5701-") as tmp:
            base = below(snapshots / "public", t)
            work = Path(tmp) / "product"
            rebuild(base, work, task, patch)
            for case in public[t, h]:
                check(set(case["targets"]) <= set(task["visible"]), "Unexpected test target")
                result = isolated(work, case["targets"], site)
                match = (
                    visible_success(result) == case["passed"]
                    and failures(result) == case["fails"]
                    and case["valid"] == complete(result)
                    and result["exit_code"] == case["exit"]
                )
                pub.append(dict(kind=case["kind"], match=match, failures=len(failures(result))))
            if full:
                clean = below(snapshots / "private", t)
                full_work = Path(tmp) / "trusted"
                check(
                    source_digest(clean, task["repository_short"]) == task["source_sha256"],
                    "Trusted snapshot mismatch",
                )
                copy_work(clean, full_work)
                for path in source_files(work, task["repository_short"]):
                    below(full_work, path).write_bytes(below(work, path).read_bytes())
                for _ in range(2):
                    full_checks.append(
                        score(isolated(full_work, ["tests"], site), trusted[t], stable[t])
                    )
        print(t[-8:], h[:8], len(pub), len(full_checks), flush=True)
        return dict(
            task=t,
            sha=h,
            public=pub,
            full=full_checks,
            full_match=full_checks == labels[t, h]["checks"] if full else None,
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        items = list(pool.map(run, patches))
    summary = dict(
        versions=len(items),
        public_tests=sum(len(i["public"]) for i in items),
        public_mismatches=sum(not c["match"] for i in items for c in i["public"]),
        full_runs=sum(len(i["full"]) for i in items),
        full_mismatched_versions=sum(i["full_match"] is False for i in items),
    )
    save(out, dict(summary=summary, items=items))
    check(
        not summary["public_mismatches"] and not summary["full_mismatched_versions"], str(summary)
    )
    return summary
