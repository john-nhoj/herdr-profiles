"""The Herdr App mod's backend: runs on the space's machine, prints one JSON value."""

import json
import os
import secrets
import sys

import files
import install
import spaces
from core import (
    ProfileError,
    app_spaces_dir,
    config_file,
    core_json,
    default_profile,
    load_config,
    load_profiles,
    profile_cwd,
    profile_env,
    write_record,
)

FIELDS = ("description", "cwd", "git.name", "git.email", "git.ssh_key")


def field(profile, path):
    """A form field's value; "" when absent or not something the form can show."""
    *tables, key = path.split(".")
    for table in tables:
        profile = profile.get(table)
        if not isinstance(profile, dict):
            return ""
    value = profile.get(key, "")
    return value if isinstance(value, str) else ""


def status():
    rc = install.rc_file()
    try:
        default, warning = default_profile(load_config()), None
    except ProfileError as e:
        default, warning = None, str(e)  # still show the list, to choose another
    return {
        "profiles": [
            {"name": name, **{f: field(profile, f) for f in FIELDS}}
            for name, profile in load_profiles().items()
        ],
        "default": default,
        "warning": warning,
        "ssh_keys": install.ssh_keys(),
        "file": install.short(config_file()),
        "hook": {
            "installed": install.hook_installed(),
            "file": install.short(rc) if rc else None,
            "lines": install.hook_lines(),
        },
    }


def save(name, values, is_new):
    name = name.strip()
    if not name:
        raise ProfileError("Give the profile a name.")
    if not name.isprintable():
        raise ProfileError("The name contains characters that can't be used.")
    if is_new and name in load_profiles():
        raise ProfileError(f"There is already a profile named {name}.")
    values = {f: values.get(f, "").strip() for f in FIELDS}
    # Check the paths now rather than when the profile is opened.
    candidate = {"cwd": values["cwd"], "git": {"ssh_key": values["git.ssh_key"]}}
    profile_cwd(name, candidate)
    profile_env(name, candidate)
    files.save_profile(name, values)
    return status()


def open_space(name, folder):
    """Start a shell in a new space. The app shows any terminal with these labels.

    An empty name opens a space without a profile, even when there is a default.
    """
    if not install.hook_installed():
        raise ProfileError("Add the shell hook first.")
    cwd = None
    if name:
        profiles = load_profiles()
        if name not in profiles:
            raise ProfileError(f"There is no profile named {name}.")
        profile_env(name, profiles[name])  # fail here rather than in the new shell
        cwd = profile_cwd(name, profiles[name])
    if not cwd:
        cwd = folder if folder and os.path.isdir(folder) else os.path.expanduser("~")
    space, tab = f"sp{secrets.token_hex(16)}", f"tb{secrets.token_hex(16)}"
    # Record the profile before the shell starts: its hook reads this.
    record = app_spaces_dir() / space
    write_record(record, name)
    try:
        terminal = core_json(
            "run", "--bg", "--keep", "--no-parent", "--cwd", cwd,
            "--label", f"herdr.space={space}",
            "--label", f"herdr.tab={tab}",
            "--label", "herdr.seen=0",
        )  # fmt: skip
    except ProfileError:
        record.unlink()
        raise
    return {"space": space, "terminal": terminal["address"]}


def main():
    command, *args = sys.argv[1:]
    try:
        install.write_hook()
        if command == "status":
            result = status()
        elif command == "add-hook":
            if not install.rc_file():
                raise ProfileError("Only bash and zsh are supported.")
            if not install.hook_installed():
                install.add_hook()
            result = status()
        elif command == "save":
            request = json.loads(args[0])
            result = save(request["name"], request["values"], request["is_new"])
        elif command == "delete":
            files.delete_profile(args[0])
            result = status()
        elif command == "default":
            spaces.set_default(args[0] or None)
            result = status()
        elif command == "open":
            result = open_space(args[0], args[1])
        else:
            raise ProfileError(f"unknown command: {command}")
    except (ProfileError, OSError) as e:
        result = {"error": str(e)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
