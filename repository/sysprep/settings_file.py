"""Save the wizard's settings to a file and load them again.

The account password is never written: the file only holds the fields listed
here. Test mode is left out as well, so that loading a file cannot silently
switch between a rehearsal and a real sealing run.
"""
import hashlib
import json
import ntpath
import os
import re
import time
from copy import deepcopy
from pathlib import Path

from sysprep.config import valid_computer_name
from sysprep.spotlight import supports_spotlight
from sysprep.wallpaper import read_wallpaper

FORMAT = "JY Sysprep settings"
FORMAT_VERSION = 1
LIMIT = 256 * 1024
SUFFIX = ".json"

CHOICES = {"mode": ("封装后启动模式", ("audit", "oobe")),
           "completion_action": ("完成后动作", ("shutdown", "reboot", "quit")),
           "protect_your_pc": ("保护设置", (1, 3))}
REGIONAL = {"time_zone": "时区", "input_locale": "输入法区域", "system_locale": "系统区域",
            "ui_language": "显示语言", "user_locale": "用户区域"}
FLAGS = {"hide_eula": "隐藏许可条款页面", "hide_wireless": "隐藏无线网络设置页面", "hide_online_accounts": "隐藏在线账户页面",
         "hide_local_account_screen": "隐藏 Server 管理员账户页面", "disable_spotlight": "禁用 Windows 聚焦",
         "copy_profile": "继承 Administrator 用户配置", "auto_logon": "自动登录"}
TEXTS = {"owner": "注册所有者", "organization": "组织名称", "admin_username": "管理员账户名"}
IMAGES = {"wallpaper_path": "默认壁纸", "setup_background_path": "部署准备背景图"}


def _unsupported(context):
    """Settings the current Windows has no page or policy for."""
    fields = {field for field, capability in (("hide_wireless", "supports_wireless_oobe"),
                                              ("hide_online_accounts", "supports_online_accounts"),
                                              ("hide_local_account_screen", "supports_local_account_screen"))
              if not getattr(context, capability, False)}
    if not supports_spotlight(context):
        fields.add("disable_spotlight")
    return fields


def _image(path):
    if not path:
        return None
    return {"path": str(Path(path).absolute()), "sha256": hashlib.sha256(read_wallpaper(path)[0]).hexdigest()}


def describe_settings(config, context):
    fields = ["computer_name", "auto_logon_count"] + [name for group in (CHOICES, REGIONAL, FLAGS, TEXTS) for name in group]
    skipped = _unsupported(context)
    for name, label in TEXTS.items():                       # never write what loading would refuse
        _text(label, getattr(config, name) or "")
    settings = {name: getattr(config, name) for name in sorted(fields) if name not in skipped}
    return {"format": FORMAT, "version": FORMAT_VERSION,
            "savedBy": str(getattr(context, "interface_title", None) or "JY Sysprep"),
            "savedOn": "{} (build {})".format(getattr(context, "family", None) or "Windows", getattr(context, "build", None) or "?"),
            "savedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
            "note": "不含账户密码；导入后需要重新输入。",
            "settings": settings,
            "images": {name: _image(getattr(config, name)) for name in IMAGES}}


