"""The popup: profile picker, profile form and setup screens."""

import curses
import os
import shlex
import shutil
import subprocess
import textwrap

import files
import install
import spaces
from core import ProfileError, config_file, default_profile, load_config, load_profiles, profile_cwd, profile_env, state_dir

ESC, ENTER, TAB = "\x1b", ("\n", "\r", curses.KEY_ENTER), "\t"
BACKSPACE = ("\x7f", "\b", curses.KEY_BACKSPACE)


class View:
    """A thin layer over curses that clips instead of raising at the edges."""

    def __init__(self, screen):
        self.screen = screen

    def line(self, y, value, style=curses.A_NORMAL, x=2):
        height, width = self.screen.getmaxyx()
        if 0 <= y < height and x < width - 1:
            self.screen.addnstr(y, x, value, width - 1 - x, style)

    def wrap(self, y, value, style=curses.A_NORMAL):
        width = max(self.screen.getmaxyx()[1] - 4, 10)
        for paragraph in value.split("\n"):
            for row in textwrap.wrap(paragraph, width) or [""]:
                self.line(y, row, style)
                y += 1
        return y

    def start(self, title):
        self.screen.erase()
        self.line(0, title, curses.A_BOLD)

    def finish(self, help_text, error=""):
        height, width = self.screen.getmaxyx()
        if error:
            rows = len(textwrap.wrap(error, max(width - 4, 10)))
            self.wrap(height - 2 - rows, error, curses.A_BOLD | curses.A_REVERSE)
        self.line(height - 1, help_text, curses.A_DIM)
        self.screen.refresh()

    def key(self):
        while True:
            try:
                return self.screen.get_wch()
            except curses.error:  # interrupted, e.g. by a resize
                continue


class Field:
    def __init__(self, label, value="", hint="", choices=(), locked=False):
        self.label, self.value, self.hint = label, value, hint
        self.choices, self.locked = choices, locked
        self.cursor = len(value)

    def handle(self, key):
        if self.locked:
            return
        if self.choices and key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            options = ["", *self.choices]
            at = options.index(self.value) if self.value in options else 0
            self.value = options[(at + (1 if key == curses.KEY_RIGHT else -1)) % len(options)]
            self.cursor = len(self.value)
        elif key == curses.KEY_LEFT:
            self.cursor = max(0, self.cursor - 1)
        elif key == curses.KEY_RIGHT:
            self.cursor = min(len(self.value), self.cursor + 1)
        elif key == curses.KEY_HOME:
            self.cursor = 0
        elif key == curses.KEY_END:
            self.cursor = len(self.value)
        elif key in BACKSPACE and self.cursor:
            self.value = self.value[: self.cursor - 1] + self.value[self.cursor :]
            self.cursor -= 1
        elif isinstance(key, str) and key.isprintable():
            self.value = self.value[: self.cursor] + key + self.value[self.cursor :]
            self.cursor += 1

    def draw(self, view, y, focused, label_width):
        view.line(y, self.label, curses.A_BOLD if focused else curses.A_NORMAL)
        x = label_width + 4
        room = max(view.screen.getmaxyx()[1] - x - 2, 1)
        if not self.value and not focused:
            view.line(y, self.hint, curses.A_DIM, x)
            return
        offset = max(0, self.cursor - room + 1)
        visible = self.value[offset : offset + room]
        style = curses.A_DIM if self.locked else curses.A_NORMAL
        view.line(y, visible, style | (curses.A_UNDERLINE if focused else 0), x)
        if focused and not self.locked:
            at = self.cursor - offset
            view.line(y, visible[at : at + 1] or " ", curses.A_REVERSE, x + at)


def confirm(view, title, message):
    view.start(title)
    view.wrap(2, message)
    view.finish("y yes   any other key no")
    return view.key() in ("y", "Y")


# --- Setup -----------------------------------------------------------------


def skipped_marker():
    return state_dir() / "setup-skipped"


def setup_missing():
    """What setup still has to add. Unsupported shells have no hook to add."""
    missing = []
    if not install.current_shortcut():
        missing.append("shortcut")
    if not install.hook_installed():
        missing.append("hook")
    return missing


