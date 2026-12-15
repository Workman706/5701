"""Optional paid path for new public snapshots. Never invoked by the default CLI."""

import fcntl
import math
import re
import shutil
from pathlib import Path

from ..actions.executor import Executor
from ..environment.source import source_digest
from ..io import below, check, load, rows, save, sha, unique, write_rows
from ..search.engine import search


def public_tasks(manifest, public):
    items = rows(manifest)
    check(items, "Empty task set")
    allowed = {
        "instance_id",
        "source_sha256",
        "repository_short",
        "visible",
        "problem_statement",
        "repo",
        "group_id",
        "split",
    }
    result = []
    for r in unique(items, lambda r: r["instance_id"]).values():
        check(
            set(r) == allowed and r["split"] == "train", "Expected training-only public task schema"
        )
        check(
            re.fullmatch(r"[\w.-]+", r["instance_id"])
            and re.fullmatch(r"\w+", r["repository_short"]),
            "Invalid task path",
        )
        work = below(public, r["instance_id"])
        check(
            work.is_dir() and not any(p.is_symlink() for p in work.rglob("*")),
            "Invalid source snapshot",
        )
        check(
            source_digest(work, r["repository_short"]) == r["source_sha256"],
            "Snapshot hash mismatch",
        )
        check(
            r["visible"]
            and all(
                below(work / "tests", Path(n).relative_to("tests")).is_file() for n in r["visible"]
            ),
            "Missing public file",
        )
        exact = {p.relative_to(work).as_posix() for p in (work / "tests").rglob("test*.py")}
        check(exact <= set(r["visible"]), "Remove non-public tests before collection")
        result.append(dict(r, source_path=str(work)))
    return result


def remaining(root, budget):
    previous = budget["previous_cny"]
    for p in root.glob("*/tasks/**/api_call.json"):
        r = load(p)
        previous += r.get(
            "cost_cny",
            r.get(
                "unknown_usage_reserved_cny", r.get("reserved_cny", 0) if r.get("submitted") else 0
            ),
        )
    return budget["campaign_limit"] - previous


def collect(project, name, manifest, public, tokenizers, site, max_cny, allow_paid):
    check(
        allow_paid and math.isfinite(max_cny) and max_cny > 0,
        "Paid collection requires explicit opt-in and a positive cap",
    )
    check(re.fullmatch("[A-Za-z0-9_-]+", name), "Invalid experiment name")
    tasks = public_tasks(manifest, public)
    check(shutil.which("bwrap") and (site / "pytest").is_dir(), "Sandbox prerequisites missing")
    root = project / "local/raw_runs"
    root.mkdir(exist_ok=True, parents=True)
    config = load(project / "configs/beam_v1.json")
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cap = remaining(root, load(project / "configs/budget.json"))
        check(max_cny <= cap, "Requested amount exceeds the remaining local budget")
        from ..models.siliconflow import Client

        dest = root / name
        dest.mkdir(exist_ok=False)
        client = Client(dest, max_cny, load(project / "configs/models.json"), tokenizers)
        ops = Executor(project, dest, client, site, config)
        save(dest / "config.json", dict(search=config, cap=max_cny, manifest=sha(manifest)))
        chosen = search(tasks, ops, config)
        save(dest / "beam.json", chosen)
        write_rows(dest / "nodes.jsonl", ops.nodes.values())
        write_rows(dest / "public_tests.jsonl", ops.public.values())
        write_rows(dest / "endpoints.jsonl", ops.ends)
        write_rows(dest / "blind.jsonl", ops.blind)
        save(dest / "sealed.json", {p.name: sha(p) for p in dest.iterdir() if p.is_file()})
        return dict(run=name, tasks=len(tasks), cost_cny=client.meter.committed)
