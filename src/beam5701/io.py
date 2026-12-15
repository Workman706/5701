"""File formats shared by the offline reader and the experiment runner."""

import hashlib
import json
from pathlib import Path


def read(path):
    return Path(path).read_text(encoding="utf-8")


def load(path):
    return json.loads(read(path))


def rows(path):
    return [json.loads(line) for line in read(path).splitlines() if line]


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def write_rows(path, items):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def below(root, name):
    path = (Path(root) / name).resolve()
    check(
        path.is_relative_to(Path(root).resolve()) and path != Path(root).resolve(),
        f"Path outside root: {name}",
    )
    return path


def unique(rows, key):
    index = {}
    for row in rows:
        k = key(row)
        check(k not in index, f"Duplicate key: {k}")
        index[k] = row
    return index
