"""Profiles and the record of which space uses which profile.

The shell hook runs a copy of this file from the plugin's state directory, so it
must stay self-contained: standard library only, no sibling imports.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

PLUGIN_ID = "john-nhoj.profiles"
PENDING = "HERDR_PROFILE_PENDING"
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ProfileError(Exception):
    """A problem to show to the user as a plain message."""


def plugin_dir(variable, xdg, default, *parts):
    """Where Herdr's terminal version puts it; the app uses the same place."""
    if directory := os.environ.get(variable):
        return Path(directory)
    base = os.environ.get(xdg) or Path.home() / default
    return Path(base, "herdr", "plugins", *parts, PLUGIN_ID)


def config_dir():
    return plugin_dir("HERDR_PLUGIN_CONFIG_DIR", "XDG_CONFIG_HOME", ".config", "config")


def state_dir():
    return plugin_dir("HERDR_PLUGIN_STATE_DIR", "XDG_STATE_HOME", ".local/state")


def config_file():
    return config_dir() / "profiles.toml"


def session_dir(socket_path):
    """Workspace IDs are only unique per session, so key them by its socket.

    hook.sh computes the same path in shell; keep the two in step.
    """
    return state_dir() / "spaces" / str(socket_path).replace("/", "%")


def assignments_dir():
    return session_dir(os.environ["HERDR_SOCKET_PATH"])


def write_record(record, name):
    """Remember a space's profile. An empty name means it has none on purpose."""
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(name)


def app_spaces_dir():
    """The Herdr App's space IDs are random, so they need no session."""
    return state_dir() / "app-spaces"


def core_command():
    local = Path.home() / ".local/bin/herdr-core"
    command = shutil.which("herdr-core") or (str(local) if local.exists() else None)
    if not command:
        raise ProfileError("herdr-core was not found")
    return command


def core_json(*args):
    """Run herdr-core, which owns every terminal the Herdr App shows."""
    try:
        result = subprocess.run(
            [core_command(), *args, "--json"], capture_output=True, text=True, timeout=10
        )
        if result.returncode:
            raise ProfileError(f"herdr-core: {(result.stderr or result.stdout).strip()}")
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise ProfileError(f"herdr-core: {e}") from e


def app_space():
    """The app space this shell's terminal, or the one that started it, is in."""
    terminal = os.environ["HC_TERMINAL_ID"]
    for _ in range(10):
        record = core_json("get", terminal)
        if space := (record.get("labels") or {}).get("herdr.space"):
            return space
        terminal = record.get("parent")
        if not terminal:
            return None
    return None


def current_record():
    """The file that records this shell's space, or None outside a space."""
    if workspace := os.environ.get("HERDR_WORKSPACE_ID"):
        return assignments_dir() / workspace
    if space := app_space():
        # The label can be set by any program; don't let it name another path.
        return app_spaces_dir() / os.path.basename(space)
    return None


def pin_profile(record):
    """The space's profile. One without a record takes the default and keeps it."""
    if record.is_file():
        return record.read_text()
    name = default_profile(load_config())
    if name:
        write_record(record, name)
    return name


def parse_config(source):
    try:
        return tomllib.loads(source)
    except tomllib.TOMLDecodeError as e:
        raise ProfileError(f"{config_file()}: {e}") from e


def parse_profiles(source):
    profiles = parse_config(source).get("profiles", {})
    if not isinstance(profiles, dict) or not all(
        isinstance(p, dict) for p in profiles.values()
    ):
        raise ProfileError("profiles must be written as [profiles.<name>] tables")
    return profiles


def read_config():
    try:
        return config_file().read_text()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as e:
        raise ProfileError(f"{config_file()}: {e}") from e


def load_config():
    return parse_config(read_config())


def default_profile(config):
    """The profile for spaces opened without choosing one, or None."""
    name = text(config, "default", "profiles.toml")
    if name and name not in config.get("profiles", {}):
        raise ProfileError(f"the default profile {name!r} does not exist")
    return name or None


def load_profiles():
    return parse_profiles(read_config())


def expand(value):
    return os.path.expanduser(value) if value == "~" or value.startswith("~/") else value


def text(table, key, where):
    value = table.get(key)
    if value is not None and not isinstance(value, str):
        raise ProfileError(f"{where}.{key} must be a string")
    return value


def subtable(profile, key, name):
    value = profile.get(key, {})
    if not isinstance(value, dict):
        raise ProfileError(f"{name}.{key} must be a table")
    return value


def profile_cwd(name, profile):
    cwd = text(profile, "cwd", name)
    if not cwd:
        return None
    cwd = expand(cwd)
    if not os.path.isdir(cwd):
        raise ProfileError(f"{name}.cwd: no such directory: {cwd}")
    return cwd


def profile_env(name, profile):
    """Resolve a profile to the variables its shells should have."""
    env = {}

    git = subtable(profile, "git", name)
    unknown = git.keys() - {"name", "email", "ssh_key"}
    if unknown:
        raise ProfileError(f"{name}.git: unknown key {', '.join(sorted(unknown))}")
    # Command-scope git config beats both ~/.gitconfig and the repository's own,
    # and unlike GIT_AUTHOR_* it also shows up in `git config user.email`.
    settings = [
        (f"user.{key}", value)
        for key in ("name", "email")
        if (value := text(git, key, f"{name}.git"))
    ]
    if settings:
        env["GIT_CONFIG_COUNT"] = str(len(settings))
        for i, (key, value) in enumerate(settings):
            env[f"GIT_CONFIG_KEY_{i}"] = key
            env[f"GIT_CONFIG_VALUE_{i}"] = value
    if ssh_key := text(git, "ssh_key", f"{name}.git"):
        ssh_key = expand(ssh_key)
        # ssh only warns about a missing key and then tries the default ones,
        # which would silently use the wrong account.
        if not os.path.isfile(ssh_key):
            raise ProfileError(f"{name}.git.ssh_key: no such file: {ssh_key}")
        env["GIT_SSH_COMMAND"] = (
            f"ssh -i {shlex.quote(ssh_key)} -o IdentitiesOnly=yes"
        )

    for key, value in subtable(profile, "env", name).items():
        if not ENV_NAME.fullmatch(key) or key.startswith("HERDR_"):
            raise ProfileError(f"{name}.env: {key!r} is not an allowed variable name")
        if not isinstance(value, str):
            raise ProfileError(f"{name}.env.{key} must be a string")
        if "\0" in value:
            raise ProfileError(f"{name}.env.{key} contains a NUL character")
        env[key] = expand(value)

    env["HERDR_PROFILE"] = name
    return env


def print_env():
    """Print `export` lines for the current space's profile."""
    record = current_record()
    if record is None:
        return
    pending = os.environ.get(PENDING)
    if pending is not None:
        # The picker started this shell and may not have written the record yet.
        print(f"unset {PENDING}")
        write_record(record, pending)
    name = pin_profile(record)
    if not name:
        return
    profiles = load_profiles()
    if name not in profiles:
        raise ProfileError(f"profile {name!r} no longer exists in {config_file()}")
    for key, value in profile_env(name, profiles[name]).items():
        print(f"export {key}={shlex.quote(value)}")


if __name__ == "__main__":
    try:
        print_env()
    except (ProfileError, OSError) as e:
        sys.exit(f"herdr-profiles: {e}")
