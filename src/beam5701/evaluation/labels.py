"""Reveal grades only after decisions are fixed. Compare actions under one common closing rule."""

from collections import Counter

from ..controller.features import observation
from ..io import check, rows, unique
from ..search.policy import accepted, changed, menu, size


def outcomes(r, z, labels):
    g = labels[z["id"], z["sha"]]
    passed = accepted(r, z)
    ok = g["resolved"] and not (g["abnormal"] or g["unstable"] or g["regression"])
    check(not ok or changed(r, z), "Unchanged source passed")
    return dict(
        submit=passed,
        correct=passed and ok,
        wrong=passed and not ok,
        resolved=ok,
        regression=g["regression"],
        uncertain=g["unstable"] or g["abnormal"],
        probe=g["probe"],
    )


def cost(z, p=None):
    return round(z["cny"] - (p or {}).get("cny", 0.0), 9)


def descriptor(r, z):
    current = z["test"]
    if current:
        status = "green" if current["passed"] else "red" if current["valid"] else "invalid"
    else:
        status = (
            "patch" if changed(r, z) else "read" if z["evidence"] and not z["error"] else "empty"
        )
    if z["action"].startswith("INSPECT") and not current:
        status = "read"
    return dict(
        node=z["key"],
        source=z["sha"],
        status=status,
        error=z["error"],
        n_files=len(z["changed"]),
        lines=size(z),
        test=current["kind"] if current else None,
        n_fail=len(current["fails"]) if current else None,
    )


def stage_stats(groups):
    stages = []
    for rnd in [1, 2, 3]:
        gs = [(x, ys) for x, ys in groups if x["x"]["round"] == rnd]

        def stats(x, ys):
            valid = [z for z in ys if not z["y"]["uncertain"]]
            winners = [z for z in valid if z["y"]["correct"]]
            steps = len({(z["after"]["source"], z["after"]["status"]) for z in ys})
            return dict(
                n=len(ys),
                separate=int(steps > 1),
                none=int(not winners),
                all=int(len(winners) == len(ys)),
                unique=int(len(winners) == 1),
                mixed=int(bool(winners) and len(winners) < len(valid)),
                mutations=int(len({z["after"]["source"] for z in ys}) > 1),
                fees=int(len({z["total_cny"] for z in winners}) > 1),
            )

        out = Counter()
        for x, ys in gs:
            out.update(stats(x, ys))
        stages.append(dict(rnd=rnd, states=len(gs), **dict(out)))
    return stages


def build(trace, selected, config, budget):
    labels = unique(rows(trace.folder / "grades.jsonl"), lambda g: (g["task"], g["sha"]))
    groups = []
    for task in trace.tasks.values():
        t = task["instance_id"]
        steps = selected["plan"][t]["steps"]
        menus = [("root", config["first"])]
        menus.extend((a, config[menu(task, trace.nodes[t, a])]) for a in config["first"])
        menus.extend((k, d["actions"]) for k, d in steps.items() if d["active"])
        for k, actions in menus:
            p = trace.nodes[t, k]
            x = observation(trace, task, k, actions, budget)
            ys = []
            for a in actions:
                via = []
                if p["depth"] == 2:
                    z = final = trace.finish(task, p, a)
                else:
                    z = after = trace.step(task, p, a)
                    if k == "root":
                        second = config["fixed_second"][menu(task, z)]
                        after = trace.step(task, z, second)
                        via.append(second)
                    close = steps[after["key"]]["fixed"]
                    final = trace.finish(task, after, close)
                    via.append(close)
                now = outcomes(task, z, labels)
                ys.append(
                    dict(
                        state_id=x["state_id"],
                        action=a,
                        after=descriptor(task, z),
                        source_changed=p["sha"] != z["sha"],
                        ast_changed=trace.patches[t, z["sha"]]["ast"]
                        != trace.patches[t, p["sha"]]["ast"],
                        after_resolved=now["resolved"],
                        after_uncertain=now["uncertain"],
                        immediate_cny=cost(z, p),
                        immediate_tokens=z["tokens"] - p["tokens"],
                        immediate_tests=len(z["tests"]) - len(p["tests"]),
                        continuation=via,
                        terminal=final["key"],
                        y=outcomes(task, final, labels),
                        total_cny=cost(final, p),
                        total_tokens=final["tokens"] - p["tokens"],
                        total_tests=len(final["tests"]) - len(p["tests"]),
                    )
                )
            groups.append((x, ys))
    return groups
