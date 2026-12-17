"""Herdr plugin: open spaces with named environment / git identity profiles.

Herdr applies a workspace's `env` only to its first process, so this plugin also
records which profile each workspace uses. A shell hook reads that record and
loads the profile in every later tab, split and restored pane.
"""

import json
import os
import socket
import subprocess
import sys

import install
from core import ProfileError, assignments_dir, profile_cwd, profile_env

PLUGIN_ID = install.PLUGIN_ID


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
    context = json.loads(os.environ.get("HERDR_PLUGIN_CONTEXT_JSON") or "{}")
    result = call(
        "workspace.create",
        cwd=profile_cwd(name, profile),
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


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        install.write_hook()
        if command == "open":
            call("plugin.pane.open", plugin_id=PLUGIN_ID, entrypoint=sys.argv[2], focus=True)
        elif command in ("picker", "setup"):
            import ui

            ui.run(create_space, start_with_setup=command == "setup")
        elif command == "sync":
            sync()
        else:
            sys.exit(f"unknown command: {command!r}")
    except (ProfileError, OSError, subprocess.SubprocessError) as e:
        sys.exit(f"herdr-profiles: {e}")


if __name__ == "__main__":
    main()