def setup_shortcut(view):
    field = Field("Shortcut", install.suggest_key())
    path = install.short(install.herdr_config())
    error = ""
    while True:
        view.start("Setup: shortcut")
        y = view.wrap(2, "Choose the keys that open this window.")
        field.draw(view, y + 1, True, len(field.label))
        y = view.wrap(y + 3, f"This will be added to {path}:")
        view.wrap(y + 1, install.shortcut_lines(field.value), curses.A_DIM)
        view.finish("enter add   esc skip", error)
        key = view.key()
        if key == ESC:
            return
        if key in ENTER:
            try:
                install.add_shortcut(field.value)
                return
            except (ProfileError, OSError, subprocess.SubprocessError) as e:
                error = str(e)
        else:
            error = ""
            field.handle(key)


def setup_hook(view):
    path = install.rc_file()
    error = ""
    while True:
        view.start("Setup: shell hook")
        y = view.wrap(
            2,
            "Herdr gives a profile only to a space's first shell. This hook loads it "
            "in new tabs and splits too. Without it, they use your default git identity.",
        )
        if path:
            y = view.wrap(y + 1, f"This will be added to {install.short(path)}:")
            view.wrap(y + 1, install.hook_lines(), curses.A_DIM)
            view.finish("enter add   esc skip", error)
        else:
            view.wrap(y + 1, "Only bash and zsh are supported, and your shell is neither.")
            view.finish("esc continue")
        key = view.key()
        if key == ESC:
            return
        if key in ENTER and path:
            try:
                install.add_hook()
                return
            except (ProfileError, OSError) as e:
                error = str(e)


def setup(view):
    """Offer whatever is missing, one change at a time, then show the result."""
    missing = setup_missing()
    if "shortcut" in missing:
        setup_shortcut(view)
    if "hook" in missing:
        setup_hook(view)
    if setup_missing():
        skipped_marker().touch()
    else:
        skipped_marker().unlink(missing_ok=True)
    note = ""
    while True:
        rc = install.rc_file()
        view.start("Setup")
        view.line(2, f"Shortcut     {install.current_shortcut() or 'not added'}")
        hook = install.short(rc) if install.hook_installed() else "not added"
        view.line(3, f"Shell hook   {hook}")
        has_app = install.app_home().is_dir()
        if has_app:
            view.line(4, f"Herdr App    {'added' if install.app_mod_installed() else 'not added'}")
        view.line(6, f"Backups of changed files: {install.short(state_dir() / 'backups')}", curses.A_DIM)
        add = "a add to Herdr App   " if has_app and not install.app_mod_installed() else ""
        view.finish(f"enter profiles   {add}u undo setup   esc close", note)
        key = view.key()
        if key in ENTER:
            return True
        if key == ESC:
            return False
        if key == "a" and has_app:
            try:
                install.add_app_mod()
                note = 'Added. In the app, open the command palette and type "profile".'
            except (ProfileError, OSError) as e:
                note = str(e)
        if key == "u" and confirm(
            view,
            "Undo setup?",
            "This removes the shortcut and the shell hook that setup added.\n"
            "Your profiles are kept.",
        ):
            skipped_marker().touch()
            left = install.undo()
            note = "Removed."
            if left:
                note = f"Added by hand, so remove it yourself: {', '.join(left)}"


# --- Profile form ----------------------------------------------------------


def edit_profile(view, name=None):
    """Create a profile, or change `name`. Returns the saved profile's name."""
    profile = load_profiles().get(name, {}) if name else {}
    git = profile.get("git", {})

    def initial(table, key):
        value = table.get(key, "") if isinstance(table, dict) else ""
        return value if isinstance(value, str) else ""

    fields = {
        "name": Field("Profile", name or "", "required", locked=bool(name)),
        "description": Field("Description", initial(profile, "description"), "optional"),
        "git.name": Field("Git name", initial(git, "name"), "from your git config"),
        "git.email": Field("Git email", initial(git, "email"), "from your git config"),
        "git.ssh_key": Field("SSH key", initial(git, "ssh_key"), "ssh default", install.ssh_keys()),
        "cwd": Field("Folder", initial(profile, "cwd"), "same as the current space"),
    }
    order = list(fields)
    label_width = max(len(f.label) for f in fields.values())
    focus, error = (1 if name else 0), ""
    while True:
        field = fields[order[focus]]
        view.start(f"Change {name}" if name else "New profile")
        for i, f in enumerate(fields.values()):
            f.draw(view, 2 + i, i == focus, label_width)
        tip = ""
        if field.locked:
            tip = "To rename a profile, edit the file: press e in the picker."
        elif field.choices:
            tip = "Press left or right to choose a key from ~/.ssh, or type a path."
        view.line(3 + len(fields), tip, curses.A_DIM)
        view.finish("enter save   tab next   esc cancel", error)
        key = view.key()
        if key == ESC:
            return None
        if key in (TAB, curses.KEY_DOWN):
            focus = (focus + 1) % len(order)
        elif key in (curses.KEY_BTAB, curses.KEY_UP):
            focus = (focus - 1) % len(order)
        elif key in ENTER:
            values = {k: f.value.strip() for k, f in fields.items()}
            new_name = values.pop("name")
            try:
                if not new_name:
                    raise ProfileError("Give the profile a name.")
                if not name and new_name in load_profiles():
                    raise ProfileError(f"There is already a profile named {new_name}.")
                # Check the paths now rather than when the profile is opened.
                candidate = {"cwd": values["cwd"], "git": {"ssh_key": values["git.ssh_key"]}}
                profile_cwd(new_name, candidate)
                profile_env(new_name, candidate)
                files.save_profile(new_name, values)
                return new_name
            except (ProfileError, OSError) as e:
                error = str(e)
        else:
            error = ""
            field.handle(key)


