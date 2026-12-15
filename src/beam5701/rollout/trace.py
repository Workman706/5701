"""Read public trajectories with content-addressed requests, patches and tests."""

from ..io import below, check, digest, load, rows, sha, unique
from ..search.policy import accepted, multi_pick


class Trace:
    def __init__(self, folder):
        self.folder = folder
        self.manifest = load(folder / "manifest.json")
        for name, h in self.manifest["hashes"].items():
            check(sha(below(folder, name)) == h, "Modified file: " + name)

        def table(name, *keys):
            values = rows(folder / (name + ".jsonl"))
            check(len(values) == self.manifest["counts"][name], name + " count")
            return unique(
                values, lambda r: r[keys[0]] if len(keys) == 1 else tuple(r[k] for k in keys)
            )

        self.tasks = table("tasks", "instance_id")
        self.nodes = table("trajectories", "id", "key")
        self.patches = table("patches", "task", "sha")
        self.tests = table("public_tests", "ref")
        self.requests = table("requests", "key")
        self.calls = table("model_calls", "ref")
        self.ends = table("endpoints", "task", "parent", "action")
        for key, req in self.requests.items():
            check(digest(req["request"]) == key, "Request hash mismatch")
        for (t, k), z in self.nodes.items():
            z["patch"] = self.patches[t, z["sha"]]["diff"]
            z["test"] = self.tests[z["test_ref"]] if "test_ref" in z else None
            if z["test"]:
                check(z["test"]["sha"] == z["sha"], "Stale public result")
                check(
                    set(z["test"]["targets"]) <= set(self.tasks[t]["visible"]), "Non-public target"
                )
            check(
                abs(sum(self.calls[f]["cost_cny"] for f in z["calls"]) - z["cny"]) < 1e-7,
                "Path billing",
            )
            check(
                sum(self.calls[f]["total_tokens"] for f in z["calls"]) == z["tokens"], "Path tokens"
            )
            if k != "root":
                p = self.nodes[t, z["parent"]]
                check(z["calls"][: len(p["calls"])] == p["calls"], "Lost parent calls")
                check(k.startswith(z["parent"] + ".") or z["parent"] == "root", "Wrong parent")
        for (t, k), z in self.nodes.items():
            if z["action"] == "MULTI" and "candidates" in z:
                kids = [self.nodes[t, c] for c in z["candidates"]]
                winner = multi_pick(self.tasks[t], kids)
                check(z["selected"] == winner and z["sha"] == kids[winner]["sha"], "MULTI mismatch")
                check(
                    len(kids) == 3 and len({s["evidence_hash"] for s in kids}) == 1,
                    "MULTI evidence mismatch",
                )

    def initial(self, task):
        return self.nodes[task["instance_id"], "root"]

    def step(self, task, parent, action):
        k = action if parent["key"] == "root" else parent["key"] + "." + action
        s = self.nodes[task["instance_id"], k]
        check(
            s["parent"] == parent["key"]
            and s["action"] == action
            and s["depth"] == parent["depth"] + 1,
            "Bad edge " + k,
        )
        return s

    def finish(self, task, parent, action):
        t = task["instance_id"]
        entry = self.ends[t, parent["key"], action]
        s = self.nodes[t, entry["final"]]
        check(
            s["key"] == parent["key"]
            if action == "KEEP"
            else s["key"].startswith(parent["key"] + ".Z_" + action),
            "Endpoint mismatch",
        )
        check(entry["passed"] == accepted(task, s), "Wrong public label")
        return s

    def request(self, task, key):
        ref = f"tasks/{task}/tree/{key}/call/api_call.json"
        return self.requests[self.calls[ref]["request_id"]]["request"]
