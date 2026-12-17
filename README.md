# herdr-profiles

A [Herdr](https://herdr.dev) plugin that opens spaces with a named profile: a git
identity, an SSH key, and any environment variables you want. Every tab, split,
and restored pane in the space uses the same profile.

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

## Use

Press the shortcut, choose a profile, and press enter.

| Key | Does |
| --- | --- |
| `enter` | Open a space with the selected profile |
| `n` | Create a profile |
| `c` | Change the selected profile |
| `d` | Delete the selected profile |
| `e` | Edit `profiles.toml` in your editor |
| `s` | Open setup |

To check a space, run `echo $HERDR_PROFILE` and `git config user.email` in it.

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
- Spaces opened any other way have no profile. That includes worktrees created
  from a space that has one.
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
