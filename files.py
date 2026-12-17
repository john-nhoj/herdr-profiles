"""Careful edits to files the user also edits by hand."""

import json
import os
import re
import shutil
import tempfile
import time
import tomllib
from pathlib import Path

from core import (
    ProfileError,
    config_file,
    parse_config,
    parse_profiles,
    read_config,
    state_dir,
)

START = "# >>> herdr-profiles >>>"
END = "# <<< herdr-profiles <<<"
BLOCK = re.compile(rf"\n?^{START}\n.*?^{END}\n?", re.M | re.S)


def replace_file(path, content, new_mode=0o644):
    """Write atomically, keeping the file's mode and following symlinks."""
    target = Path(os.path.realpath(path))
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        if target.exists():
            shutil.copymode(target, temporary)
        else:
            os.chmod(temporary, new_mode)
        os.replace(temporary, target)
    except BaseException:
        os.unlink(temporary)
        raise


def backup(path):
    if path.exists():
        directory = state_dir() / "backups"
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        name = f"{path.name.lstrip('.')}-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(path, directory / name)


def read(path):
    try:
        return path.read_text()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as e:
        raise ProfileError(f"{path}: {e}") from e


def with_block(content, lines):
    """Append a marked block that remove_block() can find again."""
    content = BLOCK.sub("", content)
    if content and not content.endswith("\n"):
        content += "\n"
    separator = "\n" if content else ""
    return f"{content}{separator}{START}\n{lines}\n{END}\n"


def has_block(path):
    return bool(BLOCK.search(read(path)))


def remove_block(path):
    content = read(path)
    if BLOCK.search(content):
        backup(path)
        replace_file(path, BLOCK.sub("", content))


# --- profiles.toml ---------------------------------------------------------
#
# The standard library can read TOML but not write it, and rewriting the whole
# file would lose comments anyway. So these edit single lines, then parse the
# result and refuse to save unless it holds exactly the intended data.


def quote(value):
    return json.dumps(value, ensure_ascii=False)


def header(path):
    return "[" + ".".join(
        k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else quote(k) for k in path
    ) + "]"


def parse_header(line):
    """Return the path of a `[table]` line, or None for any other line."""
    if not line.lstrip().startswith("[") or line.lstrip().startswith("[["):
        return None
    try:
        table = tomllib.loads(line)
    except tomllib.TOMLDecodeError:
        return None
    path = []
    while table:
        key, table = next(iter(table.items()))
        path.append(key)
    return tuple(path)


def blocks(lines):
    """Yield (path, start, end); end excludes comments leading the next table."""
    starts = [(p, i) for i, line in enumerate(lines) if (p := parse_header(line))]
    for n, (path, start) in enumerate(starts):
        end = starts[n + 1][1] if n + 1 < len(starts) else len(lines)
        while end > start + 1 and lines[end - 1].strip()[:1] in ("", "#"):
            end -= 1
        yield path, start, end


def set_value(lines, path, key, value):
    found = next((b for b in blocks(lines) if b[0] == path), None)
    if not found:
        if value:
            if lines and lines[-1].strip():
                lines.append("")
            lines += [header(path), f"{key} = {quote(value)}"]
        return
    _, start, end = found
    for i in range(start + 1, end):
        try:
            present = key in tomllib.loads(lines[i])
        except tomllib.TOMLDecodeError:
            continue
        if present:
            lines[i : i + 1] = [f"{key} = {quote(value)}"] if value else []
            return
    if value:
        lines.insert(end, f"{key} = {quote(value)}")


def without_empty(profile):
    return {k: v for k, v in profile.items() if v != {}}


def commit(lines, expected, default):
    content = "\n".join(lines).strip("\n") + "\n"
    try:
        actual = parse_profiles(content)
        same_default = parse_config(content).get("default") == default
    except ProfileError:
        actual, same_default = None, False
    if not same_default or {k: without_empty(v) for k, v in actual.items()} != {
        k: without_empty(v) for k, v in expected.items()
    }:
        raise ProfileError(
            "this file is laid out in a way the form can't edit safely; "
            "press e in the picker to edit it yourself"
        )
    replace_file(config_file(), content, new_mode=0o600)


def save_profile(name, values):
    """Set a profile's form fields. Keys are `description`, `git.name`, ..."""
    source = read_config()
    expected = parse_profiles(source)
    profile = expected.setdefault(name, {})
    lines = source.splitlines()
    if not any(b[0] == ("profiles", name) for b in blocks(lines)) and not profile:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(header(("profiles", name)))
    for field, value in values.items():
        *tables, key = field.split(".")
        set_value(lines, ("profiles", name, *tables), key, value)
        table = profile
        for t in tables:
            table = table.setdefault(t, {})
        if value:
            table[key] = value
        else:
            table.pop(key, None)
    commit(lines, expected, parse_config(source).get("default"))


def set_default_line(lines, name):
    """`default` is a top-level key, so it has to come before the first table."""
    end = next((i for i, line in enumerate(lines) if line.lstrip()[:1] == "["), len(lines))
    for i in range(end):
        try:
            present = "default" in tomllib.loads(lines[i])
        except tomllib.TOMLDecodeError:
            continue
        if present:
            lines[i : i + 1] = [f"default = {quote(name)}"] if name else []
            return
    if name:
        lines[0:0] = [f"default = {quote(name)}", ""]


def save_default(name):
    source = read_config()
    profiles = parse_profiles(source)
    if name and name not in profiles:
        raise ProfileError(f"There is no profile named {name}.")
    lines = source.splitlines()
    set_default_line(lines, name)
    commit(lines, profiles, name)


def delete_profile(name):
    source = read_config()
    expected = parse_profiles(source)
    expected.pop(name, None)
    lines = source.splitlines()
    for path, start, end in reversed(list(blocks(lines))):
        if path[:2] == ("profiles", name):
            del lines[start:end]
    default = parse_config(source).get("default")
    if default == name:
        default = None
        set_default_line(lines, None)
    backup(config_file())
    commit(lines, expected, default)
