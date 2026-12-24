from pathlib import Path

from core.logger import logger
from sysprep.paths import windows_directory


ACTION_FILES = ["Generalize.xml", "Specialize.xml", "Cleanup.xml", "Respecialize.xml"]


def run_preflight(unattend_path=None):
    windir = windows_directory()
    sysprep_dir = windir / "System32" / "Sysprep"
    panther_dir = windir / "Panther"

    checks = []

    sysprep_exe = sysprep_dir / "sysprep.exe"
    checks.append({
        "name": "sysprep.exe",
        "ok": sysprep_exe.is_file(),
        "critical": True,
        "path": str(sysprep_exe),
    })

    checks.append({
        "name": "Panther 目录",
        "ok": panther_dir.is_dir(),
        "critical": True,
        "path": str(panther_dir),
    })

    from sysprep.paths import system_drive_guard
    # Critical and unconditional: there is no switch, setting or file that lifts it.
    drive_ok, drive = system_drive_guard()
    checks.append({
        "name": "Windows 位于 C: 盘",
        "ok": drive_ok,
        "critical": True,
        "path": "当前 Windows 位于 {}。封装后系统盘会变为 C:，已安装软件和配置中的路径可能失效，"
                "首次登录可能卡死。请把 Windows 安装在 C: 盘后重新制作。".format(drive or "未知盘符"),
    })

    action_files_dir = sysprep_dir / "ActionFiles"
    if action_files_dir.is_dir():
        checks.append({
            "name": "Sysprep ActionFiles 目录",
            "ok": True,
            "critical": False,
            "path": str(action_files_dir),
        })
        for af in ACTION_FILES:
            af_path = action_files_dir / af
            checks.append({
                "name": f"ActionFile: {af}",
                "ok": af_path.is_file(),
                "critical": True,
                "path": str(af_path),
            })
    else:
        checks.append({
            "name": "Sysprep ActionFiles 目录",
            "ok": False,
            "critical": False,
            "path": str(action_files_dir),
        })

    from sysprep.readiness import readiness_checks
    checks.extend(readiness_checks(windir, drive))

    if unattend_path:
        checks.append({
            "name": "应答文件",
            "ok": Path(unattend_path).is_file(),
            "critical": True,
            "path": unattend_path,
        })

    failed = [c for c in checks if not c["ok"]]
    critical_failed = [c for c in failed if c["critical"]]

    return {
        "passed": len(critical_failed) == 0,
        "checks": checks,
        "failed": failed,
        "critical_failed": critical_failed,
    }


def failure_summary(result):
    """What blocked sealing, for error messages raised after the first screen."""
    return "；".join("{}：{}".format(c["name"], c["path"]) for c in result["critical_failed"])


def format_preflight_report(result):
    lines = ["===== Sysprep 预检结果 ====="]
    # Python's sort is stable: file checks first, then the readiness group in its own order.
    group = None
    for c in sorted(result["checks"], key=lambda check: check.get("group", "")):
        if c.get("group", "") != (group or ""):
            group = c["group"]
            lines.append("----- {} -----".format(group))
        status = "✓" if c["ok"] else "✗" if c["critical"] else "!"
        tag = "[关键] " if c["critical"] else "[信息] " if not group else "" if c["ok"] else "[提示] "
        lines.append(f"  {status} {tag}{c['name']}")
        if not c["ok"]:
            lines.append("       {}: {}".format("说明" if group else "路径", c["path"]))
    hints = [c for c in result["checks"] if c.get("group") and not c["ok"] and not c["critical"]]
    if hints:
        lines.append("有 {} 项提示，不会阻止封装，建议先处理。".format(len(hints)))
    if result["passed"]:
        lines.append("关键文件预检通过；仍需检查权限、运行模式及封装配置。")
    else:
        lines.append(f"预检失败！{len(result['critical_failed'])} 项关键检查未通过。")
    return "\n".join(lines)
