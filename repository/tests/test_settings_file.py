"""Windowless checks of saving and loading the wizard's settings; only temporary files are written."""
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sysprep import wizard
from sysprep.config import SysprepConfig, valid_computer_name
from sysprep.settings_file import FLAGS, describe_settings, load_settings, location_note, save_settings

SECRET = "JYtest-7391"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def regional():
    choices = {"time_zone": [("China Standard Time", "北京"), ("UTC", "UTC")]}
    choices.update({name: [("zh-CN", "中文"), ("en-US", "英语")] for name in ("input_locale", "system_locale", "ui_language", "user_locale")})
    return {"defaults": {}, "choices": choices, "warnings": []}


def windows(family="Windows 11", build="26200", server=False, new=True):
    return SimpleNamespace(family=family, build=build, is_server=server, interface_title="JY Sysprep test", regional_settings=regional(),
                           supports_wireless_oobe=new and not server, supports_online_accounts=new and not server,
                           supports_local_account_screen=new and server)


class SettingsFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / "方案.json"
        self.picture = self.folder / "pictures" / "wall.png"
        self.picture.parent.mkdir()
        self.picture.write_bytes(PNG)
        self.full = SysprepConfig(test_only=True, mode="oobe", completion_action="reboot", computer_name="JY-PC", time_zone="UTC",
                                  input_locale="en-US", system_locale="en-US", ui_language="en-US", user_locale="en-US", hide_eula=False,
                                  hide_wireless=False, hide_online_accounts=False, copy_profile=False, disable_spotlight=False,
                                  wallpaper_path=str(self.picture), setup_background_path=str(self.picture), protect_your_pc=1,
                                  owner="杰克姚", organization="组织 & <测试>", admin_username="JYtest", admin_password=SECRET,
                                  auto_logon=True, auto_logon_count=3)

    def changed(self, **values):
        data = json.loads(self.file.read_text(encoding="utf-8"))
        images = values.pop("images", None)
        data["settings"].update(values)
        if images is not None:
            data["images"].update(images)
        self.file.write_text(json.dumps(data), encoding="utf-8")

    def test_everything_but_password_and_test_mode_comes_back(self):
        context = windows()
        self.assertEqual(save_settings(self.file, self.full, context), str(self.file))
        loaded, notes = load_settings(self.file, SysprepConfig(), context)
        expected = deepcopy(self.full)
        expected.admin_password, expected.test_only = None, False
        self.assertEqual(loaded, expected)
        self.assertEqual(len(notes), 1)
        self.assertIn("密码不在方案里", notes[0])
        self.assertEqual([p.name for p in self.folder.iterdir() if p.is_file()], ["方案.json"])      # no temporary file left

    def test_password_is_never_written(self):
        save_settings(self.file, self.full, windows())
        text = self.file.read_text(encoding="utf-8")
        self.assertNotIn(SECRET, text)
        self.assertNotIn("password", text.lower())
        self.assertNotIn("test_only", text)
        # A new field of the configuration must be placed on purpose, not end up here or get lost by accident.
        described = describe_settings(self.full, windows())
        known = set(described["settings"]) | set(described["images"]) | {"admin_password", "test_only", "hide_local_account_screen"}
        self.assertEqual(known, set(vars(self.full)))

    def test_password_typed_before_loading_is_dropped(self):
        save_settings(self.file, self.full, windows())
        loaded, _ = load_settings(self.file, deepcopy(self.full), windows())
        self.assertIsNone(loaded.admin_password)
        self.assertFalse(loaded.uses_local_account())

    def test_test_mode_of_the_current_run_stays(self):
        save_settings(self.file, self.full, windows())
        for current in (True, False):
            self.assertIs(load_settings(self.file, SysprepConfig(test_only=current), windows())[0].test_only, current)

    def test_another_windows_version(self):
        save_settings(self.file, self.full, windows())
        old = windows("Windows 7", "7601", new=False)
        old.regional_settings["choices"]["time_zone"] = [("China Standard Time", "北京")]
        loaded, notes = load_settings(self.file, SysprepConfig(), old)
        self.assertEqual((loaded.time_zone, loaded.input_locale), ("China Standard Time", "en-US"))
        self.assertTrue(loaded.hide_wireless and loaded.disable_spotlight)             # kept, not taken over
        text = "\n".join(notes)
        self.assertIn("时区（UTC）", text)
        self.assertIn("已忽略：隐藏无线网络设置页面、隐藏在线账户页面、禁用 Windows 聚焦", text)
        # Saved there, the file does not carry settings that system does not have.
        save_settings(self.file, loaded, old)
        self.assertNotIn("hide_wireless", self.file.read_text(encoding="utf-8"))
        self.assertIn("方案里没有这些设置，保持原样：隐藏无线网络设置页面", "\n".join(load_settings(self.file, SysprepConfig(), windows())[1]))
        self.assertNotIn("方案里没有", "\n".join(load_settings(self.file, SysprepConfig(), old)[1]))

    def test_server_page(self):
        server = windows("Windows Server 2025", "26100", server=True)
        save_settings(self.file, SysprepConfig(hide_local_account_screen=True), server)
        loaded, notes = load_settings(self.file, SysprepConfig(), server)
        self.assertTrue(loaded.hide_local_account_screen)
        self.assertEqual(notes, [])

    def test_images(self):
        context = windows()
        save_settings(self.file, self.full, context)
        beside = self.folder / "wall.png"
        self.picture.replace(beside)                                                   # carried along with the file
        loaded, notes = load_settings(self.file, SysprepConfig(), context)
        self.assertEqual((loaded.wallpaper_path, loaded.setup_background_path), (str(beside), str(beside)))
        self.assertIn("方案旁边的同名图片", "\n".join(notes))
        beside.write_bytes(PNG + b"1")
        loaded, notes = load_settings(self.file, self.full, context)
        self.assertEqual((loaded.wallpaper_path, loaded.setup_background_path), ("", ""))
        self.assertIn("内容和保存时不同", "\n".join(notes))
        beside.unlink()
        self.assertIn("找不到原来的图片", "\n".join(load_settings(self.file, self.full, context)[1]))

    def test_network_picture_is_not_opened(self):
        save_settings(self.file, self.full, windows())
        self.changed(images={"wallpaper_path": {"path": r"\\server.example\share\wall.png", "sha256": "0" * 64}, "setup_background_path": None})
        opened = []
        with patch("sysprep.settings_file.read_wallpaper", side_effect=lambda path: opened.append(str(path)) or (_ for _ in ()).throw(ValueError())):
            loaded, notes = load_settings(self.file, SysprepConfig(), windows())
        self.assertEqual(opened, [str(self.folder / "wall.png")])
        self.assertEqual(loaded.wallpaper_path, "")
        self.assertIn("网络路径", "\n".join(notes))

    def test_bad_values_reject_the_whole_file(self):
        current = SysprepConfig(owner="before")
        for values in ({"mode": "format"}, {"mode": 1}, {"protect_your_pc": True}, {"protect_your_pc": 2}, {"hide_eula": "false"}, {"hide_eula": 1},
                       {"computer_name": "bad name"}, {"computer_name": "12345"}, {"computer_name": ""}, {"auto_logon_count": 0},
                       {"auto_logon_count": True}, {"owner": "a\nb"}, {"owner": 5}, {"owner": "x" * 257}, {"admin_username": ""},
                       {"admin_username": "\x00"}, {"time_zone": None}, {"organization": "\ud800"}, {"images": {"wallpaper_path": "C:\\x.png"}},
                       {"images": {"wallpaper_path": {"path": 1, "sha256": "0"}}}):
            with self.subTest(values):
                save_settings(self.file, self.full, windows())
                self.changed(**values)
                with self.assertRaises(ValueError):
                    load_settings(self.file, current, windows())
                self.assertEqual(current, SysprepConfig(owner="before"))

    def test_files_that_are_not_settings(self):
        for raw in (b"", b"\xff\xfe\x00", b"[]", b"{}", b'{"format": "other"}', b"[" * 200000, b" " * (256 * 1024 + 1), PNG,
                    b'{"format": "JY Sysprep settings"}', b'{"format": "JY Sysprep settings", "version": 1}',
                    b'{"format": "JY Sysprep settings", "version": true, "settings": {}}'):
            self.file.write_bytes(raw)
            with self.assertRaises(ValueError):
                load_settings(self.file, SysprepConfig(), windows())
        self.file.write_text('{"format": "JY Sysprep settings", "version": 2, "settings": {}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "更新版本"):
            load_settings(self.file, SysprepConfig(), windows())
        with self.assertRaises(ValueError):
            load_settings(self.folder / "missing.json", SysprepConfig(), windows())

    def test_edited_with_notepad_and_partial(self):
        self.file.write_text('{"format": "JY Sysprep settings", "version": 1, "settings": {"owner": "JY", "extra": 1}}', encoding="utf-8-sig")
        loaded, notes = load_settings(self.file, SysprepConfig(computer_name="KEEP"), windows())
        self.assertEqual((loaded.owner, loaded.computer_name), ("JY", "KEEP"))
        self.assertIn("计算机名", "\n".join(notes))

    def test_saving_failures_keep_the_old_file(self):
        save_settings(self.file, SysprepConfig(owner="old"), windows())
        before = self.file.read_bytes()
        for broken in (SysprepConfig(owner="a\nb"), SysprepConfig(wallpaper_path=str(self.folder / "gone.png"))):
            with self.assertRaises(ValueError):
                save_settings(self.file, broken, windows())
        with patch("sysprep.settings_file.os.replace", side_effect=PermissionError("busy")), self.assertRaises(OSError):
            save_settings(self.file, SysprepConfig(owner="new"), windows())
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.is_file()], ["方案.json"])
        mine = self.folder / "方案.json.tmp"                                            # someone else's file with that name
        mine.write_text("mine", encoding="utf-8")
        save_settings(self.file, SysprepConfig(), windows())
        self.assertEqual(mine.read_text(encoding="utf-8"), "mine")
        self.assertTrue(save_settings(self.folder / "no-suffix", SysprepConfig(), windows()).endswith("no-suffix.json"))

    def test_where_the_file_is_kept(self):
        def note(path, copy=True):
            return location_note(path, SysprepConfig(copy_profile=copy), "C:", r"C:\Users\Administrator")
        self.assertEqual(note(r"E:\JY\a.json"), "")
        self.assertIn("每个新用户", note(r"C:\Users\Administrator\Desktop\a.json"))
        self.assertNotIn("每个新用户", note(r"C:\Users\Administrator\Desktop\a.json", copy=False))
        self.assertIn("系统盘", note(r"c:\JY\a.json"))

    def test_computer_names(self):
        self.assertTrue(all(map(valid_computer_name, ("*", "JY-PC", "A1", "A" * 15))))
        self.assertFalse(any(map(valid_computer_name, ("", "**", "A" * 16, "12", "a b", "a_b", "电脑", "A\n"))))

    def answers(self, first, before_confirmation, current, context):
        """Run the text wizard: Enter everywhere, except for the two file questions and the password."""
        asked = []

        def reply(prompt=""):
            asked.append(prompt)
            if prompt.startswith("导入配置方案"):
                return first.pop(0) if first else ""
            if prompt.startswith("保存为配置方案"):
                return before_confirmation.pop(0) if before_confirmation else ""
            return "y" if prompt.startswith("确认") else ""
        with patch("builtins.input", side_effect=reply), patch("getpass.getpass", return_value=SECRET), \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            return wizard.collect_configuration(context, current), output.getvalue(), asked

    def test_text_wizard_saves_and_loads(self):
        context = windows()
        self.full.test_only = False
        done, output, _ = self.answers([], [str(self.folder / "text")], self.full, context)
        self.assertEqual(done, self.full)
        saved = self.folder / "text.json"
        self.assertNotIn(SECRET, saved.read_text(encoding="utf-8"))
        self.assertNotIn(SECRET, output)
        done, output, _ = self.answers(["missing.json", '"{}"'.format(saved)], [], SysprepConfig(), context)
        self.assertEqual(done, self.full)                                              # the password was asked for again
        self.assertIn("找不到配置方案文件", output)
        self.assertIn("密码不在方案里", output)

    def test_text_wizard_asks_before_overwriting(self):
        self.file.write_text("mine", encoding="utf-8")
        done, _, asked = self.answers([], [str(self.file)], SysprepConfig(), windows())       # Enter means no
        self.assertIsNotNone(done)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "mine")
        self.assertTrue(any("是否覆盖" in prompt for prompt in asked))


if __name__ == "__main__":
    unittest.main()
