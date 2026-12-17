# herdr-profiles

A [Herdr](https://herdr.dev) plugin that opens spaces with a named profile: a git
identity, an SSH key, and any environment variables you want. Every tab, split,
and restored pane in the space uses the same profile. It works in Herdr in the
terminal and in the Herdr App, with the same profiles.

Needs Herdr 0.9.5+, Python 3.11+, git 2.31+, and bash or zsh, on Linux or macOS.

## Install

Run these inside Herdr:

```bash
herdr plugin install john-nhoj/herdr-profiles
herdr plugin action invoke john-nhoj.profiles.new-space
```

The second command opens a window that sets up the rest. It shows each change
and asks before making it:

- **A shortcut** in Herdr's `config.toml`. It suggests `prefix+a`.
- **A shell hook** in your `~/.bashrc` or `~/.zshrc`. Herdr gives a space's
  variables only to its first shell; the hook loads them in the others. Without
  it, new tabs and splits use your default git identity.

It saves a backup of each file it changes.

## Herdr App

The app has its own extension format, so the plugin comes with a mod for it. Add
it on the computer that runs the app:

- **With the plugin installed there:** open the picker in terminal Herdr, then
  press `s` and `a`.
- **Without it:**

  ```bash
  git clone https://github.com/john-nhoj/herdr-profiles.git
  python3 herdr-profiles/herdr_profiles.py install-app
  ```

Then open the command palette in the app and choose **New space with profile**.
The first time, it offers to add the shell hook.

Profiles belong to the machine whose terminals use them. For a space on another
machine, choose that machine at the top of the window: it needs Python 3.11+ and
its own SSH keys, but nothing has to be installed there first.

For a shortcut, add one to `global` in `~/.config/herdr-app/keys.json`:

```json
"ctrl-shift-a": "mod.open:profiles"
```

To remove the mod, delete `~/.config/herdr-app/mods/profiles`.

## Use

Press the shortcut, choose a profile, and press enter.

| Key | Does |
| --- | --- |
| `enter` | Open a space with the selected profile |
| `n` | Create a profile |
| `c` | Change the selected profile |
| `d` | Delete the selected profile |
| `m` | Make the selected profile the default, or stop using it as the default |
| `e` | Edit `profiles.toml` in your editor |
| `s` | Open setup |

To check a space, run `echo $HERDR_PROFILE` and `git config user.email` in it.

## Default profile

Press `m` on a profile (in the Herdr App, click **Make default**) and every space
opened after that uses it, however you open it: Herdr's own shortcut or the app.
[Worktrees](#worktrees) use their repository's profile first.

- Choosing a profile in the picker still overrides the default. To open a space
  without any, choose **No profile**.
- A space keeps the profile it started with, even if you change the default later.
- Spaces already open when you first set a default stay without a profile.
- Each machine has its own default.

It's the `default = "work"` line at the top of `profiles.toml`.

## Worktrees

A worktree you create or open gets the profile of the space that has its
repository open, or no profile if that space has none.

- If several spaces have the repository open, those on its main checkout count
  first, then those on its other worktrees. If they use different profiles, the
  worktree gets the default.
- If no open space is in the repository, it gets the default too.

## Profiles file

The form covers git identity, SSH key, and folder. For other environment
variables, or to rename a profile, press `e`:

```toml
[profiles.work]
description = "Work GitHub"
cwd = "~/work"                        # starting directory

[profiles.work.git]
name = "Your Name"
email = "you@work.example"
ssh_key = "~/.ssh/id_ed25519_work"

[profiles.work.env]
GH_CONFIG_DIR = "~/.config/gh-work"   # separate `gh` login
```

- Everything is optional. Whatever you leave out keeps its usual value.
- `git.name` and `git.email` override both `~/.gitconfig` and the repository's config.
- `git.ssh_key` is the only key git offers, so GitHub sees the right account. It
  applies to SSH remotes (`git@github.com:...`), not HTTPS ones.
- `env` values must be strings. A leading `~/` is expanded.

`gh` keeps its login separately from git. With `GH_CONFIG_DIR` set as above, run
`gh auth login` once inside a space that uses the profile.

To show the profile in Herdr's sidebar, add the `$profile` token to `config.toml`:

```toml
[ui.sidebar.spaces]
rows = [["state_icon", "workspace"], ["branch", "git_status", "$profile"]]
```

## Good to know

- Changes to a profile apply to new shells, not to ones already open.
- Without a default, only spaces opened from the picker, and worktrees of their
  repositories, have a profile.
- In the Herdr App, helpers that an agent starts with `hc run` don't get the
  profile. Herdr starts those outside the agent's environment.
- `profiles.toml` is plain text. The plugin creates it readable only by you.

## Update and uninstall

```bash
herdr plugin update john-nhoj.profiles
```

Before uninstalling, press `s` and then `u` to remove the shortcut and the hook:

```bash
herdr plugin uninstall john-nhoj.profiles
```

## Manual setup

To make the changes yourself, skip the setup window and add this to `config.toml`:

```toml
[[keys.command]]
key = "prefix+a"
type = "plugin_action"
command = "john-nhoj.profiles.new-space"
description = "new space with profile"
```

Run `herdr server reload-config`, then add this to the end of `~/.bashrc` or `~/.zshrc`:

```bash
if [ -f ~/.config/herdr/plugins/config/john-nhoj.profiles/hook.sh ]; then
  . ~/.config/herdr/plugins/config/john-nhoj.profiles/hook.sh
fi
```

## Development

Link a clone, so your edits take effect without reinstalling:

```bash
git clone git@github.com:john-nhoj/herdr-profiles.git
herdr plugin link ./herdr-profiles
python3 -m unittest discover tests
```

If something fails, look at `herdr plugin log list --plugin john-nhoj.profiles`.

## License

[MIT](LICENSE)
