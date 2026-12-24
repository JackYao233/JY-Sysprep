"""Fake registry, temporary action files and fake probes only; no window, no real system state."""
from pathlib import Path
import tempfile
import unittest

from sysprep import preflight, readiness
from sysprep.readiness import APPX_MACHINE, APPX_STORE, APPX_USER, CURRENT_VERSION, GROUP, readiness_checks

SID = "S-1-5-21-1-2-3-500"
BUILD = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
PENDING = CURRENT_VERSION + r"\Component Based Servicing\RebootPending"
STEP = '<x><sysprepValidate methodName="{}" moduleName="$(runtime.system32)\\a.dll"/></x>'


class Fake:
    def __init__(self, build, values=None, keys=None):
        self.values = {(BUILD, "CurrentBuildNumber"): str(build)}
        self.values.update(values or {})
        self.keys = keys or {}

    def value(self, path, name, user=False):
        found = self.values.get((path, name))
        if isinstance(found, Exception):
            raise found
        return found

    def subkeys(self, path, user=False):
        return self.keys.get(path)


def store(user, shared=(), inbox=()):
    return {APPX_STORE: ["Applications", "InboxApplications", SID, "S-1-5-18"], APPX_STORE + "\\" + SID: list(user),
            APPX_STORE + "\\Applications": list(shared), APPX_STORE + "\\InboxApplications": list(inbox),
            APPX_STORE + "\\S-1-5-18": ["Contoso.System_1.0.0.0_x64__aaa"]}


