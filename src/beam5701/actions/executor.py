"""Actions shared by paid collection and strict local model replay."""

import re
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from ..environment.source import copy_work, diff, source_digest, visible_success
from ..evaluation.recheck import complete, failures, isolated
from ..io import below, check, digest, load, save
from ..search.policy import accepted, changed, multi_pick
from . import evidence, repair, retrieval, verify


class Executor:
    def __init__(self, project, out, client, site, config, trace=None):
        self.out = out
        self.client = client
        self.site = site
        self.trace = trace
        self.budget = load(project / "configs/budget.json")
        self.instructions = load(project / "prompts/v1/repair.json")
        if config["prompts"] != "v1":
            self.instructions.update(
                load(below(project / "prompts", config["prompts"]) / "repair.json")
            )
        self.nodes = {}
        self.ends = []
        self.public = {}
        self.blind = []

    def record(self, s):
        check(
            s["tokens"] <= self.budget["max_tokens"] and s["seconds"] <= self.budget["max_seconds"],
            "Path budget exhausted",
        )
        check(not s["test"] or s["test"]["sha"] == s["sha"], "Stale test")
        key = (s["id"], s["key"])
        if self.trace:
            old = self.trace.nodes[key]
            for name in (
                "sha",
                "parent",
                "depth",
                "ops",
                "patch",
                "error",
                "test",
                "calls",
                "tokens",
                "evidence",
                "changed",
            ):
                check(s[name] == old[name], f"Replay mismatch for {key} on {name}")
            s["seconds"] = old["seconds"]
        check(key not in self.nodes, "Repeated decision key")
        self.nodes[key] = s
        return s

    def generate(self, ref, model, system, message, stage, limit, spent):
        check(
            self.client.count(model, system, message) + limit
            <= min(self.budget["max_call_tokens"], self.budget["max_tokens"] - spent),
            "Insufficient token budget",
        )
        if self.trace:
            return self.client.call(ref, model, system, message, stage, limit, spent)
        return self.client.call(
            below(self.out, ref).parent,
            model,
            system,
            message,
            stage,
            spent,
            self.budget["max_tokens"],
            max_output=limit,
        )

    def initial(self, r):
        t = r["instance_id"]
        work = Path(r["source_path"])
        check(
            source_digest(work, r["repository_short"]) == r["source_sha256"],
            "Initial hash mismatch",
        )
        msg = (
            verify.INSTRUCTION
            + "\n\nPackage "
            + r["repository_short"]
            + "\nIssue\n"
            + r["problem_statement"]
        )
        api = self.generate(
            f"tasks/{t}/blind/api_call.json", "v32", verify.SYSTEM, msg, "GENERATE_VERIFY", 850, 0
        )
        code, status = verify.parse(r, api)
        if code:
            with TemporaryDirectory() as temp:
                checkout = Path(temp) / "public"
                copy_work(work, checkout)
                dest = below(checkout, verify.TARGET)
                check(not dest.exists(), "Generated check would overwrite a test")
                dest.write_text(code)
                probes = [isolated(checkout, [verify.TARGET], self.site) for _ in range(2)]
                status = (
                    "active" if all(map(verify.red, probes)) else "non_discriminating_or_invalid"
                )
        self.blind.append(dict(task=t, status=status))
        return self.record(repair.initial(r))

    def inspect(self, r, p, tag, level=True):
        s = repair.start(r, p, tag, tag, level)
        started = time.monotonic()
        prior = {k for e in p["evidence"] for k in e["tests"]}
        tests = {}
        for _, path, fn, code in evidence.test_options(r, p):
            key = path + "::" + fn
            if key not in prior:
                tests[key] = code
            if len(tests) == 2:
                break
        check(tests, "No unread public examples")
        s["evidence"] = p["evidence"] + [dict(kind=tag, tests=tests)]
        s["seconds"] += time.monotonic() - started
        return self.record(s)

    def test(self, r, p, kind, tag=None, level=True):
        s = repair.start(r, p, tag or kind, kind, level)
        work = Path(s["work"])
        targets = [evidence.test_options(r, s)[0][1]] if kind == "LOCAL" else sorted(r["visible"])
        check(set(targets) <= set(r["visible"]) and targets, "Invalid test target")
        ref = f"tasks/{s['id']}/public_cache/{s['sha']}_{digest(targets)[:16]}.json"
        if ref not in self.public:
            if self.trace:
                v = self.trace.tests[ref]
                check(v["targets"] == targets and v["kind"] == kind, "Public test target mismatch")
            else:
                now = time.monotonic()
                res = isolated(work, targets, self.site)
                text = res.get("stdout", "") + "\n" + res.get("stderr", "")
                excerpt = "\n".join(
                    z
                    for z in text.splitlines()
                    if z.startswith("E ") or re.match(r"^(?:/work/)?[a-z_/]+\.py:\d+", z)
                )[:720]
                v = dict(
                    kind=kind,
                    sha=s["sha"],
                    targets=targets,
                    fails=failures(res),
                    passed=visible_success(res),
                    valid=complete(res),
                    exit=res["exit_code"],
                    excerpt=excerpt or text[-450:],
                    elapsed=time.monotonic() - now,
                    ref=ref,
                )
            self.public[ref] = v
        v = self.public[ref]
        s.update(test=v, tests=s["tests"] + [ref], seconds=s["seconds"] + v["elapsed"])
        return self.record(s)

    def edit(self, r, p, action, tag=None, role=None, instruction=None, focused=False):
        s = repair.start(r, p, tag or action, action)
        source = p
        if action == "RETRY":
            source = dict(
                p,
                work=r["source_path"],
                sha=r["source_sha256"],
                changed=[],
                patch="",
                test=None,
                restart_from=p["patch"] + "\n" + str((p["test"] or {}).get("fails", [])[:5]),
            )
        model = "v32" if action == "ESCALATE" else "qwen"
        role = role or ("STANDARD" if action in ("ESCALATE", "INSPECT_REPAIR") else action)
        req = repair.prompt(
            self.client,
            r,
            source,
            role,
            instruction or self.instructions[role],
            retrieval.focused if focused else evidence.view,
        )
        prefix = f"tasks/{s['id']}/tree/{s['key']}"
        ref = prefix + "/call/api_call.json"
        dest = below(self.out, prefix)
        if not self.trace:
            save(dest / "prompt.json", req)
        api = self.generate(
            ref,
            model,
            evidence.SYSTEM,
            req["message"],
            action,
            768 if role == "SMALL" else 1536,
            p["tokens"],
        )
        s.update(
            tokens=p["tokens"] + api["total_tokens"],
            cny=p["cny"] + api["cost_cny"],
            calls=p["calls"] + [ref],
            evidence_hash=req["evidence_hash"],
        )
        now = time.monotonic()
        work = dest / "work"
        patch = repair.apply(work, source, r, role, api, req)
        if patch["ok"]:
            delta = diff(Path(r["source_path"]), work, r["repository_short"])
            s.update(
                work=str(work),
                sha=source_digest(work, r["repository_short"]),
                changed=[x[6:] for x in delta.splitlines() if x.startswith("+++ b/")],
                patch=delta,
                error="",
                test=None,
            )
        else:
            s.update(error=patch["error"])
        s["seconds"] += time.monotonic() - now + api["seconds"] - api["quota_wait_seconds"]
        return self.record(s)

    def multi(self, r, p, tag="MULTI", instructions=None, focused=False):
        kids = []
        for role in "ABC":
            z = self.edit(
                r, p, "MULTI", tag + "_" + role, role, (instructions or {}).get(role), focused
            )
            if not z["error"]:
                z = self.test(r, z, "BROAD", level=False)
            kids.append(z)
        check(len({k["evidence_hash"] for k in kids}) == 1, "Different MULTI evidence")
        i = multi_pick(r, kids)
        out = repair.start(r, p, tag, "MULTI")
        for k in ("work", "changed", "patch", "error", "sha", "test"):
            out[k] = kids[i][k]
        for k in ("tokens", "cny", "seconds"):
            out[k] = p[k] + sum(z[k] - p[k] for z in kids)
        for k in ("calls", "tests"):
            out[k] = p[k] + [x for z in kids for x in z[k][len(p[k]) :]]
        out.update(candidates=[z["key"] for z in kids], selected=i)
        return self.record(out)

    def step(self, r, p, action):
        if action in ("LOCAL", "BROAD"):
            return self.test(r, p, action)
        if action in ("INSPECT", "INSPECT_CALLERS"):
            return self.inspect(r, p, action)
        if action == "MULTI":
            return self.multi(r, p)
        return self.edit(r, p, action)

    def finish(self, r, p, action, tag=None, instruction=None):
        main = tag is None
        tag = tag or "Z_" + action
        if action == "KEEP":
            check(accepted(r, p), "Ineligible KEEP")
            z = p
        elif action == "CLOSE":
            z = self.test(r, p, "BROAD", tag)
        else:
            base = (
                self.inspect(r, p, tag + "_READ", level=False) if action == "INSPECT_REPAIR" else p
            )
            z = self.edit(r, base, action, tag=tag, instruction=instruction)
            if changed(r, z) and (not z["test"] or z["test"]["kind"] != "BROAD"):
                z = self.test(r, z, "BROAD", level=False)
        if main:
            self.ends.append(
                dict(
                    task=p["id"],
                    parent=p["key"],
                    action=action,
                    final=z["key"],
                    passed=accepted(r, z),
                )
            )
        return z