def save_settings(path, config, context):
    """Write the file and return its path; an existing file is replaced only once the new one is complete."""
    target = Path(path).absolute()
    if target.suffix.lower() != SUFFIX:
        target = target.with_name(target.name + SUFFIX)
    text = json.dumps(describe_settings(config, context), ensure_ascii=False, indent=2) + "\n"
    part = target.with_name("{}.{}.tmp".format(target.name, os.getpid()))
    try:
        with part.open("w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(part), str(target))
    finally:
        if part.exists():
            part.unlink()
    return str(target)


def location_note(path, config, system_drive=None, profile=None):
    """What happens to a file at this place when the system is sealed; "" when it is not on the system drive."""
    path = Path(path).absolute()
    if path.drive.lower() != (system_drive or os.environ.get("SystemDrive", "C:")).lower():
        return ""
    profile = Path(profile or Path.home())
    if config.copy_profile and profile in path.parents:
        return ("这个文件在当前用户的目录里，封装后可能复制给每个新用户。建议移到 U 盘或其他磁盘，封装前从这里删除。")
    return "这个文件在系统盘上，会留在封装好的系统里。建议移到 U 盘或其他磁盘，封装前从这里删除。"


def _read(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("找不到配置方案文件，请重新选择。")
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("文件过大，不是 JY 配置方案。")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ValueError("文件内容无法识别，不是有效的 JY 配置方案。")
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("这不是 JY 配置方案文件。")
    version = data.get("version")
    if type(version) is not int or version < 1:
        raise ValueError("配置方案的版本无法识别。")
    if version > FORMAT_VERSION:
        raise ValueError("这个配置方案由更新版本的 JY Sysprep 保存，请用新版本打开。")
    if not isinstance(data.get("settings"), dict) or not isinstance(data.get("images", {}), dict):
        raise ValueError("配置方案内容不完整。")
    return data["settings"], data.get("images", {})


def _text(label, value):
    if not isinstance(value, str) or len(value) > 256 or re.search(r"[\x00-\x1f\x7f\ud800-\udfff\ufffe\uffff]", value):
        raise ValueError("“{}”过长或含有无效字符。".format(label))
    return value.strip()


def _find_image(label, saved, folder):
    """Return (path, note). A network path is never opened: a file from someone else must not make Windows sign in there."""
    if not isinstance(saved, dict) or not isinstance(saved.get("path"), str) or not isinstance(saved.get("sha256"), str):
        raise ValueError("配置方案里的“{}”无效。".format(label))
    original = saved["path"]
    local = re.match(r"[A-Za-z]:[\\/]", original)
    reason = "找不到原来的图片" if local else "图片在网络路径上，不会自动打开"
    beside = Path(folder) / ntpath.basename(original)
    for candidate in ([original] if local else []) + [str(beside)]:
        try:
            data = read_wallpaper(candidate)[0]
        except (OSError, ValueError):
            continue
        if hashlib.sha256(data).hexdigest() == saved["sha256"].lower():
            return candidate, "" if candidate == original else "{}：原位置没有，已使用方案旁边的同名图片。".format(label)
        reason = "图片内容和保存时不同"
    return "", "{}：{}，请重新选择（{}）。".format(label, reason, original)


def load_settings(path, config, context, regional_settings=None):
    """Return (new configuration, notes). `config` is not changed, and any invalid value rejects the whole file."""
    settings, images = _read(path)
    if regional_settings is None:
        regional_settings = getattr(context, "regional_settings", None)
    if regional_settings is None:
        from osdetect.regional import fixture_settings
        regional_settings = fixture_settings(config)
    result, notes, missing = deepcopy(config), [], []
    skipped = _unsupported(context)
    known = {"computer_name": "计算机名", "auto_logon_count": "自动登录次数"}
    known.update({name: label for name, (label, _) in CHOICES.items()})
    for group in (REGIONAL, FLAGS, TEXTS):
        known.update(group)
    ignored, elsewhere = [], []
    for name, label in known.items():
        if name not in settings:
            if name not in skipped:
                missing.append(label)
            continue
        value = settings[name]
        if name in FLAGS:
            if type(value) is not bool:
                raise ValueError("配置方案里的“{}”无效。".format(label))
            if name in skipped:
                ignored.append(label)
                continue
        elif name in CHOICES:
            if type(value) not in (str, int) or value not in CHOICES[name][1]:
                raise ValueError("配置方案里的“{}”无效。".format(label))
        elif name == "auto_logon_count":
            if type(value) is not int or not 0 < value < 2 ** 31:
                raise ValueError("配置方案里的“自动登录次数”无效。")
        elif name == "admin_username" and value is None:
            pass
        else:
            value = _text(label, value)
            if name == "admin_username" and not value:
                raise ValueError("配置方案里的“管理员账户名”无效。")
            if name == "computer_name" and not valid_computer_name(value):
                raise ValueError("配置方案里的“计算机名”无效。")
            if name in REGIONAL and value not in dict(regional_settings["choices"][name]):
                elsewhere.append("{}（{}）".format(label, value))
                continue
        setattr(result, name, value)
    for name, label in IMAGES.items():
        if name not in images:
            missing.append(label)
            continue
        found, note = _find_image(label, images[name], Path(path).absolute().parent) if images[name] is not None else ("", "")
        setattr(result, name, found)
        if note:
            notes.append(note)
    result.admin_password = None
    if not result.admin_username:
        result.auto_logon = False
    else:
        notes.insert(0, "账户“{}”的密码不在方案里，请在账户设置里重新输入。".format(result.admin_username))
    if elsewhere:
        notes.append("当前系统没有这些选项，保持原来的设置：{}。".format("、".join(elsewhere)))
    if ignored:
        notes.append("当前系统用不到这些设置，已忽略：{}。".format("、".join(ignored)))
    if missing:
        notes.append("方案里没有这些设置，保持原样：{}。".format("、".join(missing)))
    return result, notes
