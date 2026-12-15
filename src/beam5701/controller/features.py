"""Inputs of the future controller. An observation never includes a sibling or terminal grade."""

from ..actions.lines import LINE_EDIT_REMINDER


def observation(trace, task, key, actions, budget):
    t = task["instance_id"]
    s = trace.nodes[t, key]
    prefix = "" if key == "root" else key + "."
    ref = prefix + ("Z_STANDARD" if s["depth"] == 2 else "STANDARD")
    prompt = trace.request(t, ref)["messages"][1]["content"]
    source = prompt.rsplit("\nCURRENT SOURCE\n", 1)[1].removesuffix(LINE_EDIT_REMINDER)
    feedback = {k: v for k, v in (s["test"] or {}).items() if k not in ["ref", "sha", "elapsed"]}
    return dict(
        state_id=t + "/" + key,
        task=t,
        group=task["group_id"],
        split=task["split"],
        actions=actions,
        x=dict(
            round=s["depth"] + 1,
            issue=task["problem_statement"],
            history=s["ops"],
            current_source=source,
            diff=s["patch"],
            error=s["error"],
            read_evidence=s["evidence"],
            public_feedback=feedback,
            remaining_tokens=budget["max_tokens"] - s["tokens"],
            remaining_seconds=round(budget["max_seconds"] - s["seconds"], 3),
            spent_cny=round(s["cny"], 9),
        ),
    )