def edit_file():
    if not config_file().exists():
        shutil.copyfile(install.ROOT / "profiles.example.toml", config_file())
        config_file().chmod(0o600)
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not editor:
        editor = next((e for e in ("nano", "vi") if shutil.which(e)), None)
    if not editor:
        raise ProfileError(f"set $EDITOR, or edit {config_file()}")
    curses.endwin()
    try:
        subprocess.run([*shlex.split(editor), str(config_file())])
    except (OSError, ValueError) as e:
        raise ProfileError(f"could not run {editor}: {e}") from e


# --- Picker ----------------------------------------------------------------


def pick(view, create_space):
    selected, error = 0, ""
    while True:
        try:
            profiles = load_profiles()
        except ProfileError as e:
            profiles, error = {}, str(e)
        try:
            default = default_profile(load_config())
        except ProfileError as e:
            default, error = None, error or str(e)
        # With a default there has to be a way to open a space without one.
        names = [*profiles, *([""] if default else [])]
        selected = max(0, min(selected, len(names) - 1))

        view.start("New space with profile")
        rows = max(view.screen.getmaxyx()[0] - 8, 1)
        top = max(0, selected - rows + 1)
        pad = max(map(len, names), default=0)
        if not names and not error:
            view.line(2, "No profiles yet. Press n to add one.")
        for y, name in enumerate(names[top : top + rows]):
            style = curses.A_REVERSE if top + y == selected else curses.A_NORMAL
            if not name:
                view.line(2 + y, " No profile ", style)
                continue
            description = profiles[name].get("description", "")
            mark = "* " if name == default else "  "
            view.line(2 + y, f" {mark}{name:<{pad}}  {description} ", style)
        if default:
            view.line(4 + min(rows, len(names)), "* default for new spaces", curses.A_DIM)
        warning = ""
        if "hook" in setup_missing():
            warning = "New tabs won't use the profile until setup is done. Press s."
        view.finish(
            "enter open  n new  c change  d delete  m default  e file  s setup  esc close",
            error or warning,
        )

        key = view.key()
        error = ""
        name = names[selected] if names else None
        is_none_row = name == ""
        try:
            if key in (ESC, "q"):
                return
            if key in (curses.KEY_UP, "k"):
                selected -= 1
            elif key in (curses.KEY_DOWN, "j"):
                selected += 1
            elif key == "n":
                if saved := edit_profile(view):
                    selected = list(load_profiles()).index(saved)
            elif key == "e":
                edit_file()
                view.screen.clear()
            elif key == "s":
                if not setup(view):
                    return
            elif key == "c" and name:
                edit_profile(view, name)
            elif key == "m" and name:
                spaces.set_default(None if name == default else name)
            elif key == "d" and name:
                if confirm(
                    view,
                    f"Delete {name}?",
                    "Spaces already using it keep it in their open shells, but new "
                    "tabs there will show an error and use your default git identity.",
                ):
                    files.delete_profile(name)
            elif key in ENTER and is_none_row:
                create_space("", {})
                return
            elif key in ENTER and name:
                create_space(name, profiles[name])
                return
        except (ProfileError, OSError) as e:
            error = str(e)


def run(create_space, start_with_setup=False):
    def main(screen):
        curses.use_default_colors()
        curses.curs_set(0)
        view = View(screen)
        first_run = setup_missing() and not skipped_marker().exists()
        if (start_with_setup or first_run) and not setup(view):
            return
        pick(view, create_space)

    os.environ.setdefault("ESCDELAY", "25")
    curses.wrapper(main)
