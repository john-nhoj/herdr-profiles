import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core
import files
import install
from core import (
    ProfileError,
    config_file,
    default_profile,
    load_config,
    load_profiles,
    pin_profile,
    write_record,
)

SAMPLE = """\
# my profiles

[profiles.personal]  # home
description = "Personal"

# work things
[profiles.work]
description = 'Work'
cwd = "~"

[profiles.work.git]
name = "Me" # keep?
email = "me@work"

[profiles.work.env]
TOKEN = '''
[profiles.fake]
'''

# trailing note
[profiles."a b"]
"""


class Base(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        config = self.home / ".config/herdr/plugins/config/john-nhoj.profiles"
        config.mkdir(parents=True)
        env = {
            "HOME": str(self.home),
            "SHELL": "/bin/bash",
            "HERDR_PLUGIN_CONFIG_DIR": str(config),
            "HERDR_PLUGIN_STATE_DIR": str(self.home / "state"),
            "PATH": os.environ["PATH"],
        }
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)


class Profiles(Base):
    def test_create_in_missing_file(self):
        files.save_profile("new one", {"description": "", "git.email": 'q"\\é'})
        self.assertEqual(load_profiles(), {"new one": {"git": {"email": 'q"\\é'}}})
        self.assertEqual(config_file().stat().st_mode & 0o777, 0o600)

    def test_create_with_only_a_name(self):
        files.save_profile("x", {"description": "", "git.email": ""})
        self.assertEqual(load_profiles(), {"x": {}})

    def test_change_keeps_everything_else(self):
        config_file().write_text(SAMPLE)
        files.save_profile(
            "work", {"description": "Job", "cwd": "", "git.email": "b@c", "git.ssh_key": "~/k"}
        )
        work = load_profiles()["work"]
        self.assertEqual(work["description"], "Job")
        self.assertNotIn("cwd", work)
        self.assertEqual(work["git"], {"name": "Me", "email": "b@c", "ssh_key": "~/k"})
        self.assertEqual(work["env"], {"TOKEN": "[profiles.fake]\n"})
        for comment in ("# my profiles", "# home", "# work things", "# trailing note"):
            self.assertIn(comment, config_file().read_text())

    def test_add_git_to_a_profile_without_it(self):
        config_file().write_text(SAMPLE)
        files.save_profile("personal", {"description": "Personal", "git.name": "N"})
        self.assertEqual(
            load_profiles()["personal"], {"description": "Personal", "git": {"name": "N"}}
        )

    def test_delete(self):
        config_file().write_text(SAMPLE.replace("[profiles.fake]", "plain"))
        files.delete_profile("work")
        self.assertEqual(list(load_profiles()), ["personal", "a b"])
        self.assertIn("# trailing note", config_file().read_text())

    def test_refuses_layouts_it_cannot_edit(self):
        for source in (
            '[profiles]\nwork = { description = "x" }\n',
            '[profiles.work]\ndescription = """\nx"""\n',
            '[profiles.work]\ngit.email = "a"\n',
        ):
            config_file().write_text(source)
            with self.assertRaises(ProfileError):
                files.save_profile("work", {"description": "y", "git.email": "b"})
            self.assertEqual(config_file().read_text(), source)


class Default(Base):
    def default(self):
        return default_profile(load_config())

    def test_set_change_and_remove(self):
        config_file().write_text(SAMPLE)
        for name in ("work", "a b"):
            files.save_default(name)
            self.assertEqual(self.default(), name)
        files.save_default(None)
        self.assertEqual(config_file().read_text().strip(), SAMPLE.strip())

    def test_survives_other_edits_and_goes_with_its_profile(self):
        config_file().write_text(SAMPLE.replace("[profiles.fake]", "plain"))
        files.save_default("work")
        files.save_profile("personal", {"description": "P"})
        files.delete_profile("personal")
        self.assertEqual(self.default(), "work")
        files.delete_profile("work")
        self.assertIsNone(self.default())

    def test_unknown_profile(self):
        with self.assertRaises(ProfileError):
            files.save_default("nope")
        config_file().write_text('default = "nope"\n[profiles.a]\n')
        with self.assertRaises(ProfileError):
            self.default()

    def test_a_space_keeps_the_default_it_started_with(self):
        config_file().write_text("[profiles.a]\n[profiles.b]\n")
        early, late, none = (self.home / "spaces" / n for n in ("1", "2", "3"))
        self.assertIsNone(pin_profile(early))
        self.assertFalse(early.exists())
        write_record(none, "")
        files.save_default("a")
        self.assertEqual(pin_profile(early), "a")
        files.save_default("b")
        self.assertEqual(pin_profile(early), "a")
        self.assertEqual(pin_profile(late), "b")
        self.assertEqual(pin_profile(none), "")


