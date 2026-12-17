"""Herdr plugin: open spaces with named environment / git identity profiles.

Herdr applies a workspace's `env` only to its first process, so this plugin also
records which profile each workspace uses. A shell hook reads that record and
loads the profile in every later tab, split and restored pane.
"""

import curses
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tomllib
from pathlib import Path

PLUGIN_ID = "john-nhoj.profiles"
ROOT = Path(__file__).resolve().parent
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ProfileError(Exception):
    """A problem to show to the user as a plain message."""


# --- Paths -----------------------------------------------------------------


def config_dir():
    return Path(os.environ["HERDR_PLUGIN_CONFIG_DIR"])


def config_file():
    return config_dir() / "profiles.toml"


def assignments_dir():
    """Workspace IDs are only unique per session, so key them by its socket.

    hook.sh computes the same path in shell; keep the two in step.
    """
    session = os.environ["HERDR_SOCKET_PATH"].replace("/", "%")
    return Path(os.environ["HERDR_PLUGIN_STATE_DIR"]) / "spaces" / session


# --- Profiles --------------------------------------------------------------


def load_profiles():
    try:
        data = tomllib.loads(config_file().read_text())
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ProfileError(f"{config_file()}: {e}") from e
    profiles = data.get("profiles", {})
    if not isinstance(profiles, dict) or not all(
        isinstance(p, dict) for p in profiles.values()
    ):
        raise ProfileError("profiles must be written as [profiles.<name>] tables")
    return profiles


def expand(value):
    return os.path.expanduser(value) if value.startswith("~/") else value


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


# --- Herdr -----------------------------------------------------------------


def call(method, **params):
    """Use the socket rather than the CLI: argv would expose env values in `ps`."""
    request = {"id": f"{PLUGIN_ID}:{method}", "method": method, "params": params}
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(10)
            s.connect(os.environ["HERDR_SOCKET_PATH"])
            s.sendall(json.dumps(request).encode() + b"\n")
            with s.makefile() as replies:
                response = json.loads(replies.readline())
    except (OSError, ValueError) as e:
        raise ProfileError(f"{method}: {e}") from e
    if "error" in response:
        raise ProfileError(f"{method}: {response['error'].get('message')}")
    return response["result"]


def show_in_sidebar(workspace_id, name):
    call(
        "workspace.report_metadata",
        workspace_id=workspace_id,
        source=PLUGIN_ID,
        tokens={"profile": name},
    )


def create_space(name, profile):
    cwd = text(profile, "cwd", name)
    if cwd:
        cwd = expand(cwd)
        if not os.path.isdir(cwd):
            raise ProfileError(f"{name}.cwd: no such directory: {cwd}")
    context = json.loads(os.environ.get("HERDR_PLUGIN_CONTEXT_JSON") or "{}")
    result = call(
        "workspace.create",
        cwd=cwd,
        env=profile_env(name, profile),
        focus=True,
        source_workspace_id=context.get("workspace_id"),
    )
    workspace_id = result["workspace"]["workspace_id"]
    directory = assignments_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / workspace_id).write_text(name)
    show_in_sidebar(workspace_id, name)


def sync():
    """Forget closed spaces and restore the sidebar tokens Herdr drops on restart."""
    # Read the records before asking Herdr: a space created in between is then
    # simply not considered, instead of looking closed.
    directory = assignments_dir()
    records = list(directory.iterdir()) if directory.is_dir() else []
    if not records:
        return
    live = {w["workspace_id"] for w in call("workspace.list")["workspaces"]}
    for record in records:
        if record.name in live:
            show_in_sidebar(record.name, record.read_text())
        else:
            record.unlink(missing_ok=True)


# --- Shell hook ------------------------------------------------------------


