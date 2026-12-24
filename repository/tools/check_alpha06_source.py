"""Python syntax and in-memory XML contracts only. No application imports,
Windows API calls, GUI creation, file-generation workflows or subprocesses.
"""
import ast
from dataclasses import dataclass
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
from xml.etree import ElementTree as ET

ROOT = Path(__file__).absolute().parents[1]


def definitions(path, namespace):
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    # Application import statements and executable top-level statements are
    # deliberately excluded. Only definitions and literal assignments remain.
    tree.body = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Assign))]
    exec(compile(tree, str(path), "exec"), namespace)
    return namespace


def forbidden(*args, **kwargs):
    raise RuntimeError("Side effects are forbidden in the in-memory check")


def check():
    count = 0
    for folder in ("core", "gui", "osdetect", "sysprep", "utils"):
        for source in (ROOT / folder).rglob("*.py"):
            ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
            count += 1
    ast.parse((ROOT / "single_main.py").read_text(encoding="utf-8"))
    config_class = definitions(ROOT / "sysprep/config.py", {"dataclass": dataclass, "Optional": Optional})["SysprepConfig"]
    namespace = definitions(ROOT / "sysprep/unattend/generator.py",
                            {"ET": ET, "Path": forbidden, "write_unattend": forbidden,
                             "sysprep_directory": forbidden})
    create = namespace["create_xml"]
    config = config_class()
    assert config.test_only is False and config.hide_online_accounts and config.copy_profile
    assert config.disable_spotlight is True and not config.wallpaper_path and not config.setup_background_path
    defaults = dict(time_zone="Pacific Standard Time", input_locale="0409:00000409",
                    system_locale="de-DE", ui_language="en-US", user_locale="en-GB")
    current = config_class.from_regional_settings({"defaults": defaults})
    assert all(getattr(current, name) == value for name, value in defaults.items())
    context = SimpleNamespace(arch="AMD64", supports_wireless_oobe=False,
                              supports_online_accounts=False, supports_local_account_screen=False)
    ns = {"u": "urn:schemas-microsoft-com:unattend"}
    xml = ET.fromstring(create(context, current))
    assert len(xml.findall(".//u:CopyProfile", ns)) == 1
    current.wallpaper_path = 'D:\\图片\\wall & custom.jpg'
    background = r"%WINDIR%\Web\Wallpaper\JY Sysprep\wallpaper-test.jpg"
    xml = ET.fromstring(create(context, current, background))
    assert xml.find("u:settings[@pass='oobeSystem']/u:component/u:Themes/u:ThemeName", ns).text == "JY Sysprep Custom"
    assert xml.find(".//u:DesktopBackground", ns).text == background
    current.copy_profile = False
    assert ET.fromstring(create(context, current, background)).find(".//u:Themes", ns) is not None
    current.wallpaper_path = ""
    assert ET.fromstring(create(context, current)).find(".//u:Themes", ns) is None
    current.copy_profile = True
    xml = ET.fromstring(create(context, current))
    current.setup_background_path = 'D:\\部署图片 & example.png'
    # The image is never started from the answer file: no Deployment component,
    # no command and no path. Only a comment naming the staged folder remains.
    marked = create(context, current, None, "0123456789abcdef0123456789abcdef")
    xml = ET.fromstring(marked)
    assert xml.find(".//u:RunSynchronous", ns) is None and xml.find(".//u:FirstLogonCommands", ns) is None
    assert xml.find("u:settings/u:component[@name='Microsoft-Windows-Deployment']", ns) is None
    assert marked.count("<!-- JY deployment background: 0123456789abcdef0123456789abcdef -->") == 1
    assert "display.exe" not in marked and "Setup\\JY Sysprep" not in marked
    try: create(context, current)
    except ValueError: pass
    else: raise AssertionError("Background selected without a staged folder")
    current.setup_background_path = ""
    plain = create(context, current)
    assert ET.fromstring(plain).find(".//u:RunSynchronous", ns) is None and "JY deployment background" not in plain
    xml = ET.fromstring(create(context, current))
    assert xml.find("u:settings[@pass='specialize']/u:component/u:CopyProfile", ns).text == "true"
    assert xml.find(".//u:LocalAccounts", ns) is None
    assert xml.find(".//u:HideOnlineAccountScreens", ns) is None
    assert xml.find(".//u:TimeZone", ns).text == defaults["time_zone"]
    assert xml.find(".//u:InputLocale", ns).text == defaults["input_locale"]
    current.copy_profile = False
    xml = ET.fromstring(create(context, current))
    assert xml.find(".//u:CopyProfile", ns) is None
    context.supports_online_accounts = True
    assert ET.fromstring(create(context, current)).find(".//u:HideOnlineAccountScreens", ns).text == "true"
    current.hide_online_accounts = False
    assert ET.fromstring(create(context, current)).find(".//u:HideOnlineAccountScreens", ns) is None
    current.admin_username, current.admin_password = "DeployUser", "<xml&password>"
    current.copy_profile = True
    xml = ET.fromstring(create(context, current))
    assert xml.find(".//u:LocalAccount/u:Password/u:Value", ns).text == current.admin_password
    assert len(xml.findall(".//u:CopyProfile", ns)) == 1
    report = dict(sourceFilesParsed=count + 1, pythonSyntax="3.6",
                  inMemoryXmlContractsPassed=True, systemDefaultsMappingPassed=True,
                  wallpaperThemeXmlPassed=True, disableSpotlightDefault=True,
                  setupBackgroundSpecializeXmlPassed=True, setupBackgroundDefaultOff=True,
                  applicationImported=False, applicationExecuted=False,
                  windowsApiCalled=False, subprocessStarted=False,
                  fullTestSuiteExecuted=False, vmRegressionPassed=False)
    (ROOT / "docs/ALPHA-0.6-SOURCE-CHECK.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    check()
