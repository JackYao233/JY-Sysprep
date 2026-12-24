"""Optional one-boot setup entry. Called only after successful Sysprep /quit.

No setup state flags or Windows binaries are changed. Unknown entry points are
refused. A native GUI launcher restores the entry before optional graphics.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree as ET


def staged_plan(answer, windir=None):
    """Find the staged folder named by the answer file's JY marker comment.

    The answer file carries only a 32-hex folder name in a comment; nothing in
    it is executed by Windows Setup. The folder is always resolved under the
    Windows directory of the system being sealed, never from a stored path.
    """
    namespace = {'u': 'urn:schemas-microsoft-com:unattend'}
    with Path(answer).open('rb') as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise RuntimeError('应答文件过大，已停止封装。')
    root = ET.fromstring(raw)  # Must still be well-formed XML.
    # An answer file from Preview 13 or earlier asked Setup to run the helper by
    # an absolute path. That fails the specialize pass when the drive letter
    # changes, so it is refused instead of being sealed.
    legacy = root.findall("u:settings/u:component[@name='Microsoft-Windows-Deployment']/u:RunSynchronous/u:RunSynchronousCommand", namespace)
    if any(n.findtext('u:Description', namespaces=namespace) == 'JY deployment background (experimental)' for n in legacy):
        raise RuntimeError('应答文件包含旧版部署背景命令，请用当前版本重新生成后再封装。')
    text = raw.decode('utf-8-sig', errors='replace')
    names = re.findall(r'<!--\s*JY deployment background: ([^\s<>]+)\s*-->', text)
    if not names:
        return None
    if len(names) != 1:
        raise RuntimeError('部署背景标记重复，已停止封装。')
    if not re.fullmatch('[0-9a-f]{32}', names[0]):
        raise RuntimeError('部署背景标记不受支持。')
    if windir is None:
        from sysprep.paths import windows_directory
        windir = windows_directory()
    windows = Path(windir)
    folder = windows / 'Setup/JY Sysprep/Background' / names[0]
    target = folder / 'display.exe'
    if not folder.is_dir():
        raise RuntimeError('应答文件指向的部署背景暂存目录不存在，请重新生成后再封装。')
    if any(c in str(windows) for c in '%!&|<>^"\r\n'):
        raise RuntimeError('Windows 路径不适合提前部署入口，未继续封装。')
    for item in [folder] + list(folder.parents):
        if item.is_symlink() or getattr(item.lstat(), 'st_file_attributes', 0) & 0x400:
            raise RuntimeError('部署背景入口路径包含目录联接。')
    if not target.is_file() or not (windows / 'System32/oobe/windeploy.exe').is_file():
        raise RuntimeError('缺少部署启动程序，已停止封装。')
    verify_staged_entry(folder)
    return folder


def verify_staged_entry(folder):
    entry = folder / 'entry.exe'
    if entry.is_symlink() or getattr(entry.lstat(), 'st_file_attributes', 0) & 0x400:
        raise RuntimeError('部署启动器包含重解析点。')
    if entry.stat().st_size > 1024 * 1024:
        raise RuntimeError('部署启动器大小不正确。')
    settings_path = folder / 'settings.json'
    if settings_path.is_symlink() or getattr(settings_path.lstat(), 'st_file_attributes', 0) & 0x400:
        raise RuntimeError('部署设置包含重解析点。')
    if settings_path.stat().st_size > 8192:
        raise RuntimeError('部署背景设置大小不正确。')
    settings = json.loads(settings_path.read_text(encoding='utf-8'))
    data = entry.read_bytes()
    if (settings.get('entryKind') != 'native-gui-v1' or not data.startswith(b'MZ')
            or hashlib.sha256(data).hexdigest() != settings.get('entrySha256')):
        raise RuntimeError('无控制台部署启动器校验失败，请勿重复封装。')
    return hashlib.sha256(data).hexdigest()


def native_entry(value, windows):
    if not isinstance(value, str):
        return False
    # Accept only the exact stock executable, without options or extra commands.
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    candidates = [r'oobe\windeploy.exe', str(Path(windows) / 'System32/oobe/windeploy.exe'),
                  r'%SystemRoot%\System32\oobe\windeploy.exe', r'%WINDIR%\System32\oobe\windeploy.exe']
    return value.replace('/', '\\').casefold() in [c.replace('/', '\\').casefold() for c in candidates]


RESPECIALIZE_STOCK = r'Sysprep\sysprep.exe /respecialize /quiet'


def native_respecialize(value, windows):
    """Only the exact stock respecialize command may be wrapped."""
    if not isinstance(value, str):
        return False
    candidates = [RESPECIALIZE_STOCK,
                  str(Path(windows) / 'System32' / 'Sysprep' / 'sysprep.exe') + ' /respecialize /quiet']
    return value.replace('/', '\\').casefold() in [c.replace('/', '\\').casefold() for c in candidates]


def respecialize_command(folder):
    return subprocess.list2cmdline([str(Path(folder) / 'entry.exe')]) + ' /respecialize'


def arm_respecialize(key, registry, folder, windows):
    """Wrap RespecializeCmdLine, which current Windows runs BEFORE CmdLine.

    Device preparation ("getting devices ready") happens in that earlier
    command, so the image must start there to precede it. Returns the backup
    record, or None when this Windows has no stock respecialize command; the
    CmdLine entry alone is then used, exactly as before.
    """
    try:
        original = registry.QueryValueEx(key, 'RespecializeCmdLine')
    except OSError:
        return None
    if original[1] != registry.REG_SZ or not native_respecialize(original[0], windows):
        return None
    command = respecialize_command(folder)
    registry.SetValueEx(key, 'RespecializeCmdLine', 0, registry.REG_SZ, command)
    if registry.QueryValueEx(key, 'RespecializeCmdLine') != (command, registry.REG_SZ):
        disarm_respecialize(key, registry, command)
        raise RuntimeError('提前设备准备入口写入校验失败。')
    return dict(original=original[0], originalType=original[1], armedCommand=command)


def disarm_respecialize(key, registry, command):
    """Put the stock value back only while the value is still ours."""
    try:
        if registry.QueryValueEx(key, 'RespecializeCmdLine') == (command, registry.REG_SZ):
            registry.SetValueEx(key, 'RespecializeCmdLine', 0, registry.REG_SZ, RESPECIALIZE_STOCK)
    except OSError:
        pass


def arm_entry(folder, registry=None, windir=None):
    """CAS-style replace of the single known stock entry, with disk backup."""
    if registry is None:
        import winreg as registry
    windows = Path(windir or os.environ['WINDIR'])
    folder = Path(folder)
    # Recheck path, helper and script after Sysprep, before changing boot entry.
    expected = windows / 'Setup/JY Sysprep/Background'
    if folder.parent != expected or not re.fullmatch('[0-9a-f]{32}', folder.name):
        raise RuntimeError('封装已完成，但提前背景目录无效；未提交关机/重启，请勿重试封装。')
    for item in [folder] + list(folder.parents):
        if item.is_symlink() or getattr(item.lstat(), 'st_file_attributes', 0) & 0x400:
            raise RuntimeError('封装已完成，但背景入口包含目录联接；未提交关机/重启。')
    entry_hash = verify_staged_entry(folder)
    if not (folder / 'display.exe').is_file():
        raise RuntimeError('封装已完成，但背景入口文件校验失败；未提交关机/重启。')
    command = subprocess.list2cmdline([str(folder / 'entry.exe')])
    with registry.OpenKey(registry.HKEY_LOCAL_MACHINE, r'SYSTEM\Setup', 0,
                          registry.KEY_QUERY_VALUE | registry.KEY_SET_VALUE) as key:
        original = registry.QueryValueEx(key, 'CmdLine')
        if original[1] not in (registry.REG_SZ, registry.REG_EXPAND_SZ) or not native_entry(original[0], windows):
            raise RuntimeError('封装已完成，但系统使用了不同的部署入口，未覆盖、未关机/重启。请保留日志，不要重复封装。')
        # The backup names both values before either is written, so a crash
        # between the two writes still leaves a complete recovery record.
        try:
            respecialize_original = registry.QueryValueEx(key, 'RespecializeCmdLine')
        except OSError:
            respecialize_original = None
        wrap_respecialize = (respecialize_original is not None and respecialize_original[1] == registry.REG_SZ
                             and native_respecialize(respecialize_original[0], windows))
        backup = dict(schema=2, original=original[0], originalType=original[1], armedCommand=command,
                      entryKind='native-gui-v1', entrySha256=entry_hash,
                      respecialize=dict(original=respecialize_original[0], originalType=respecialize_original[1],
                                        armedCommand=respecialize_command(folder)) if wrap_respecialize else None,
                      respecializeFound=None if respecialize_original is None else respecialize_original[0])
        with (folder / 'early-entry-backup.json').open('x', encoding='utf-8') as stream:
            json.dump(backup, stream, indent=2)
        try:
            if registry.QueryValueEx(key, 'CmdLine') != original:
                raise RuntimeError('部署入口在准备过程中发生变化。')
            arm_respecialize(key, registry, folder, windows)
            registry.SetValueEx(key, 'CmdLine', 0, registry.REG_SZ, command)
            if registry.QueryValueEx(key, 'CmdLine') != (command, registry.REG_SZ):
                raise RuntimeError('提前部署入口写入校验失败。')
        except Exception:
            # Do not erase another component's concurrent change.
            if registry.QueryValueEx(key, 'CmdLine') == (command, registry.REG_SZ):
                registry.SetValueEx(key, 'CmdLine', 0, original[1], original[0])
            disarm_respecialize(key, registry, respecialize_command(folder))
            raise
    return command
