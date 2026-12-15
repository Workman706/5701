"""Structured contiguous-line edits, restricted to supplied product lines."""

import json
import os
import re
import tempfile
from pathlib import Path, PurePosixPath

LINE_EDIT_RULES = """Repair the Python repository according to the issue. Return ONLY one JSON object:
{"edits":[{"path":"actual/supplied.py","start_line":12,"end_line":12,"replacement":"    corrected Python code\\n"}]}
The example above illustrates the schema only. Use actual supplied paths and real line numbers from CURRENT SOURCE.
Line numbers are 1-based and both endpoints are inclusive. Replace complete source lines. All line numbers refer to the original displayed source, before any edits. Every line in an edited range must be displayed. Ranges must not overlap. Preserve Python indentation in replacement strings. Escape newlines as \\n inside JSON strings. The line-number prefixes and omission markers are display labels, not source. Do not copy SEARCH blocks. Do not edit tests, configuration, or unlisted paths. Use small, justified changes. If no change is justified, return {"edits":[]}. Do not include explanations outside JSON."""

LINE_EDIT_REMINDER = "\n\nReturn ONLY the JSON edits object for this actual issue. Use displayed paths and original line numbers; preserve indentation."


def apply_line_edits(root, text, allowed, shown_ranges, truncated=False):
    """Validate the entire response before writing; roll back OS commit failures."""
    if truncated:
        return dict(ok=False, edits=0, error="truncated_response")
    root = Path(root).resolve()
    staged = []
    originals = {}
    try:
        text = text.strip()
        fence = re.fullmatch(r"```(?:json)?[ \t]*\n(.*?)\n```", text, re.S)
        if fence:
            text = fence.group(1)

        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate_json_key")
                result[key] = value
            return result

        payload = json.loads(text, object_pairs_hook=unique_object)
        if (
            not isinstance(payload, dict)
            or set(payload) != {"edits"}
            or not isinstance(payload["edits"], list)
        ):
            raise ValueError("invalid_json_schema")
        if len(payload["edits"]) > 12:
            raise ValueError("too_many_edits")
        grouped = {}
        for edit in payload["edits"]:
            if not isinstance(edit, dict) or set(edit) != {
                "path",
                "start_line",
                "end_line",
                "replacement",
            }:
                raise ValueError("invalid_edit_schema")
            path, start, end, replacement = (
                edit[k] for k in ["path", "start_line", "end_line", "replacement"]
            )
            if not isinstance(path, str) or path not in allowed:
                raise ValueError("invalid_source_path")
            relative = PurePosixPath(path)
            target = root / path
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or target.resolve() != target
                or not target.is_file()
            ):
                raise ValueError("unsafe_source_path")
            if type(start) is not int or type(end) is not int or not isinstance(replacement, str):
                raise ValueError("invalid_edit_types")
            originals.setdefault(path, target.read_bytes())
            lines = originals[path].decode("utf-8").splitlines(keepends=True)
            if not 1 <= start <= end <= len(lines):
                raise ValueError("line_range_out_of_bounds")
            if not all(
                any(a <= number <= b for a, b in shown_ranges.get(path, []))
                for number in range(start, end + 1)
            ):
                raise ValueError("edit_includes_unshown_source")
            grouped.setdefault(path, []).append((start, end, replacement))
        changed = {}
        for path, edits in grouped.items():
            edits.sort(key=lambda e: e[:2])
            if any(previous[1] >= current[0] for previous, current in zip(edits, edits[1:])):
                raise ValueError("overlapping_edits")
            lines = originals[path].decode("utf-8").splitlines(keepends=True)
            for start, end, replacement in reversed(edits):
                if (
                    replacement
                    and not replacement.endswith("\n")
                    and (end < len(lines) or lines[end - 1].endswith("\n"))
                ):
                    replacement += "\n"
                lines[start - 1 : end] = replacement.splitlines(keepends=True)
            updated = "".join(lines).encode("utf-8")
            if updated != originals[path]:
                changed[path] = updated
        for path, content in changed.items():
            target = root / path
            with tempfile.NamedTemporaryFile(
                dir=target.parent, prefix=".line-edit-", delete=False
            ) as stream:
                temporary = Path(stream.name)
                staged.append((path, temporary))
                stream.write(content)
            temporary.chmod(target.stat().st_mode)
        committed = []
        try:
            for path, temporary in staged:
                os.replace(temporary, root / path)
                committed.append(path)
        except OSError:
            for path in committed:
                (root / path).write_bytes(originals[path])
            raise
        return dict(ok=True, edits=len(payload["edits"]), changed_paths=sorted(changed), error="")
    except (ValueError, TypeError, KeyError, OSError, UnicodeError) as error:
        return dict(ok=False, edits=0, changed_paths=[], error=str(error))
    finally:
        for _, temporary in staged:
            temporary.unlink(missing_ok=True)
