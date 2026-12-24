from pathlib import Path
from xml.etree import ElementTree as ET

from .writer import write_unattend
from sysprep.paths import sysprep_directory


UNATTEND_NAMESPACE = "urn:schemas-microsoft-com:unattend"
_COMPONENT_ATTRS = {"publicKeyToken": "31bf3856ad364e35", "language": "neutral", "versionScope": "nonSxS"}
BACKGROUND_MARKER = "JY deployment background: "


def _architecture(context):
    architecture = str(context.arch).lower()
    if architecture in ("amd64", "x86_64", "x64"):
        return "amd64"
    if architecture in ("x86", "i386", "i686"):
        return "x86"
    raise ValueError("当前仅支持 x86/amd64，应答文件不支持该架构：{}".format(context.arch))


def _component(parent, name, architecture):
    return ET.SubElement(parent, "component", dict(_COMPONENT_ATTRS, name=name, processorArchitecture=architecture))


def _text(parent, tag, value):
    node = ET.SubElement(parent, tag)
    node.text = str(value)
    return node


def _add_local_account(shell, config):
    accounts = ET.SubElement(shell, "UserAccounts")
    local_accounts = ET.SubElement(accounts, "LocalAccounts")
    account = ET.SubElement(local_accounts, "LocalAccount", {"wcm:action": "add"})
    password = ET.SubElement(account, "Password")
    _text(password, "Value", config.admin_password)
    _text(password, "PlainText", "true")
    _text(account, "DisplayName", config.admin_username)
    _text(account, "Group", "Administrators")
    _text(account, "Name", config.admin_username)
    if config.auto_logon:
        auto_logon = ET.SubElement(shell, "AutoLogon")
        auto_password = ET.SubElement(auto_logon, "Password")
        _text(auto_password, "Value", config.admin_password)
        _text(auto_password, "PlainText", "true")
        _text(auto_logon, "Enabled", "true")
        _text(auto_logon, "LogonCount", config.auto_logon_count)
        _text(auto_logon, "Username", config.admin_username)


def _indent(element, level=0):
    padding = "\n" + "    " * level
    if len(element):
        if not element.text or not element.text.strip():
            element.text = padding + "    "
        for child in element:
            _indent(child, level + 1)
        if not element[-1].tail or not element[-1].tail.strip():
            element[-1].tail = padding
    if level and (not element.tail or not element.tail.strip()):
        element.tail = padding


def create_xml(context, config, desktop_background=None, setup_background_id=None):
    architecture = _architecture(context)
    root = ET.Element("unattend", {"xmlns": UNATTEND_NAMESPACE, "xmlns:wcm": "http://schemas.microsoft.com/WMIConfig/2002/State", "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance"})
    if config.setup_background_path:
        if not setup_background_id:
            raise ValueError("部署背景辅助程序尚未准备。")
        # A comment, not a setting: it only tells JY's own sealing step which
        # staged folder belongs to this answer file. Windows Setup runs nothing
        # for the image from the answer file, so the image can never make the
        # specialize pass fail. The image is started by the one-boot entry.
        root.append(ET.Comment(" {}{} ".format(BACKGROUND_MARKER, setup_background_id)))
    specialize = ET.SubElement(root, "settings", {"pass": "specialize"})
    specialize_shell = _component(specialize, "Microsoft-Windows-Shell-Setup", architecture)
    _text(specialize_shell, "ComputerName", config.computer_name)
    if config.copy_profile:
        _text(specialize_shell, "CopyProfile", "true")
    if config.owner:
        _text(specialize_shell, "RegisteredOwner", config.owner)
    if config.organization:
        _text(specialize_shell, "RegisteredOrganization", config.organization)
    oobe = ET.SubElement(root, "settings", {"pass": "oobeSystem"})
    international = _component(oobe, "Microsoft-Windows-International-Core", architecture)
    for tag, value in (("InputLocale", config.input_locale), ("SystemLocale", config.system_locale), ("UILanguage", config.ui_language), ("UserLocale", config.user_locale)):
        _text(international, tag, value)
    shell = _component(oobe, "Microsoft-Windows-Shell-Setup", architecture)
    options = ET.SubElement(shell, "OOBE")
    _text(options, "HideEULAPage", str(config.hide_eula).lower())
    if context.supports_wireless_oobe:
        _text(options, "HideWirelessSetupInOOBE", str(config.hide_wireless).lower())
    _text(options, "ProtectYourPC", config.protect_your_pc)
    if context.supports_online_accounts and config.hide_online_accounts:
        _text(options, "HideOnlineAccountScreens", "true")
    if context.supports_local_account_screen and config.hide_local_account_screen:
        _text(options, "HideLocalAccountScreen", "true")
    _text(shell, "TimeZone", config.time_zone)
    if config.uses_local_account():
        _add_local_account(shell, config)
    if config.wallpaper_path:
        if not desktop_background:
            raise ValueError("指定壁纸尚未校验或准备。")
        themes = ET.SubElement(shell, "Themes")
        _text(themes, "ThemeName", "JY Sysprep Custom")
        _text(themes, "DesktopBackground", desktop_background)
    _indent(root)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode")


def generate(context, config):
    desktop_background = None
    if config.wallpaper_path:
        from sysprep.wallpaper import prepare_wallpaper
        desktop_background = prepare_wallpaper(config.wallpaper_path, test_only=config.test_only)
    setup_background_id = None
    if config.setup_background_path:
        from sysprep.setup_background import prepare_background
        setup_background_id = prepare_background(config.setup_background_path, test_only=config.test_only)
    if config.test_only and config.uses_local_account():
        # The desktop copy is only for review, and CopyProfile would hand the
        # Administrator desktop to every new user: never put the password in it.
        from dataclasses import replace
        from sysprep.answer_file import TEST_PASSWORD
        config = replace(config, admin_password=TEST_PASSWORD)
    xml = create_xml(context, config, desktop_background, setup_background_id)
    if config.test_only and config.uses_local_account():
        xml = xml.replace("?>\n", "?>\n<!-- 测试文件：账户密码已替换为占位文字，请勿用于实际部署。 -->\n", 1)
    if config.test_only:
        safe_family = "".join(char if char.isalnum() else "-" for char in context.family).strip("-")
        target = Path.home() / "Desktop" / f"JY-Sysprep-{safe_family}-unattend.xml"
    else:
        target = sysprep_directory() / "unattend.xml"
    write_unattend(xml, target, private=not config.test_only)
    return str(target)
