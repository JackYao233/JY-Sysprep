"""Temporary folders and a fake delete call only; nothing is registered."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sysprep import leftovers

JOB = "JY-Sysprep-Job-" + "a" * 32


class Log:
    def __init__(self): self.lines = []
    def info(self, text, *args): self.lines.append(("info", text % args))
    def warning(self, text, *args): self.lines.append(("warning", text % args))


def put(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


class LeftoverTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.common = self.base / "ProgramData"
        self.common.mkdir()
        self.removed, self.log = [], Log()

    def frozen(self, bundle):
        for name, value in (("frozen", True), ("_MEIPASS", str(bundle))):
            patcher = patch.object(sys, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cleanup(self, launcher=None, remove=None):
        return leftovers.schedule_cleanup(self.log, launcher, remove=remove or self.removed.append, common=self.common)

    def test_source_run_registers_nothing(self):
        put(self.common / JOB / "worker.exe")
        self.assertEqual(self.run_cleanup()["leftoversScheduled"], 0)
        self.assertEqual(leftovers.schedule_display_cleanup(self.base, self.removed.append, list)["leftoversScheduled"], 0)
        self.assertEqual(self.removed, [])

    def test_own_launcher_and_job_files_children_before_folders(self):
        job = self.common / JOB
        own, launcher = job / "RuntimeTemp" / "_MEI12", self.base / "Temp" / "_MEI34"
        files = [put(own / "a.dll"), put(own / "tcl" / "b.txt"), put(launcher / "c.pyd"), put(job / "worker.exe")]
        kept = [put(job / name) for name in ("worker.log", "status.json", "BootBackups/BCD.backup")]
        kept += [put(self.base / "Temp" / "other.txt"), put(self.common / "JY-Sysprep-Job-x" / "worker.exe")]
        self.frozen(own)
        result = self.run_cleanup(str(launcher))
        self.assertEqual(set(self.removed), set(files) | {own / "tcl", own, launcher, job / "RuntimeTemp"})
        self.assertEqual(result, {"leftoversScheduled": len(self.removed), "leftoversFailed": 0, "leftoversReason": None})
        self.assertEqual(len(self.removed), len(set(self.removed)))
        for path in kept:
            self.assertNotIn(path, self.removed)
        # Replaying the list like Session Manager must leave no folder behind.
        for path in self.removed:
            path.rmdir() if path.is_dir() else path.unlink()
        self.assertFalse(own.exists() or launcher.exists() or (job / "RuntimeTemp").exists())
        self.assertTrue(all(path.is_file() for path in kept))

    def test_other_folder_names_are_refused(self):
        folder = self.base / "Documents"
        put(folder / "important.docx")
        self.frozen(folder)
        self.run_cleanup(str(self.base / "_MEI12x"))
        self.assertEqual(self.removed, [])

    def test_links_are_not_followed(self):
        outside, own = self.base / "outside", self.base / "_MEI12"
        put(outside / "keep.txt")
        put(own / "a.dll")
        subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(own / "link"), str(outside)],
                       check=True, stdout=subprocess.DEVNULL)
        self.frozen(own)
        self.run_cleanup()
        os.rmdir(str(own / "link"))
        self.assertEqual(self.removed, [own / "a.dll", own])

    def test_failure_is_reported_but_never_raised(self):
        own = self.base / "_MEI12"
        put(own / "a.dll")
        self.frozen(own)
        def denied(path):
            raise PermissionError("denied")
        result = self.run_cleanup(remove=denied)
        self.assertEqual((result["leftoversScheduled"], result["leftoversFailed"]), (0, 2))
        self.assertEqual(self.log.lines[-1][0], "warning")
        with patch.object(leftovers, "_bundle_files", side_effect=ValueError("unexpected")):
            self.assertIn("ValueError", self.run_cleanup()["leftoversReason"])

    def test_display_waits_until_setup_no_longer_needs_it(self):
        folder, own = self.base / ("b" * 32), self.base / "_MEI12"
        files = [put(folder / name) for name in ("display.exe", "entry.exe", "background.png")]
        kept = [put(folder / name) for name in ("native-entry.log", "settings.json")]
        put(own / "a.dll")
        self.frozen(own)
        armed = ['"C:\\Windows\\Setup\\JY Sysprep\\Background\\{}\\entry.exe"'.format(folder.name.upper())]
        self.assertIsNone(leftovers.schedule_display_cleanup(folder, self.removed.append, lambda: armed))
        self.assertEqual(self.removed, [])
        result = leftovers.schedule_display_cleanup(folder, self.removed.append, lambda: ["oobe\\windeploy.exe"])
        self.assertEqual(self.removed, [own / "a.dll", own] + files)
        self.assertEqual(result["leftoversScheduled"], 5)
        self.assertTrue(all(path not in self.removed for path in kept))


if __name__ == "__main__":
    unittest.main()
