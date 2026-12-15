"""Product source hashing and line-based deltas for the supported Python tasks."""

import ast
import difflib
import hashlib
import shutil
from pathlib import Path


def source_files(root, short):
    package = root / ("src/" + short if (root / "src" / short).is_dir() else short)
    return sorted(str(path.relative_to(root)) for path in package.rglob("*.py"))


def source_digest(root, short):
    value = hashlib.sha256()
    for name in source_files(root, short):
        value.update(name.encode() + b"\0" + (root / name).read_bytes() + b"\0")
    return value.hexdigest()


def visible_success(result):
    """Allow baseline skips/xfails; any falsely hidden failure is scored offline."""
    outcomes = result.get("outcomes", {})
    return (
        result.get("exit_code") == 0
        and not result.get("timed_out")
        and not result.get("output_truncated")
        and "passed" in outcomes.values()
        and all(value in {"passed", "skipped"} for value in outcomes.values())
    )


def copy_work(source, target):
    shutil.copytree(
        source, target, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache")
    )


def diff(base, work, repo):
    parts = []
    for name in source_files(work, repo):
        before, after = (base / name).read_text(), (work / name).read_text()
        if before != after:
            parts.extend(
                difflib.unified_diff(
                    before.splitlines(keepends=True),
                    after.splitlines(keepends=True),
                    fromfile="a/" + name,
                    tofile="b/" + name,
                )
            )
    return "".join(parts)


def catalog(work, repo):
    result = []
    for path in source_files(Path(work), repo):
        lines = (Path(work) / path).read_text().splitlines(keepends=True)
        tree = ast.parse("".join(lines))

        def visit(node, parents=()):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qualified = (*parents, node.name)
                start = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
                result.append(
                    dict(
                        path=path,
                        symbol=".".join(qualified),
                        start=start,
                        end=node.end_lineno,
                        is_class=isinstance(node, ast.ClassDef),
                    )
                )
                parents = qualified
            for child in ast.iter_child_nodes(node):
                visit(child, parents)

        visit(tree)
    return result
