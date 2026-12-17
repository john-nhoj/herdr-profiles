// Opens a space with a profile: a git identity, SSH key and environment.
// Profiles live on the machine whose terminals use them, so the Python backend
// is sent to that machine and run there.

import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import {
  run, exec, props, closeOverlay, theme, spaces, machines, panes, appHome, readTextFile, checking,
} from "herdr";

const BACKEND = ["core.py", "files.py", "install.py", "spaces.py", "app.py"];

// Writes the backend beside the plugin's state, then runs it.
const LOADER = `
import json, os, runpy, sys
if sys.version_info < (3, 11):
    print(json.dumps({"error": "This needs Python 3.11 or newer; python3 here is %d.%d." % sys.version_info[:2]}))
    sys.exit()
base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
folder = os.path.join(base, "herdr", "plugins", "john-nhoj.profiles", "app-backend")
os.makedirs(folder, exist_ok=True)
for name, source in json.loads(sys.argv[1]).items():
    path = os.path.join(folder, name)
    try:
        with open(path) as f:
            same = f.read() == source
    except OSError:
        same = False
    if not same:
        with open(path + ".new", "w") as f:
            f.write(source)
        os.replace(path + ".new", path)
sys.path.insert(0, folder)
sys.argv = [os.path.join(folder, "app.py")] + sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
`;

const FIELDS = [
  ["name", "Profile", "required"],
  ["description", "Description", "optional"],
  ["git.name", "Git name", "from your git config"],
  ["git.email", "Git email", "from your git config"],
  ["git.ssh_key", "SSH key", "ssh default"],
  ["cwd", "Folder", "same as the current space"],
];

async function backend(machine, ...args) {
  const sources = {};
  for (const name of BACKEND) {
    sources[name] = await readTextFile(`${appHome()}/mods/profiles/${name}`);
    if (sources[name] === null) throw new Error(`${name} is missing from this mod's folder.`);
  }
  const r = await exec("python3", ["-c", LOADER, JSON.stringify(sources), ...args], { on: machine });
  let result = null;
  try { result = JSON.parse(r.stdout); } catch {}
  if (!result) throw new Error(r.stderr.trim().split("\n").pop() || `python3 exited with code ${r.code}.`);
  if (result.error) throw new Error(result.error);
  return result;
}

export default class Profiles extends View {
  init(_props, cx) {
    this.machine = spaces().find((s) => s.active)?.machine ?? null;
    this.screen = "list";
    this.at = 0;
    this.handle = cx.focus_handle();
    this.handle.focus();
    // A new space shows up once the app has noticed its terminal.
    cx.timer.every(150, (cx) => this.showOpened(cx));
    if (!checking()) this.load(cx);
  }

  // --- Work on the machine