def listed(found):
    """The part of the hint that names the apps, without the PowerShell command after it."""
    return found["path"].split("。管理员 PowerShell")[0]


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.windows = Path(temporary.name)
        self.actions = self.windows / "System32/Sysprep/ActionFiles"
        self.actions.mkdir(parents=True)

    def steps(self, cleanup=(), generalize=()):
        for name, items in (("Cleanup", cleanup), ("Generalize", generalize)):
            (self.actions / (name + ".xml")).write_text("".join(STEP.format(i) for i in items), encoding="utf-8")

    def modern(self):
        self.steps(["Sysprep_Clean_Validate_Opk"], ["ValidateBitLockerState", "SysprepGeneralizeValidate"])

    def run_checks(self, registry, signature=b"NTFS    ", domain=None, rearm=3):
        def probe(value):
            def run(*args):
                if isinstance(value, Exception):
                    raise value
                return value
            return run
        result = readiness_checks(self.windows, "C:", registry, probe(signature), probe(domain), probe(rearm))
        self.assertTrue(all(c["group"] == GROUP for c in result))
        return {c["name"].replace("检查", ""): c for c in result}

    def test_clean_system_has_no_findings(self):
        self.modern()
        checks = self.run_checks(Fake(26200, {(CURRENT_VERSION + r"\ReserveManager", "ActiveScenario"): 0},
                                      store(["A.B_1.0.0.0_x64__p"], ["A.B_2.0.0.0_neutral_~_p"])))
        self.assertTrue(all(c["ok"] for c in checks.values()), checks)
        self.assertEqual(len(checks), 7)                     # the activation counter is for old versions only

    def test_bitlocker_blocks_only_where_windows_refuses(self):
        self.modern()
        found = self.run_checks(Fake(26200), signature=b"-FVE-FS-")["BitLocker 加密"]
        self.assertEqual((found["ok"], found["critical"]), (False, True))
        self.steps()                                         # Windows 7 lists no validation steps
        found = self.run_checks(Fake(7601), signature=b"-FVE-FS-")["BitLocker 加密"]
        self.assertEqual((found["ok"], found["critical"]), (False, False))

    def test_pending_updates(self):
        self.modern()
        found = self.run_checks(Fake(26200, keys={PENDING: []}))["更新待重启"]      # an empty key still counts
        self.assertEqual((found["ok"], found["critical"]), (False, True))
        self.steps()
        self.assertTrue(self.run_checks(Fake(7601, keys={PENDING: []}))["更新待重启"]["critical"])
        self.assertFalse(self.run_checks(Fake(6002, keys={PENDING: []}))["更新待重启"]["critical"])

    def test_uninstalled_app_left_in_the_users_list_is_ignored(self):
        self.modern()
        keys = store(["Old.App_1.0.0.0_neutral_~_o", "Still.Here_1.0.0.0_neutral_~_s"])
        keys[APPX_STORE + "\\Deprovisioned"] = ["Old.App_o"]
        keys[APPX_MACHINE] = ["Still.Here_1.0.0.0_x64__s"]
        found = self.run_checks(Fake(19045, keys=keys))["应用包预配"]
        self.assertIn("Still.Here", found["path"])
        self.assertNotIn("Old.App", found["path"])
        keys[APPX_MACHINE] = ["Other_1.0.0.0_x64__o"]
        self.assertTrue(self.run_checks(Fake(19045, keys=keys))["应用包预配"]["ok"])

    def test_updating_has_not_settled(self):
        self.modern()
        reserve = (CURRENT_VERSION + r"\ReserveManager", "ActiveScenario")
        asked = CURRENT_VERSION + r"\WindowsUpdate\Auto Update\RebootRequired"
        waiting = CURRENT_VERSION + r"\Component Based Servicing\PackagesPending"
        self.assertTrue(self.run_checks(Fake(9600))["更新收尾"]["ok"])
        self.assertTrue(self.run_checks(Fake(26200, {reserve: 0}))["更新收尾"]["ok"])
        for registry, word in ((Fake(26200, {reserve: 3}), "保留存储"), (Fake(26200, keys={asked: []}), "要求重启"),
                               (Fake(7601, keys={waiting: ["x"]}), "等待处理")):
            found = self.run_checks(registry)["更新收尾"]
            self.assertEqual((found["ok"], found["critical"]), (False, False))
            self.assertIn(word, found["path"])
        both = self.run_checks(Fake(26200, keys={asked: [], PENDING: []}))
        self.assertTrue(both["更新收尾"]["ok"])               # one finding, not two saying the same
        self.assertFalse(both["更新待重启"]["ok"])

    def test_upgrade_marker_depends_on_version(self):
        self.modern()
        marker = {(r"SYSTEM\Setup", "Upgrade"): 1}
        for build, ok, critical in ((6002, False, False), (7601, False, True), (9600, False, True), (10586, False, True),
                                    (14393, True, False), (26200, True, False)):
            found = self.run_checks(Fake(build, marker))["升级安装"]
            self.assertEqual((found["ok"], found["critical"]), (ok, critical), build)

    def test_packages(self):
        self.modern()
        self.assertNotIn("应用包预配", self.run_checks(Fake(7601)))
        user = ["Contoso.App_1.0.0.0_x64__p", "Contoso.App_1.0.0.0_neutral_split.scale-100_p", "Shell_1.0.0.0_neutral_neutral_q", "broken"]
        found = self.run_checks(Fake(26200, keys=store(user, (), ["Shell_1.0.0.0_neutral_neutral_q"])))["应用包预配"]
        self.assertFalse(found["ok"] or found["critical"])
        self.assertIn("Contoso.App", found["path"])
        self.assertNotIn("Shell", listed(found))
        self.assertNotIn("Contoso.System", found["path"])    # only real user accounts are looked at
        self.assertIn("很可能失败", found["path"])
        self.steps()                                         # Windows 8.1 does not validate packages
        self.assertNotIn("很可能", self.run_checks(Fake(9600, keys=store(user)))["应用包预配"]["path"])
        self.modern()
        shared = store(user, ["contoso.app_9.0.0.0_neutral_~_P"], ["Shell_1.0.0.0_neutral_neutral_q"])
        self.assertTrue(self.run_checks(Fake(26200, keys=shared))["应用包预配"]["ok"])

    def test_packages_registered_only_in_the_users_own_list(self):
        self.modern()
        own = {"Dev.App_1.0.0.0_x64__d": r"C:\t\app", "Shell.Part_1.0.0.0_neutral__s": r"C:\Windows\SystemApps\Shell",
               "Microsoft.WidgetsPlatformRuntime_1.6.2.0_x64__w": r"C:\Program Files\WindowsApps\Widgets",
               "Microsoft.BingSearch_1.2.162.0_x64__8": r"C:\Program Files\WindowsApps\BingSearch",
               "Microsoft.StartExperiencesApp_1.1.0.0_x64__8": r"C:\Program Files\WindowsApps\StartExp",
               "Microsoft.LanguageExperiencePackzh-CN_26100.1.0.0_neutral__8": r"C:\Program Files\WindowsApps\Lxp", "Unknown_1.0.0.0_x64__u": None,
               "Runtime.1_2.0.0.0_x64__r": r"C:\Program Files\WindowsApps\Runtime"}
        keys = store(["Runtime.1_1.0.0.0_x64__r"])               # an older copy in the per-user list
        keys[APPX_USER] = list(own)
        values = {(APPX_USER + "\\" + name, "PackageRootFolder"): folder for name, folder in own.items()}
        values[(APPX_USER + "\\Runtime.1_2.0.0.0_x64__r", "Framework")] = 1
        found = self.run_checks(Fake(26200, values, keys))["应用包预配"]
        self.assertFalse(found["ok"])
        self.assertIn("Dev.App", found["path"])
        self.assertIn("卸载：Microsoft.LanguageExperiencePackzh-CN（商店安装的语言体验包）、Dev.App", found["path"])
        self.assertIn("Remove-AppxPackage -AllUsers", found["path"])
        for name in ("Shell", "Widgets", "BingSearch", "StartExp", "Unknown", "Runtime"):
            self.assertNotIn(name, listed(found))
        keys[APPX_USER] = [name for name in own if not name.startswith(("Dev.", "Microsoft.Lang"))]
        self.assertTrue(self.run_checks(Fake(26200, values, keys))["应用包预配"]["ok"])

    def test_removed_provisioning_counts_while_the_package_is_present(self):
        self.modern()
        keys = store([], ["Kept_1.0.0.0_neutral_~_k"])
        keys[APPX_STORE + "\\Deprovisioned"] = ["Clip.Champ_c", "Gone_g", "Kept_k"]
        keys[APPX_MACHINE] = ["Clip.Champ_1.0.0.0_x64__c", "Clip.Champ_1.0.0.0_neutral_split.scale-100_c",
                              "Kept_1.0.0.0_x64__k", "Other_1.0.0.0_x64__o"]
        found = self.run_checks(Fake(26200, keys=keys))["应用包预配"]
        self.assertFalse(found["ok"])
        self.assertEqual(found["path"].count("Clip.Champ"), 1)
        for name in ("Gone", "Kept", "Other"):
            self.assertNotIn(name, listed(found))
        keys[APPX_MACHINE] = keys[APPX_MACHINE][2:]                 # uninstalled for everyone: nothing left to report
        self.assertTrue(self.run_checks(Fake(26200, keys=keys))["应用包预配"]["ok"])

    def test_hints_never_block(self):
        self.modern()
        efs = {(r"Software\Microsoft\Windows NT\CurrentVersion\EFS\CurrentKeys", "CertificateHash"): b"1"}
        checks = self.run_checks(Fake(7601, efs), domain="CONTOSO", rearm=0)
        for name in ("加入域", "EFS 加密"):
            self.assertEqual((checks[name]["ok"], checks[name]["critical"]), (False, False), name)
        self.assertIn("CONTOSO", checks["加入域"]["path"])

    def test_activation_resets_used_up(self):
        self.steps()
        found = self.run_checks(Fake(7601), rearm=0)["激活重置次数"]
        self.assertEqual((found["ok"], found["critical"]), (False, True))
        self.assertTrue(self.run_checks(Fake(7601), rearm=1)["激活重置次数"]["ok"])
        self.assertNotIn("激活重置次数", self.run_checks(Fake(7601), rearm=None))
        self.assertNotIn("激活重置次数", self.run_checks(Fake(6002), rearm=OSError("no such property")))

    def test_failed_probe_is_a_hint_not_a_block(self):
        self.modern()
        checks = self.run_checks(Fake(7601, {(r"SYSTEM\Setup", "Upgrade"): PermissionError("denied")}),
                                 signature=PermissionError("denied"), domain=OSError("down"), rearm=OSError("timeout"))
        for name in ("BitLocker 加密", "升级安装", "加入域", "激活重置次数"):
            self.assertEqual((checks[name]["ok"], checks[name]["critical"]), (False, False), name)
            self.assertIn("未能检查", checks[name]["path"])

    def test_missing_action_files_do_not_block(self):
        self.assertFalse(self.run_checks(Fake(26200), signature=b"-FVE-FS-")["BitLocker 加密"]["critical"])

    def test_report_marks_blocks_and_hints(self):
        checks = [dict(name="sysprep.exe", ok=True, critical=True, path="x"),
                  dict(name="甲", ok=False, critical=True, path="原因甲", group=GROUP),
                  dict(name="乙", ok=False, critical=False, path="原因乙", group=GROUP),
                  dict(name="应答文件", ok=True, critical=True, path="y")]
        result = dict(passed=False, checks=checks, failed=checks[1:3], critical_failed=checks[1:2])
        report = preflight.format_preflight_report(result)
        self.assertEqual(report.count("----- " + GROUP), 1)
        self.assertLess(report.index("应答文件"), report.index(GROUP))
        for text in ("✗ [关键] 甲", "! [提示] 乙", "说明: 原因乙", "有 1 项提示", "预检失败！1 项"):
            self.assertIn(text, report)
        self.assertEqual(preflight.failure_summary(result), "甲：原因甲")


if __name__ == "__main__":
    unittest.main()
