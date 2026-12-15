"""Reconstruct every prompt and edit, reusing recorded API responses and verbatim public feedback."""

from pathlib import Path
from tempfile import TemporaryDirectory

from ..actions.executor import Executor
from ..io import below, check, load, rows
from ..models.recorded import Recorded
from ..search.engine import search
from .trace import Trace


def variants(project, backend, task):
    t = task["instance_id"]
    v2 = load(project / "prompts/v2/repair.json")
    first = backend.nodes[t, "root"]
    inspect = backend.nodes[t, "INSPECT"]
    for v in ("R", "P", "E"):
        instructions = {} if v == "R" else v2
        if v != "E":
            for a in ["SMALL", "STANDARD"]:
                z = backend.edit(task, first, a, tag=v + "_" + a, instruction=instructions.get(a))
                if not z["error"]:
                    backend.test(task, z, "BROAD", level=False)
        z = backend.edit(
            task,
            inspect,
            "STANDARD",
            tag=v + "_STANDARD",
            instruction=instructions.get("STANDARD"),
            focused=v == "E",
        )
        if not z["error"]:
            backend.test(task, z, "BROAD", level=False)
        backend.multi(task, inspect, v + "_MULTI", instructions, v == "E")
    original = backend.nodes[t, "INSPECT.STANDARD"]
    if not original["error"]:
        backend.test(task, original, "BROAD", level=False)
    late = load(project / "prompts/v2/failure.json")
    focus = load(project / "prompts/v2/focus.json")["FOCUS"]
    for d in load(backend.trace.folder / "late_decisions.json"):
        if d["id"] != t:
            continue
        a = d["arm"]
        v = d["v"]
        backend.finish(
            task, backend.nodes[t, d["parent"]], a, "F" + v + "_" + a, None if v == "R" else late[a]
        )
    for d in load(backend.trace.folder / "extra_decisions.json"):
        if d["id"] != t:
            continue
        a = "STANDARD" if d["model"] == "qwen" else "ESCALATE"
        tag = f"EX_{d['model']}_{d['version']}_{d['repeat']}"
        backend.finish(
            task, backend.nodes[t, d["parent"]], a, tag, focus if d["version"] == "F" else None
        )


def regenerate(project, public, tokenizers, site):
    trace = Trace(project / "datasets/rollouts/beam5")
    config = load(project / "configs/beam_v1.json")
    client = Recorded(trace, load(project / "configs/models.json"), tokenizers)
    tasks = [dict(r, source_path=str(below(public, t))) for t, r in trace.tasks.items()]
    with TemporaryDirectory(prefix="beam5701-regenerate-") as tmp:
        backend = Executor(project, Path(tmp), client, site, config, trace)
        selected = search(tasks, backend, config)
        check(
            selected == load(project / "experiments/001_beam5/beam.json"),
            "Recomputed selection differs",
        )
        check(
            {b["task"]: b["status"] for b in backend.blind}
            == {b["task"]: b["status"] for b in rows(trace.folder / "blind.jsonl")},
            "Generated probe admission changed",
        )
        for task in tasks:
            variants(project, backend, task)
        check(client.seen == set(trace.calls), "Incomplete model replay")
        check(set(backend.nodes) == set(trace.nodes), "Incomplete state replay")
        return dict(
            nodes=len(backend.nodes),
            matched_prompts=len(client.seen),
            public_feedback=len(backend.public),
            blind_checks=len(backend.blind),
        )