class Worktrees(Base):
    def setUp(self):
        super().setUp()
        config_file().write_text('default = "other"\n[profiles.work]\n[profiles.other]\n')
        self.repo, self.tree, self.tree2 = (self.home / n for n in ("repo", "tree", "tree2"))
        identity = ("-c", "user.name=t", "-c", "user.email=t@t")
        self.git("init", "-q", str(self.repo))
        self.git("-C", str(self.repo), *identity, "commit", "-q", "--allow-empty", "-m", "x")
        for tree in (self.tree, self.tree2):
            self.git("-C", str(self.repo), "worktree", "add", "-q", str(tree))
        self.terminals = []
        patch = mock.patch.object(core, "app_terminals", lambda: iter(self.terminals))
        patch.start()
        self.addCleanup(patch.stop)

    def git(self, *args):
        subprocess.run(["git", *args], check=True, capture_output=True)

    def space(self, name, folder, profile=None):
        record = self.home / "spaces" / name
        if profile is not None:
            write_record(record, profile)
        self.terminals.append((record, str(folder)))
        return record

    def opened(self, folder):
        return pin_profile(self.space("new", folder), str(folder))

    def test_takes_the_profile_of_its_repository(self):
        self.space("1", self.repo, "work")
        self.assertEqual(self.opened(self.tree), "work")
        self.assertEqual((self.home / "spaces/new").read_text(), "work")

    def test_no_profile_is_taken_over_too(self):
        self.space("1", self.repo, "")
        self.assertEqual(self.opened(self.tree), "")

    def test_main_checkout_comes_before_other_worktrees(self):
        self.space("1", self.tree2, "other")
        self.space("2", self.repo, "work")
        self.assertEqual(self.opened(self.tree), "work")

    def test_another_worktree_will_do(self):
        self.space("1", self.tree2, "work")
        self.assertEqual(self.opened(self.tree), "work")

    def test_default_when_spaces_disagree_or_there_are_none(self):
        self.assertEqual(self.opened(self.tree), "other")
        (self.home / "spaces/new").unlink()
        self.space("1", self.repo, "work")
        self.space("2", self.repo, "")
        self.assertEqual(self.opened(self.tree), "other")

    def test_only_worktrees_look_at_other_spaces(self):
        self.space("1", self.repo, "work")
        self.assertEqual(self.opened(self.repo), "other")

    def test_new_tab_does_not_switch_a_space_without_a_profile(self):
        files.save_default(None)
        self.space("1", self.repo, "work")
        self.space("new", self.home)
        self.assertIsNone(self.opened(self.tree))

    def test_the_first_shell_decides(self):
        files.save_default(None)
        self.assertEqual(self.opened(self.tree), "")
        self.space("1", self.repo, "work")
        self.assertEqual(pin_profile(self.home / "spaces/new", str(self.tree)), "")


class Blocks(Base):
    def test_round_trip(self):
        for source in ("", "a\n", "a\n\nb\n"):
            self.assertEqual(files.BLOCK.sub("", files.with_block(source, "x")), source)

    def test_adding_twice_keeps_one(self):
        once = files.with_block("a\n", "x")
        self.assertEqual(files.with_block(once, "x"), once)

    def test_symlink_and_mode_survive(self):
        real, link = self.home / "dotfiles", self.home / ".bashrc"
        real.write_text("a\n")
        real.chmod(0o640)
        link.symlink_to(real)
        install.add_hook()
        self.assertTrue(link.is_symlink())
        self.assertTrue(install.hook_installed())
        self.assertEqual(real.stat().st_mode & 0o777, 0o640)
        files.remove_block(link)
        self.assertEqual(real.read_text(), "a\n")


class Setup(Base):
    def test_rc_file(self):
        self.assertEqual(install.rc_file(), self.home / ".bashrc")
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(install.rc_file(), self.home / ".bash_profile")
            (self.home / ".profile").touch()
            self.assertEqual(install.rc_file(), self.home / ".profile")
        with mock.patch.dict(os.environ, SHELL="/bin/zsh"):
            self.assertEqual(install.rc_file(), self.home / ".zshrc")
        with mock.patch.dict(os.environ, SHELL="/usr/bin/fish"):
            self.assertIsNone(install.rc_file())

    def test_inline_command_list_is_left_alone(self):
        path = install.herdr_config()
        source = '[keys]\ncommand = [{ key = "prefix+t", type = "shell", command = "x" }]\n'
        path.write_text(source)
        result = mock.Mock(stdout="", stderr="", returncode=0)
        with mock.patch.object(install, "herdr", return_value=result):
            with self.assertRaises(ProfileError):
                install.add_shortcut("prefix+a")
            with self.assertRaisesRegex(ProfileError, "already used"):
                install.add_shortcut("Prefix+T")
        self.assertEqual(path.read_text(), source)

    def test_shortcut_is_valid_toml(self):
        entry = tomllib.loads(install.shortcut_lines("prefix+a"))["keys"]["command"][0]
        self.assertEqual(entry["command"], install.ACTION)

    def test_newer_hook_is_kept(self):
        path = Path(os.environ["HERDR_PLUGIN_CONFIG_DIR"]) / "hook.sh"
        path.write_text(f"# Hook version {install.HOOK_VERSION + 1}\n")
        install.write_hook()
        self.assertEqual(len(path.read_text().splitlines()), 1)
        path.write_text("# from 0.2.0\n")
        install.write_hook()
        self.assertIn("Hook version", path.read_text())


class AppMod(Base):
    def test_add_and_refresh(self):
        install.refresh_app_mod()
        self.assertFalse(install.mod_dir().exists())
        install.add_app_mod()
        for name in (*install.BACKEND, "main.js", "mod.json"):
            self.assertTrue((install.mod_dir() / name).is_file(), name)
        (install.mod_dir() / "main.js").write_text("old")
        install.refresh_app_mod()
        self.assertNotEqual((install.mod_dir() / "main.js").read_text(), "old")

    def test_other_mod_with_the_name_is_left_alone(self):
        install.mod_dir().mkdir(parents=True)
        (install.mod_dir() / "main.js").write_text("theirs")
        with self.assertRaises(ProfileError):
            install.add_app_mod()
        self.assertEqual((install.mod_dir() / "main.js").read_text(), "theirs")


if __name__ == "__main__":
    unittest.main()
