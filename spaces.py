"""Which spaces exist, in terminal Herdr and the Herdr App, and their records."""

import json
import os
import socket

import files
import install
from core import (
    PLUGIN_ID,
    ProfileError,
    app_spaces_dir,
    core_json,
    load_config,
    session_dir,
    write_record,
)


def call(method, socket_path=None, **params):
    """Use the socket rather than the CLI: argv would expose env values in `ps`."""
    request = {"id": f"{PLUGIN_ID}:{method}", "method": method, "params": params}
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(10)
            s.connect(socket_path or os.environ["HERDR_SOCKET_PATH"])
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
        tokens={"profile": name or None},
    )


def unrecorded():
    """Yield the record path of every open space that has no record yet."""
    home = install.herdr_config().parent
    for path in {home / "herdr.sock", *home.glob("sessions/*/herdr.sock")}:
        try:
            workspaces = call("workspace.list", socket_path=str(path))["workspaces"]
        except ProfileError:
            continue  # that session isn't running
        for workspace in workspaces:
            record = session_dir(path) / workspace["workspace_id"]
            if not record.exists():
                yield record
    if not install.core_in_use():
        return
    try:
        for terminal in core_json("ls")["terminals"]:
            labels = core_json("get", terminal["address"]).get("labels") or {}
            if space := labels.get("herdr.space"):
                record = app_spaces_dir() / os.path.basename(space)
                if not record.exists():
                    yield record
    except ProfileError:
        return  # the app's core isn't running


def set_default(name):
    """Make `name` the default for new spaces, or pass None for no default."""
    if name:
        if not install.hook_installed():
            raise ProfileError("Add the shell hook first: the default needs it.")
        if not load_config().get("default"):
            # Spaces already open started without a profile; leave them that way.
            for record in unrecorded():
                write_record(record, "")
    files.save_default(name)
