"""Offline regression test on the complete first release."""

from ..io import check, load, rows, save, unique, write_rows
from ..rollout.trace import Trace
from ..search.engine import search
from .labels import build, descriptor, outcomes, stage_stats


def audit_variants(root, trace, grades):
    folder = root / "experiments/002_prompt_ablation"
    grid = load(trace.folder / "variants_decisions.json")

    def compare(t, row):
        s = trace.nodes[t, row["node"]]
        expected = dict(
            **descriptor(trace.tasks[t], s),
            **outcomes(trace.tasks[t], s, grades),
            ast=trace.patches[t, s["sha"]]["ast"],
            cny=round(s["cny"], 9),
            tokens=s["tokens"],
        )
        check(all(row[k] == v for k, v in expected.items()), "Replay mismatch " + row["node"])

    variants = rows(folder / "variants.jsonl")
    table = unique(variants, lambda x: (x["id"], x["version"], x["arm"]))
    for (t, v, a), record in table.items():
        k = grid[t][v][a]
        check(
            record["chosen"]["node"] == k
            and record["selected"] == trace.nodes[t, k].get("selected"),
            "Wrong alternative",
        )
        check(
            [x["node"] for x in record["candidates"]] == trace.nodes[t, k].get("candidates", []),
            "Wrong candidates",
        )
        for item in [record["chosen"], *record["candidates"]]:
            compare(t, item)
    pairs = rows(folder / "paired.jsonl")
    for p in pairs:
        idx = p["id"], p["v"]
        one = table[idx + ("INSPECT.STANDARD",)]
        multi = table[idx + ("INSPECT.MULTI",)]
        check(
            (p["single"], p["multi"], p["any_three"])
            == (
                one["chosen"]["correct"],
                multi["chosen"]["correct"],
                any(z["correct"] for z in multi["candidates"]),
            ),
            "Pair mismatch",
        )
    late = rows(folder / "failure_replay.jsonl")
    focus = rows(root / "experiments/003_failure_focus/focus.jsonl")
    for row in late + focus:
        compare(row["id"], row)
        p = trace.nodes[row["id"], row["parent"]]
        check(
            row["incremental_cny"]
            == round(trace.nodes[row["id"], row["node"]]["cny"] - p["cny"], 9),
            "Bad incremental cost",
        )
        success = row["n_fail"] is not None and row["n_fail"] < len(p["test"]["fails"])
        check(row.get("improves", row.get("improved")) == success, "Failure comparison mismatch")
    check(
        [len(x) for x in [variants, pairs, late, focus]] == [70, 20, 18, 24],
        "Incomplete ablation grid",
    )
    return dict(
        variant_rows=len(variants), pairs=len(pairs), failure_rows=len(late), focus_rows=len(focus)
    )


def replay(project, output=None):
    trace = Trace(project / "datasets/rollouts/beam5")
    cfg = load(project / "configs/beam_v1.json")
    budget = load(project / "configs/budget.json")
    base = project / "experiments/001_beam5"
    chosen = search(trace.tasks.values(), trace, cfg)
    check(chosen == load(base / "beam.json"), "Public beam or selection changed")
    groups = build(trace, chosen, cfg, budget)
    xs = [x for x, ys in groups]
    ys = [row for x, values in groups for row in values]
    check(xs == rows(base / "states.jsonl"), "Features changed")
    check(ys == rows(base / "returns.jsonl"), "Labels changed")
    report = load(base / "checks.json")
    check(stage_stats(groups) == report["stages"], "Stage totals differ")
    grades = unique(rows(trace.folder / "grades.jsonl"), lambda r: (r["task"], r["sha"]))
    wins = wrong = 0
    for t, d in chosen["choices"].items():
        if d["submit"]:
            y = outcomes(trace.tasks[t], trace.nodes[t, d["chosen"]], grades)
            wins += y["correct"]
            wrong += y["wrong"]
    extra = audit_variants(project, trace, grades)
    bill = report["billing"]
    charge = round(sum(c["cost_cny"] for c in trace.calls.values()), 9)
    total = round(charge + trace.manifest["unknown_cny"] + bill["prior"], 9)
    check(
        charge == bill["charges"]
        and total == bill["total"]
        and len(trace.calls) == bill["n_calls"],
        "Usage total mismatch",
    )
    check(total <= budget["campaign_limit"], "Over budget")
    result = dict(
        tasks=len(trace.tasks),
        states=len(xs),
        actions=len(ys),
        correct=wins,
        wrong=wrong,
        mixed=sum(s["mixed"] for s in report["stages"]),
        nodes=len(trace.nodes),
        unique_versions=len(trace.patches),
        calls=len(trace.calls),
        historical_cny=total,
        new_cny=0,
        **extra,
    )
    if output:
        output.mkdir(parents=True, exist_ok=False)
        save(output / "beam.json", chosen)
        write_rows(output / "states.jsonl", xs)
        write_rows(output / "returns.jsonl", ys)
        save(output / "summary.json", result)
    return result