  ask(cx, args, then) {
    if (this.busy) return;
    this.busy = true;
    this.error = null;
    const machine = this.machine;
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const result = await backend(machine, ...args);
        this.busy = false;
        then(result, cx);
      } catch (e) {
        this.busy = false;
        this.error = String(e?.message ?? e);
      }
      cx.notify();
    });
  }

  load(cx) {
    this.data = null;
    this.ask(cx, ["status"], (data) => { this.data = data; this.error = data.warning; });
  }

  // Runs `action` once the shell hook is there, asking to add it first.
  withHook(action, cx) {
    if (this.data.hook.installed) return action(cx);
    this.screen = "hook";
    this.wanted = action;
    cx.notify();
  }

  // The profiles, then a way to open a space without the default.
  choices() {
    const profiles = this.data?.profiles ?? [];
    return this.data?.default ? [...profiles, { name: "" }] : profiles;
  }

  open(profile, cx) {
    if (!profile || this.opening) return;
    this.withHook((cx) => this.start(profile, cx), cx);
  }

  toggleDefault(profile, cx) {
    const name = profile.name === this.data.default ? "" : profile.name;
    this.withHook((cx) => this.ask(cx, ["default", name], (data) => { this.data = data; }), cx);
  }

  start(profile, cx) {
    const here = spaces().find((s) => s.active);
    const focused = panes().find((p) => p.focused);
    const folder = (here?.machine ?? null) === this.machine ? (focused?.cwd ?? "") : "";
    const machine = this.machine;
    this.ask(cx, ["open", profile.name, folder], ({ space }) => {
      this.opening = { id: machine ? `${machine}/${space}` : space, until: Date.now() + 8000 };
    });
  }

  showOpened(cx) {
    if (!this.opening) return;
    if (spaces().some((s) => s.id === this.opening.id)) {
      run("space.select", { id: this.opening.id });
      this.opening = null;
      closeOverlay(props().overlay);
    } else if (Date.now() > this.opening.until) {
      this.opening = null;
      this.error = "The space was started, but the app hasn't shown it yet. Look for it in the sidebar.";
      cx.notify();
    }
  }

  addHook(cx) {
    this.ask(cx, ["add-hook"], (data, cx) => {
      this.data = data;
      this.screen = "list";
      const wanted = this.wanted;
      this.wanted = null;
      if (wanted) wanted(cx);
    });
  }

  // --- The form

  edit(profile, cx) {
    this.releaseInputs();
    this.editing = profile;
    this.screen = "form";
    this.error = null;
    this.inputs = {};
    for (const [key, , hint] of FIELDS) {
      const input = InputState.new({ value: profile?.[key] ?? "", placeholder: hint });
      input.on("submit", (_e, cx) => this.save(cx));
      input.on("focus", () => { this.field = key; });
      this.inputs[key] = input;
    }
    const first = profile ? "description" : "name";
    this.field = first;
    this.inputs[first].focus();
    cx.timer.after(100, () => this.inputs?.[this.field]?.focus());
    cx.notify();
  }

  releaseInputs() {
    for (const input of Object.values(this.inputs ?? {})) input.release();
    this.inputs = null;
  }

  // Moves to the next field, or the previous one, and wraps around.
  moveField(step) {
    const keys = FIELDS.map(([key]) => key).filter((key) => key !== "name" || !this.editing);
    this.field = keys[(keys.indexOf(this.field) + step + keys.length) % keys.length];
    this.inputs[this.field].focus();
  }

  nextKey(cx) {
    const options = ["", ...this.data.ssh_keys];
    const input = this.inputs["git.ssh_key"];
    input.set_value(options[(options.indexOf(input.value()) + 1) % options.length]);
    cx.notify();
  }

  save(cx) {
    const values = {};
    for (const [key] of FIELDS) if (key !== "name") values[key] = this.inputs[key].value();
    const name = this.editing ? this.editing.name : this.inputs.name.value();
    this.ask(cx, ["save", JSON.stringify({ name, values, is_new: !this.editing })], (data, cx) => {
      this.data = data;
      this.at = Math.max(0, data.profiles.findIndex((p) => p.name === name.trim()));
      this.back(cx);
    });
  }

  remove(cx) {
    this.ask(cx, ["delete", this.editing.name], (data, cx) => {
      this.data = data;
      this.at = 0;
      this.back(cx);
    });
  }

  back(cx) {
    this.releaseInputs();
    this.screen = "list";
    this.error = null;
    this.wanted = null;
    this.handle.focus();
    cx.notify();
  }

  key(e, cx) {
    if (e.key === "escape") {
      if (this.screen === "delete") this.screen = "form";
      else if (this.screen === "list") closeOverlay(props().overlay);
      else this.back(cx);
    } else if (this.screen === "list" && this.data) {
      const n = this.choices().length;
      if (e.key === "down" && n) this.at = (this.at + 1) % n;
      else if (e.key === "up" && n) this.at = (this.at + n - 1) % n;
      else if (e.key === "enter") this.open(this.choices()[this.at], cx);
      else return;
    } else if (this.screen === "form" && e.key === "tab") {
      const { control, alt, platform } = e.modifiers;
      if (control || alt || platform) return;
      this.moveField(e.modifiers.shift ? -1 : 1);
    } else if (this.screen === "hook" && e.key === "enter") {
      this.addHook(cx);
    } else return;
    cx.stop_propagation();
    cx.notify();
  }

  // --- Drawing

  button(id, text, action, primary = false) {
    const t = theme();
    return h_flex().id(id).h(32).px(14).items_center().flex_none().rounded(8)
      .border_1().border_color(primary ? t.solid : t.input).bg(primary ? t.solid : t.raised)
      .text_color(primary ? t.solid_foreground : t.foreground).text_size(12.5).font_medium()
      .cursor_pointer().hover((s) => s.opacity(0.88))
      .on_click((_e, cx) => action(cx)).child(text);
  }

  note(text) {
    return div().text_size(12.5).text_color(theme().muted).child(text);
  }

  machineRow() {
    const t = theme();
    const ready = machines().filter((m) => m.layout === "ready");
    if (ready.length < 2) return [];
    return [h_flex().gap(6).flex_wrap().children(ready.map((m) => {
      const on = m.name === this.machine;
      return div().id(`machine-${m.name ?? ""}`).px(10).py(4).rounded(7).text_size(12).cursor_pointer()
        .bg(on ? t.selected : t.raised).text_color(on ? t.foreground : t.muted)
        .on_click((_e, cx) => {
          if (on || this.busy || this.opening) return;
          this.machine = m.name;
          this.at = 0;
          this.load(cx);
        })
        .child(m.name ?? "This computer");
    }))];
  }

  list() {
    const t = theme();
    const profiles = this.choices();
    const link = (id, text, i, action) => div().id(id).px(8).py(4).rounded(6).text_size(11.5).text_color(t.muted)
      .hover((s) => s.bg(t.raised).text_color(t.foreground))
      .on_click((_e, cx) => { cx.stop_propagation(); this.at = i; action(cx); }).child(text);
    const rows = profiles.map((p, i) => h_flex().id(`profile-${i}`).px(10).py(8).gap(10).rounded(8)
      .items_center().flex_none().cursor_pointer()
      .when(i === this.at, (el) => el.bg(t.selected)).hover((s) => s.bg(t.hover))
      .on_click((_e, cx) => { this.at = i; this.open(p, cx); })
      .child(v_flex().flex_1().min_w(0)
        .child(h_flex().gap(8).items_center()
          .child(div().font_medium().truncate().child(p.name || "No profile"))
          .when(Boolean(p.name) && p.name === this.data.default, (el) => el.child(
            div().px(6).rounded(5).bg(t.raised).text_size(10.5).text_color(t.muted).child("Default"))))
        .child(div().text_size(11.5).text_color(t.dim).truncate()
          .child(p.name ? [p.description, p["git.email"]].filter(Boolean).join(" · ") || "No git identity set"
            : "Leaves the default out of this space")))
      .when(Boolean(p.name), (el) => el
        .child(link(`default-${i}`, p.name === this.data.default ? "Remove default" : "Make default", i,
          (cx) => this.toggleDefault(p, cx)))
        .child(link(`change-${i}`, "Change", i, (cx) => this.edit(p, cx)))));
    const state = this.opening ? "Opening…" : !this.data && !this.error ? "Loading…"
      : this.data && !profiles.length ? "No profiles on this machine yet." : null;
    return [
      ...this.machineRow(),
      v_flex().id("profiles").flex_1().min_h(0).gap(2).overflow_y_scrollbar()
        .when(Boolean(state), (el) => el.child(this.note(state)))
        .when(!this.opening, (el) => el.children(rows)),
      h_flex().gap(8).items_center()
        .child(div().flex_1().min_w(0).text_size(11.5).text_color(t.dim).truncate().child(this.data?.file ?? ""))
        .when(Boolean(this.data), (el) => el.child(this.button("new", "New profile", (cx) => this.edit(null, cx)))),
    ];
  }

  form() {
    const t = theme();
    const rows = FIELDS.map(([key, label]) => {
      const locked = key === "name" && this.editing;
      return h_flex().gap(10).items_center()
        .child(div().w(84).flex_none().text_size(12).text_color(t.muted).child(label))
        .child(locked ? div().flex_1().child(this.editing.name)
          : Input.new(this.inputs[key]).flex_1().h(32).px(10).rounded(8).border_1()
            .border_color(t.input).bg(t.background).text_size(12.5).text_color(t.foreground))
        .when(key === "git.ssh_key" && this.data.ssh_keys.length > 0,
          (el) => el.child(this.button("next-key", "Next key", (cx) => this.nextKey(cx))));
    });
    return [
      v_flex().flex_1().gap(9).children(rows),
      h_flex().gap(8)
        .when(Boolean(this.editing), (el) => el.child(
          this.button("delete", "Delete…", (cx) => { this.screen = "delete"; this.handle.focus(); cx.notify(); })))
        .child(div().flex_1())
        .child(this.button("cancel", "Cancel", (cx) => this.back(cx)))
        .child(this.button("save", "Save", (cx) => this.save(cx), true)),
    ];
  }

  deleting() {
    return [
      v_flex().flex_1().gap(8)
        .child(this.note(`Delete ${this.editing.name}?`))
        .child(this.note("Open shells keep it. New tabs in spaces that use it will show an error and use your default git identity.")),
      h_flex().gap(8).justify_end()
        .child(this.button("keep", "Cancel", (cx) => { this.screen = "form"; cx.notify(); }))
        .child(this.button("really", "Delete", (cx) => this.remove(cx), true)),
    ];
  }

  hook() {
    const t = theme();
    const { file, lines } = this.data.hook;
    if (!file) return [this.note("Only bash and zsh are supported, and the shell on this machine is neither.")];
    return [
      v_flex().flex_1().gap(10)
        .child(this.note("Each new terminal has to load its space's profile. That takes one line in your shell's startup file. Without it, terminals would use your default git identity."))
        .child(this.note(`This will be added to ${file}${this.machine ? ` on ${this.machine}` : ""}:`))
        .child(div().p(10).rounded(8).bg(t.background).text_size(11.5).text_color(t.dim).child(lines)),
      h_flex().gap(8).justify_end()
        .child(this.button("hook-cancel", "Cancel", (cx) => this.back(cx)))
        .child(this.button("hook-add", "Add it", (cx) => this.addHook(cx), true)),
    ];
  }

  render() {
    const t = theme();
    const [title, body] = {
      list: ["New space with profile", () => this.list()],
      form: [this.editing ? "Change profile" : "New profile", () => this.form()],
      delete: ["Delete profile", () => this.deleting()],
      hook: ["Set up your shell", () => this.hook()],
    }[this.screen];
    return v_flex().id("profiles-root").track_focus(this.handle).on_key_down((e, cx) => this.key(e, cx))
      .size_full().min_h(0).p(18).gap(12).bg(t.popover).text_color(t.foreground).text_size(13)
      .child(h_flex().items_center()
        .child(div().flex_1().text_size(15).font_semibold().child(title))
        .child(div().text_size(11).text_color(t.dim).child(this.busy ? "Working…" : "Esc")))
      .children(body())
      .when(Boolean(this.error), (el) => el.child(
        div().p(8).rounded(8).bg(t.raised).text_size(12).text_color(t.blocked).child(this.error)));
  }

  async close() {
    this.releaseInputs();
  }
}
