"""Identical decision schedule for recorded actions and freshly collected actions."""

from ..io import check
from .policy import menu, plan, select


def run_task(task, backend, config):
    first = config["first"]
    check(len(first) == len(set(first)) == 3, "Expected three root actions")
    second = []
    root = backend.initial(task)
    initial = [backend.step(task, root, a) for a in first]
    candidates = []
    for s in initial:
        kind = menu(task, s)
        actions = config[kind]
        check(len(actions) == len(set(actions)) == 5, "Expected five second actions")
        second.append(
            dict(
                id=task["instance_id"],
                key=s["key"],
                menu=kind,
                actions=actions,
                sha=s["sha"],
                tokens=s["tokens"],
            )
        )
        candidates.extend(backend.step(task, s, a) for a in actions)
    schedule = plan(task, candidates, config["width"])
    finals = {}
    for s in candidates:
        key = s["key"]
        for a in schedule["steps"][key]["actions"]:
            finals[key, a] = backend.finish(task, s, a)
    result = select(task, schedule, lambda r, key, a: finals[key, a])
    return second, schedule, result


def search(tasks, backend, config):
    out = dict(second=[], plan={}, choices={})
    for task in tasks:
        t = task["instance_id"]
        second, plan, choice = run_task(task, backend, config)
        out["second"].extend(second)
        out["plan"][t] = plan
        out["choices"][t] = choice
    return out