def write_hook():
    """Generate hook.sh with this installation's paths baked in."""
    state = os.environ["HERDR_PLUGIN_STATE_DIR"]
    hook = f"""\
# Generated by the herdr-profiles plugin. Source it at the end of ~/.bashrc or ~/.zshrc.
if [ -n "${{HERDR_WORKSPACE_ID-}}" ] && [ -n "${{HERDR_SOCKET_PATH-}}" ] &&
   [ -f {shlex.quote(state)}/spaces/"${{HERDR_SOCKET_PATH//\\//%}}/$HERDR_WORKSPACE_ID" ]; then
  eval "$(HERDR_PLUGIN_CONFIG_DIR={shlex.quote(str(config_dir()))} \\
    HERDR_PLUGIN_STATE_DIR={shlex.quote(state)} \\
    python3 {shlex.quote(str(ROOT / "herdr_profiles.py"))} env)"
fi
"""
    path = config_dir() / "hook.sh"
    if not path.exists() or path.read_text() != hook:
        # Replace atomically: a shell may be sourcing it right now.
        temporary = path.with_suffix(f".{os.getpid()}")
        temporary.write_text(hook)
        temporary.replace(path)


def print_env():
    """Print `export` lines for the current workspace's profile."""
    name = (assignments_dir() / os.environ["HERDR_WORKSPACE_ID"]).read_text()
    profiles = load_profiles()
    if name not in profiles:
        raise ProfileError(f"profile {name!r} no longer exists in {config_file()}")
    for key, value in profile_env(name, profiles[name]).items():
        print(f"export {key}={shlex.quote(value)}")


# --- Picker ----------------------------------------------------------------


def edit_config():
    if not config_file().exists():
        shutil.copyfile(ROOT / "profiles.example.toml", config_file())
        config_file().chmod(0o600)
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not editor:
        editor = next((e for e in ("nano", "vi") if shutil.which(e)), None)
    if not editor:
        raise ProfileError(f"set $EDITOR, or edit {config_file()}")
    try:
        subprocess.run([*shlex.split(editor), str(config_file())])
    except (OSError, ValueError) as e:
        raise ProfileError(f"could not run {editor}: {e}") from e


def draw(screen, profiles, selected, error):
    screen.erase()
    height, width = screen.getmaxyx()

    def line(y, value, style=curses.A_NORMAL):
        if 0 <= y < height:
            screen.addnstr(y, 0, value, max(width - 1, 0), style)

    rows = max(height - 4, 1)
    top = max(0, selected - rows + 1)
    names = list(profiles)
    pad = max(map(len, names), default=0)
    if not names and not error:
        line(1, "  No profiles yet. Press e to add one.")
    for y, name in enumerate(names[top : top + rows]):
        description = profiles[name].get("description", "")
        style = curses.A_REVERSE if top + y == selected else curses.A_NORMAL
        line(y, f"  {name:<{pad}}  {description}  ", style)
    if error:
        for i, start in enumerate(range(0, min(len(error), 2 * (width - 1)), width - 1)):
            line(height - 3 + i, error[start : start + width - 1], curses.A_BOLD)
    line(height - 1, "  enter open   e edit profiles   esc cancel", curses.A_DIM)
    screen.refresh()


def pick(screen):
    curses.use_default_colors()
    curses.curs_set(0)
    selected, error = 0, ""

    def reload():
        try:
            return load_profiles(), ""
        except ProfileError as e:
            return {}, str(e)

    profiles, error = reload()
    while True:
        selected = max(0, min(selected, len(profiles) - 1))
        draw(screen, profiles, selected, error)
        key = screen.getch()
        if key in (27, ord("q")):
            return
        if key in (curses.KEY_UP, ord("k")):
            selected -= 1
        elif key in (curses.KEY_DOWN, ord("j")):
            selected += 1
        elif key == ord("e"):
            curses.endwin()
            try:
                edit_config()
                profiles, error = reload()
            except ProfileError as e:
                error = str(e)
            screen.clear()
        elif key in (curses.KEY_ENTER, 10, 13) and profiles:
            name = list(profiles)[selected]
            try:
                create_space(name, profiles[name])
                return
            except ProfileError as e:
                error = str(e)


# --- Entry point -----------------------------------------------------------


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if command == "env":
            print_env()
            return
        write_hook()
        if command == "open-picker":
            call("plugin.pane.open", plugin_id=PLUGIN_ID, entrypoint="picker", focus=True)
        elif command == "pick":
            os.environ.setdefault("ESCDELAY", "25")
            curses.wrapper(pick)
        elif command == "sync":
            sync()
        else:
            sys.exit(f"unknown command: {command!r}")
    except (ProfileError, OSError) as e:
        sys.exit(f"herdr-profiles: {e}")


if __name__ == "__main__":
    main()
