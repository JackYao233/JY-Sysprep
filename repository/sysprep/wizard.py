import getpass
from copy import deepcopy
from pathlib import Path
from core.version import DISPLAY_VERSION as VERSION

from sysprep.config import SysprepConfig, valid_computer_name
from sysprep.settings_file import SUFFIX, load_settings, location_note, save_settings
from sysprep.spotlight import supports_spotlight
from sysprep.wallpaper import read_wallpaper


def _choose(prompt, choices, default):
    while True:
        value = input(f"{prompt} ({'/'.join(choices)}) [{default}]: ").strip().lower()
        if not value:
            return default
        if value in choices:
            return value
        print("请输入列出的选项。")


def _yes_no(prompt, default=False):
    return _choose(prompt, ("y", "n"), "y" if default else "n") == "y"


def _text(prompt, default=""):
    value = input(f"{prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    return value or default


def _computer_name(value):
    if not valid_computer_name(value):
        raise ValueError("计算机名必须为 1–15 个字节，只能包含字母、数字和连字符，且不能全为数字。")
    return value


def _catalog_choice(prompt, choices, current):
    if not choices:
        raise ValueError("{}的系统选项读取失败，请检查日志。".format(prompt))
    print("\n" + prompt)
    for index, (code, label) in enumerate(choices, 1):
        print("{}{}. {}".format("* " if code == current else "  ", index, label))
    by_id = dict(choices)
    while True:
        value = input("输入编号或 Windows 标识；回车保留 [{}]：".format(current)).strip()
        if not value and current in by_id:
            return current
        if value in by_id:
            return value
        if value.isdigit() and 1 <= int(value) <= len(choices):
            return choices[int(value) - 1][0]
        print("请选择列表中的编号或标识。")


def _import_settings(config, context, settings):
    while True:
        path = input("导入配置方案（输入文件路径；回车跳过）：").strip().strip('"')
        if not path:
            return config
        try:
            loaded, notes = load_settings(path, config, context, settings)
        except (OSError, ValueError) as error:
            print(error)
            continue
        print("已导入，下面各项的默认值来自方案，请逐项核对。")
        for note in notes + [location_note(path, loaded)]:
            if note:
                print("- " + note)
        return loaded


def _offer_save(config, context):
    while True:
        path = input("保存为配置方案（输入文件路径；回车跳过）：").strip().strip('"')
        if not path:
            return
        if not path.lower().endswith(SUFFIX):
            path += SUFFIX
        try:
            if Path(path).exists() and not _yes_no("文件已存在，是否覆盖？", False):
                continue
            print("已保存到：{}（不含账户密码，也不记录测试模式）".format(save_settings(path, config, context)))
            note = location_note(path, config)
            if note:
                print(note)
            return
        except (OSError, ValueError) as error:
            print("没有保存：{}".format(error))


def collect_configuration(context, config=None):
    title = getattr(context, "interface_title", "JY Sysprep {}".format(VERSION))
    print("\n===== {} 文本配置向导 =====".format(title))
    print(f"检测到系统：{context.family}")
    print("回车使用默认值；Ctrl+C 取消配置。")
    settings = getattr(context, "regional_settings", None)
    if settings is None:
        from osdetect.regional import read_regional_settings
        settings = read_regional_settings()
    config = deepcopy(config) if config is not None else SysprepConfig.from_regional_settings(settings)
    config = _import_settings(config, context, settings)
    print("\n--- 1/5 基本设置 ---")
    config.test_only = _yes_no("测试模式？仅生成应答文件，不执行 Sysprep", config.test_only)
    config.mode = _choose("封装后的启动模式", ("audit", "oobe"), config.mode)
    config.completion_action = _choose("Sysprep 完成后的动作", ("shutdown", "reboot", "quit"), config.completion_action)
    while True:
        try:
            config.computer_name = _computer_name(_text("计算机名（* 表示自动生成）", config.computer_name))
            break
        except ValueError as error:
            print(error)
    config.time_zone = _catalog_choice("时区", settings["choices"]["time_zone"], config.time_zone)
    while True:
        raw = input("部署准备背景图（实验性；回车保留，- 清除） [{}]：".format(config.setup_background_path or "未指定")).strip().strip('"')
        background = "" if raw == "-" else (raw or config.setup_background_path)
        try:
            if background:
                read_wallpaper(background)
            config.setup_background_path = background
            break
        except (OSError, ValueError) as error:
            print(error)
    print("\n--- 2/5 语言和区域 ---")
    for field, label in (("input_locale", "输入法区域"), ("system_locale", "系统区域"),
                         ("ui_language", "显示语言"), ("user_locale", "用户区域")):
        setattr(config, field, _catalog_choice(label, settings["choices"][field], getattr(config, field)))
    print("\n--- 3/5 OOBE 选项 ---")
    config.hide_eula = _yes_no("隐藏许可条款页面？", config.hide_eula)
    if supports_spotlight(context):
        print("聚焦策略支持依系统版本授权；专业版/家庭版效果需实测。取消不撤销已有策略。")
        config.disable_spotlight = _yes_no("禁用 Windows 聚焦（当前及后续新用户）？", config.disable_spotlight)
    else:
        config.disable_spotlight = False
    while True:
        raw = input("默认壁纸图片路径（JPG/PNG/BMP；回车保留，输入 - 清除） [{}]：".format(config.wallpaper_path or "未指定")).strip().strip('"')
        candidate = "" if raw == "-" else (raw or config.wallpaper_path)
        try:
            if candidate:
                read_wallpaper(candidate)
            config.wallpaper_path = candidate
            break
        except (OSError, ValueError) as error:
            print(error)
    if context.supports_wireless_oobe:
        config.hide_wireless = _yes_no("隐藏无线网络设置页面？", config.hide_wireless)
    if context.supports_online_accounts:
        config.hide_online_accounts = _yes_no("隐藏在线账户页面？", config.hide_online_accounts)
    if context.supports_local_account_screen:
        config.hide_local_account_screen = _yes_no("隐藏 Server 管理员账户页面？", config.hide_local_account_screen)
    config.protect_your_pc = 1 if _yes_no("启用推荐的保护设置？", config.protect_your_pc == 1) else 3
    config.owner = _text("注册所有者（可留空）", config.owner)
    config.organization = _text("组织名称（可留空）", config.organization)
    print("\n--- 4/5 账户设置 ---")
    config.copy_profile = _yes_no("将审核模式内置 Administrator 配置应用到后续新用户？", config.copy_profile)
    if _yes_no("创建本地管理员账户？", bool(config.admin_username)):
        config.admin_username = _text("管理员账户名", config.admin_username or "")
        while not config.admin_username:
            print("账户名不能为空。")
            config.admin_username = _text("管理员账户名")
        print("账户密码会以明文写入应答文件，只有管理员可读取；封装成功后自动删除该文件。测试模式的文件不含真实密码。")
        config.admin_password = getpass.getpass("管理员密码（终端中隐藏输入）： ")
        while not config.admin_password:
            print("密码不能为空。")
            config.admin_password = getpass.getpass("管理员密码： ")
        config.auto_logon = _yes_no("首次启动时自动登录该账户？", config.auto_logon)
        if config.auto_logon:
            while True:
                raw = _text("自动登录次数", str(config.auto_logon_count))
                if raw.isdigit() and int(raw) > 0:
                    config.auto_logon_count = int(raw)
                    break
                print("请输入大于 0 的整数。")
    else:
        config.admin_username = None
        config.admin_password = None
        config.auto_logon = False
    print("\n--- 5/5 确认配置 ---")
    print(format_configuration_summary(config, context))
    _offer_save(config, context)
    action = "生成测试应答文件" if config.test_only else "生成应答文件并执行 Sysprep"
    return config if _yes_no(f"确认{action}？", False) else None


def format_configuration_summary(config, context):
    actions = {"shutdown": "关机", "reboot": "重启", "quit": "退出"}
    def yes_no(value):
        return "是" if value else "否"

    lines = [
        f"运行方式：{'测试模式（仅生成应答文件）' if config.test_only else '正式执行 Sysprep /generalize'}",
        f"封装后启动模式：{config.mode}",
        f"完成后动作：{actions.get(config.completion_action, config.completion_action)}",
        "引导保护：正式封装前备份 BCD；多系统环境先核对当前引导再关机/重启",
        f"计算机名：{config.computer_name}",
        f"时区：{config.time_zone}",
        f"输入法区域：{config.input_locale}",
        f"系统区域：{config.system_locale}",
        f"显示语言：{config.ui_language}",
        f"用户区域：{config.user_locale}",
        f"隐藏许可条款：{yes_no(config.hide_eula)}",
        f"保护设置：{config.protect_your_pc}",
        f"注册所有者：{config.owner or '未设置'}",
        f"组织：{config.organization or '未设置'}",
        f"本地管理员账户：{config.admin_username or '不创建'}",
        f"自动登录：{yes_no(config.auto_logon)}",
        f"继承 Administrator 用户配置：{yes_no(config.copy_profile)}（默认用户模板）",
        "默认壁纸：{}".format(config.wallpaper_path or "不指定，保留原有行为"),
        "部署准备背景图：{}".format(config.setup_background_path or "不启用，使用 Windows 原画面"),
    ]
    for capability, label, value in (
        ("supports_wireless_oobe", "隐藏无线网络设置", config.hide_wireless),
        ("supports_online_accounts", "隐藏在线账户页面", config.hide_online_accounts),
        ("supports_local_account_screen", "隐藏 Server 管理员账户页面", config.hide_local_account_screen),
    ):
        if getattr(context, capability, False):
            lines.append(f"{label}：{yes_no(value)}")
    if config.auto_logon:
        lines.append(f"自动登录次数：{config.auto_logon_count}")
    if supports_spotlight(context):
        lines.append("禁用 Windows 聚焦：{}（正式执行时应用；专业版/家庭版需实测）".format(yes_no(config.disable_spotlight)))
    if getattr(context, "family", None) == "Windows 11" and config.copy_profile:
        lines.append("任务栏继承：自动保留已识别的空布局；非空/未知格式暂不迁移，保留已有布局策略")
    return "\n".join(lines)
