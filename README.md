# herdr-profiles

A [Herdr](https://herdr.dev) plugin that opens spaces with a named profile: a git
identity, an SSH key, and any environment variables you want. Every tab, split,
and restored pane in the space uses the same profile.

Needs Herdr 0.9.5+, Python 3.11+, git 2.31+, and bash or zsh, on Linux or macOS.

## Setup

1. Install the plugin from GitHub:

   ```bash
   herdr plugin install john-nhoj/herdr-profiles
   ```

   Or, to work on the plugin itself, link a local clone. Your edits then take
   effect without reinstalling:

   ```bash
   git clone git@github.com:john-nhoj/herdr-profiles.git
   herdr plugin link ./herdr-profiles
   ```

   While this repository is private, `herdr plugin install` needs git access to
   it. Herdr clones over HTTPS, so if you use SSH keys with GitHub, tell git to
   use SSH instead:

   ```bash
   git config --global url."git@github.com:".insteadOf "https://github.com/"
   ```

   That setting applies to every GitHub HTTPS URL git uses on the machine.

2. Add a key to `~/.config/herdr/config.toml`, then run `herdr server reload-config`:

   ```toml
   [[keys.command]]
   key = "prefix+a"
   type = "plugin_action"
   command = "john-nhoj.profiles.new-space"
   description = "new space with profile"
   ```

3. Add this to the end of `~/.bashrc` or `~/.zshrc`:

   ```bash
   [ -f ~/.config/herdr/plugins/config/john-nhoj.profiles/hook.sh ] &&
     . ~/.config/herdr/plugins/config/john-nhoj.profiles/hook.sh
   ```

   Don't skip this. Herdr gives a space's variables only to its first shell;
   the hook loads them in the others. The plugin writes `hook.sh` the first
   time you open the picker.

## Use

Press the key, choose a profile, and press enter. Press `e` in the picker to edit
`profiles.toml`:

```toml
[profiles.personal]
description = "Personal GitHub"

[profiles.personal.git]
name = "Your Name"
email = "you@example.com"
ssh_key = "~/.ssh/id_ed25519"

[profiles.work]
description = "Work GitHub"
cwd = "~/work"                        # optional starting directory

[profiles.work.git]
name = "Your Name"
email = "you@work.example"
ssh_key = "~/.ssh/id_ed25519_work"

[profiles.work.env]
GH_CONFIG_DIR = "~/.config/gh-work"   # separate `gh` login
```

- `git.name` and `git.email` override both `~/.gitconfig` and the repository's config.
- `git.ssh_key` is the only key git offers, so GitHub sees the right account.
- `env` values must be strings. A leading `~/` is expanded.
- `HERDR_PROFILE` holds the profile name, for use in a shell prompt.

`gh` keeps its login separately from git. With `GH_CONFIG_DIR` set as above, run
`gh auth login` once inside a space that uses the profile.

To show the profile in the sidebar, add the `$profile` token:

```toml
[ui.sidebar.spaces]
rows = [["state_icon", "workspace"], ["branch", "git_status", "$profile"]]
```

## Good to know

- Edits to a profile apply to new shells, not to ones already open.
- Spaces opened any other way have no profile. That includes worktrees created
  from a space that has one.
- Values in `profiles.toml` are stored as plain text. The picker creates the file
  readable only by you.

## Updating

```bash
herdr plugin update john-nhoj.profiles   # installed from GitHub
git pull                                 # linked clone
```

## Troubleshooting

```bash
herdr plugin log list --plugin john-nhoj.profiles
```
