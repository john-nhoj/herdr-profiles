"""Profiles and the record of which workspace uses which profile.

The shell hook runs a copy of this file from the plugin's state directory, so it
must stay self-contained: standard library only, no sibling imports.
"""

import os
import re
import shlex
import sys
import tomllib
from pathlib import Path

ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ProfileError(Exception):
    """A problem to show to the user as a plain message."""


def config_dir():
    return Path(os.environ["HERDR_PLUGIN_CONFIG_DIR"])


def state_dir():
    return Path(os.environ["HERDR_PLUGIN_STATE_DIR"])


def config_file():
    return config_dir() / "profiles.toml"


def assignments_dir():
    """Workspace IDs are only unique per session, so key them by its socket.

    hook.sh computes the same path in shell; keep the two in step.
    """
    return state_dir() / "spaces" / os.environ["HERDR_SOCKET_PATH"].replace("/", "%")


def parse_profiles(source):
    try:
        profiles = tomllib.loads(source).get("profiles", {})
    except tomllib.TOMLDecodeError as e:
        raise ProfileError(f"{config_file()}: {e}") from e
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
    """Print `export` lines for the current workspace's profile."""
    name = (assignments_dir() / os.environ["HERDR_WORKSPACE_ID"]).read_text()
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
