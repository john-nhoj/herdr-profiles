"""Herdr plugin: open spaces with named environment / git identity profiles.

Herdr applies a workspace's `env` only to its first process, so this plugin also
records which profile each workspace uses. A shell hook reads that record and
loads the profile in every later tab, split and restored pane.
"""

import json
import os
import subprocess
import sys

import install
from core import (
    PENDING,
    PLUGIN_ID,
    ProfileError,
    assignments_dir,
    call,
    herdr_terminals,
    pin_profile,
    profile_cwd,
    profile_env,
    write_record,
)
from spaces import show_in_sidebar


def create_space(name, profile):
    """Open a space with a profile, or with none when `name` is empty."""
    context = json.loads(os.environ.get("HERDR_PLUGIN_CONTEXT_JSON") or "{}")
    env = profile_env(name, profile) if name else {}
    result = call(
        "workspace.create",
        cwd=profile_cwd(name, profile) if name else None,
        env={**env, PENDING: name},
        focus=True,
        source_workspace_id=context.get("workspace_id"),
    )
    workspace_id = result["workspace"]["workspace_id"]
    write_record(assignments_dir() / workspace_id, name)
    show_in_sidebar(workspace_id, name)


def created():
    """Label a space opened without the picker. Its shells choose the same profile."""
    if install.hook_installed():
        workspace_id = os.environ["HERDR_WORKSPACE_ID"]
        record = assignments_dir() / workspace_id
        folder = next((f for r, f in herdr_terminals() if r == record), None)
        if name := pin_profile(record, folder):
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


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if command == "install-app":
            install.add_app_mod()
            print(f"Added to the Herdr App: {install.mod_dir()}")
            return
        install.write_hook()
        install.refresh_app_mod()
        if command == "open":
            call("plugin.pane.open", plugin_id=PLUGIN_ID, entrypoint=sys.argv[2], focus=True)
        elif command in ("picker", "setup"):
            import ui

            ui.run(create_space, start_with_setup=command == "setup")
        elif command == "sync":
            sync()
        elif command == "created":
            created()
        else:
            sys.exit(f"unknown command: {command!r}")
    except (ProfileError, OSError, subprocess.SubprocessError) as e:
        sys.exit(f"herdr-profiles: {e}")


if __name__ == "__main__":
    main()
