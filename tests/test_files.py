import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import files
import install
from core import ProfileError, config_file, load_profiles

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


if __name__ == "__main__":
    unittest.main()
