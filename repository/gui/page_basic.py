import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from gui.base_page import BasePage
from gui.choice_combo import ChoiceCombo
from osdetect.regional import fixture_settings
from gui.styles import CARD_BG, TEXT, FONT_BODY, FONT_SMALL
from sysprep.config import valid_computer_name
from sysprep.wallpaper import read_wallpaper


class BasicPage(BasePage):
    def __init__(self, parent, config, regional_settings=None, on_import=None):
        super().__init__(parent, "基本设置", "配置 Sysprep 运行模式")
        self.config = config
        self.on_import = on_import
        self.regional_settings = regional_settings if regional_settings is not None else fixture_settings(config)
        self._build_content()

    def _build_content(self):
        container = tk.Frame(self, bg=CARD_BG)
        container.pack(fill="both", expand=True, padx=24, pady=16)

        if self.on_import:
            saved_section = self.create_section(container, "配置方案（可选）")
            row = ttk.Frame(saved_section)
            row.pack(fill="x")
            ttk.Button(row, text="导入配置方案…", command=self.on_import).pack(side="left")
            tk.Label(row, text="导入以前保存的设置，会替换当前填写的内容；保存在第 6 步。", font=FONT_BODY,
                     bg=CARD_BG, fg=TEXT, justify="left", wraplength=460).pack(side="left", padx=(10, 0))

        section = self.create_section(container, "运行模式")

        self.var_test_only = tk.BooleanVar(value=self.config.test_only)
        cb_test = ttk.Checkbutton(section, text="测试模式（仅生成应答文件，不执行 Sysprep）",
                                   variable=self.var_test_only)
        cb_test.pack(anchor="w", pady=4)

        mode_frame = ttk.Frame(section)
        mode_frame.pack(fill="x", pady=(8, 0))
        tk.Label(mode_frame, text="封装后启动模式：", font=FONT_BODY, bg=CARD_BG, fg=TEXT).pack(side="left")
        self.var_mode = tk.StringVar(value=self.config.mode)
        ttk.Radiobutton(mode_frame, text="审核模式 (Audit)", variable=self.var_mode, value="audit").pack(side="left", padx=(8, 0))
        ttk.Radiobutton(mode_frame, text="OOBE 模式", variable=self.var_mode, value="oobe").pack(side="left", padx=(12, 0))

        action_frame = ttk.Frame(section)
        action_frame.pack(fill="x", pady=(8, 0))
        tk.Label(action_frame, text="完成后动作：", font=FONT_BODY, bg=CARD_BG, fg=TEXT).pack(side="left")
        self.var_action = tk.StringVar(value=self.config.completion_action)
        ttk.Radiobutton(action_frame, text="关机", variable=self.var_action, value="shutdown").pack(side="left", padx=(8, 0))
        ttk.Radiobutton(action_frame, text="重启", variable=self.var_action, value="reboot").pack(side="left", padx=(12, 0))
        ttk.Radiobutton(action_frame, text="退出", variable=self.var_action, value="quit").pack(side="left", padx=(12, 0))

        name_section = self.create_section(container, "计算机名")
        name_frame = ttk.Frame(name_section)
        name_frame.pack(fill="x")
        tk.Label(name_frame, text="计算机名：", font=FONT_BODY, bg=CARD_BG, fg=TEXT).pack(side="left")
        self.var_computer_name = tk.StringVar(value=self.config.computer_name)
        self.entry_name = ttk.Entry(name_frame, textvariable=self.var_computer_name, width=30)
        self.entry_name.pack(side="left", padx=(8, 0))
        tk.Label(name_section, text="输入 * 表示自动生成", font=FONT_SMALL,
                 bg=CARD_BG, fg="#999999").pack(anchor="w", pady=(4, 0))

        tz_section = self.create_section(container, "时区")
        tz_frame = ttk.Frame(tz_section)
        tz_frame.pack(fill="x")
        tk.Label(tz_frame, text="时区：", font=FONT_BODY, bg=CARD_BG, fg=TEXT).pack(side="left")
        self.var_timezone = tk.StringVar(value=self.config.time_zone)
        self.combo_timezone = ChoiceCombo(tz_frame, self.var_timezone,
                                          self.regional_settings["choices"]["time_zone"], width=62)
        self.combo_timezone.pack(side="left", fill="x", expand=True, padx=(8, 0))
        if self.regional_settings["warnings"]:
            ttk.Label(tz_section, text="部分系统选项读取失败，请检查日志后再封装。", wraplength=600).pack(anchor="w")

        background_section = self.create_section(container, "部署准备背景图（实验性，可选）")
        self.var_setup_background = tk.StringVar(value=self.config.setup_background_path)
        row = ttk.Frame(background_section)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=self.var_setup_background, width=35).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="选择图片…", command=self._choose_setup_background).pack(side="left", padx=4)
        ttk.Button(row, text="预览", command=self._preview_setup_background).pack(side="left", padx=4)
        ttk.Button(row, text="清除", command=lambda: self.var_setup_background.set("")).pack(side="left")
        ttk.Label(background_section, text="JPG / PNG / BMP，最大 32 MB。重启后准备阶段尝试显示；进入 OOBE 时退出。\n"
                  "图片等比完整显示，比例不同时留黑边。预览 20 秒，Esc 可关闭。实际准备阶段显示仍需验证。",
                  wraplength=610).pack(anchor="w", pady=4)

    def _choose_setup_background(self):
        selected = filedialog.askopenfilename(parent=self, title="选择部署准备背景图",
                                             filetypes=[("图片", "*.jpg *.jpeg *.png *.bmp"), ("所有文件", "*.*")])
        if selected:
            self.var_setup_background.set(selected)

    def _preview_setup_background(self):
        try:
            source = self.var_setup_background.get().strip()
            if not source:
                raise ValueError("请先选择一张图片。")
            from sysprep.setup_background import preview_image
            preview_image(source)
        except (OSError, ValueError, RuntimeError) as error:
            messagebox.showerror("预览未完成", str(error), parent=self)

    def collect(self):
        background = self.var_setup_background.get().strip()
        if background:
            try:
                read_wallpaper(background)
            except (OSError, ValueError) as error:
                return False, str(error)
        self.config.setup_background_path = background
        name = self.var_computer_name.get().strip()
        if name and not valid_computer_name(name):
            return False, "计算机名必须为 1–15 个字符，只能包含字母、数字和连字符，且不能全为数字。"
        self.config.test_only = self.var_test_only.get()
        self.config.mode = self.var_mode.get()
        self.config.completion_action = self.var_action.get()
        zone = self.var_timezone.get().strip()
        if zone not in dict(self.regional_settings["choices"]["time_zone"]):
            return False, "请选择当前系统支持的时区；读取失败时请检查日志。"
        self.config.time_zone = zone
        self.config.computer_name = name or "*"
        return True, None
