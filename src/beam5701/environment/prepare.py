"""Produce the five public fixtures from hash-pinned local dataset files."""

import hashlib
import json
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from ..io import below, check, load, rows, sha
from .source import copy_work, source_digest


def tree_hash(root):
    value = hashlib.sha256()
    for name in sorted(
        f.relative_to(root).as_posix()
        for f in root.rglob("*")
        if f.is_file()
        and not set(f.relative_to(root).parts) & {".git", "__pycache__", ".pytest_cache"}
    ):
        value.update(name.encode() + b"\0" + (root / name).read_bytes() + b"\0")
    return value.hexdigest()


def prepare(project, data, dest):
    spec = load(project / "datasets/manifests/snapshots.json")
    tasks = rows(project / "datasets/rollouts/beam5/tasks.jsonl")
    check(not dest.exists(), "Choose a fresh destination")
    with TemporaryDirectory(prefix="beam5701-inputs-") as tmp:
        build = Path(tmp) / "public"
        for repo, snapshot in spec["sources"].items():
            table = below(data, snapshot["table"])
            arc = below(data, snapshot["archive"])
            check(
                sha(table) == snapshot["table_sha256"] and sha(arc) == snapshot["archive_sha256"],
                "Input hash mismatch",
            )
            base = Path(tmp) / repo
            with tarfile.open(arc) as tar:
                for m in tar:
                    check(
                        m.isfile() or m.isdir(), "Only regular files and directories are supported"
                    )
                    if not m.isfile():
                        continue
                    f = below(base, Path(*Path(m.name).parts[1:]))
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(tar.extractfile(m).read())
            check(tree_hash(base) == snapshot["clean_tree_sha256"], "Clean snapshot mismatch")
            subset = {t["instance_id"]: t for t in tasks if t["repository_short"] == repo}
            with table.open() as stream:
                for row in map(json.loads, stream):
                    t = row["instance_id"]
                    if t not in subset:
                        continue
                    r = subset[t]
                    check(row["problem_statement"] == r["problem_statement"], "Task mismatch")
                    work = below(build, t)
                    copy_work(base, work)
                    subprocess.run(
                        ["git", "apply", "--whitespace=nowarn", "-"],
                        cwd=work,
                        input=row["patch"].encode(),
                        timeout=30,
                        check=True,
                        capture_output=True,
                    )
                    for f in (work / "tests").glob("test_*.py"):
                        if f.relative_to(work).as_posix() not in r["visible"]:
                            f.unlink()
                    check(
                        source_digest(work, repo) == r["source_sha256"]
                        and tree_hash(work) == spec["public_sha256"][t],
                        "Public fixture mismatch",
                    )
        check(len(list(build.iterdir())) == len(tasks), "Missing public fixtures")
        copy_work(build, dest)
    return dict(tasks=len(tasks), verified=True)
