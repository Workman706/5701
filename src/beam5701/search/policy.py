"""Pure public-state search policy. No access to grade files or score labels."""


def changed(r, s):
    return s["sha"] != r["source_sha256"]


def accepted(r, s):
    t = s["test"]
    return bool(
        changed(r, s) and t and t["kind"] == "BROAD" and t["sha"] == s["sha"] and t["passed"]
    )


def size(s):
    return sum(
        1
        for line in s["patch"].splitlines()
        if line.startswith(("+", "-")) and not line.startswith(("---", "+++"))
    )


def multi_pick(r, candidates):
    def score(z):
        i, x = z
        if x["error"]:
            return (3, 0, 0, i)
        if not x["test"]["valid"]:
            return (2, 0, 0, i)
        return (0 if accepted(r, x) else 1, len(x["test"]["fails"]), size(x), i)

    return min(enumerate(candidates), key=score)[0]


def menu(r, p):
    if p["action"] == "INSPECT":
        return "inspected"
    if changed(r, p) and not p["error"]:
        return "edited"
    return "rejected"


def kind(r, z):
    if accepted(r, z):
        return "accepted"
    if not changed(r, z):
        return "read" if z["action"].startswith("INSPECT") else "rejected"
    if z["test"] and z["test"]["valid"]:
        return "local_pass" if z["test"]["passed"] else "failed"
    if z["action"].startswith("INSPECT"):
        return "read_after_edit"
    return "untested"


def choose_two(r, states, width=2):
    pool = [z for z in states if not accepted(r, z)]
    seen = []

    def score(s):
        bucket = kind(r, s)
        tier1 = ["failed", "local_pass", "read_after_edit", "untested", "read", "rejected"]
        tier2 = ["read_after_edit", "untested", "read", "local_pass", "failed", "rejected"]
        order = tier2 if seen else tier1
        t = s["test"] or {}
        same_code = any(x["sha"] == s["sha"] for x in seen)
        duplicate = same_code and any(
            x["evidence"] == s["evidence"] and x["test"] == s["test"] for x in seen
        )
        repeated_parent = any(x["parent"] == s["parent"] for x in seen)
        return (
            int(duplicate),
            int(bucket == "rejected"),
            int(repeated_parent),
            int(same_code),
            order.index(bucket),
            -int(t.get("kind") == "BROAD"),
            len(t.get("fails", [])),
            -len(s["evidence"]),
            int(bool(s["error"])),
            s["tokens"],
            s["key"],
        )

    for _ in range(width):
        if not pool:
            break
        sel = min(pool, key=score)
        seen.append(sel)
        pool.remove(sel)
    return [s["key"] for s in seen]


def menu3(r, s):
    # The first operation is a fixed rollout control, also used for pruned parents.
    return {
        "accepted": ["KEEP"],
        "failed": ["STANDARD", "INSPECT_REPAIR", "RETRY"],
        "local_pass": ["CLOSE", "STANDARD", "INSPECT_REPAIR"],
        "untested": ["CLOSE", "STANDARD", "INSPECT_REPAIR"],
        "read_after_edit": ["STANDARD", "CLOSE", "ESCALATE"],
        "read": ["STANDARD", "SMALL", "ESCALATE"],
        "rejected": ["INSPECT_REPAIR", "STANDARD", "ESCALATE"],
    }[kind(r, s)]


def select(r, p, result):
    actual = []
    fixed = []
    all_paths = []
    for k, d in p["steps"].items():
        for a in d["actions"]:
            z = result(r, k, a)
            all_paths.append(z)
            if d["active"] or a == "KEEP":
                actual.append(z)
            if d["fixed"] == a:
                fixed.append(z)

    def score(z):
        # Source size and cost break public ties. No generated or terminal test oracle.
        return (len(z["changed"]), size(z), z["cny"], z["key"])

    passed = sorted([z for z in actual if accepted(r, z)], key=score)
    chosen = passed[0] if passed else None
    return dict(
        chosen=chosen["key"] if chosen else None,
        submit=bool(chosen),
        actual=[z["key"] for z in actual],
        fixed=[z["key"] for z in fixed],
        all_paths=[z["key"] for z in all_paths],
        approved=[z["key"] for z in passed],
    )


def plan(r, states, width=2):
    beam = choose_two(r, states, width)
    steps = {}
    for s in states:
        k = s["key"]
        m = menu3(r, s)
        steps[k] = dict(
            kind=kind(r, s),
            active=k in beam,
            actions=m if k in beam else m[:1],
            fixed=m[0],
            cost=s["cny"],
            tokens=s["tokens"],
        )
    return dict(beam=beam, steps=steps)
