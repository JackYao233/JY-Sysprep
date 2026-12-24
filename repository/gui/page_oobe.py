import tkinter as tk
from tkinter import ttk, filedialog

from gui.base_page import BasePage
from gui.styles import CARD_BG, TEXT, FONT_BODY
from sysprep.spotlight import supports_spotlight
from sysprep.wallpaper import read_wallpaper


class OOBEPage(BasePage):
    def __init__(self, parent, config, context):
        super().__init__(parent, "OOBE 选项", "配置首次启动体验界面")
        self.config = config
        self.context = context
        self._build_content()

    def _build_content(self):
        container = tk.Frame(self, bg=CARD_BG)
        container.pack(fill="both", expand=True, padx=24, pady=16)

        section = self.create_section(container, "隐藏页面")

        self.var_hide_eula = tk.BooleanVar(value=self.config.hide_eula)
        ttk.Checkbutton(section, text="隐藏许可条款页面", variable=self.var_hide_eula).pack(anchor="w", pady=2)

        self.var_hide_wireless = tk.BooleanVar(value=getattr(self.config, "hide_wireless", True))
        self.cb_wireless = ttk.Checkbutton(section, text="隐藏无线网络设置页面", variable=self.var_hide_wireless)
        self.cb_wireless.pack(anchor="w", pady=2)
        if not self.context.supports_wireless_oobe:
            self.cb_wireless.configure(state="disabled")

        self.var_hide_online = tk.BooleanVar(value=getattr(self.config, "hide_online_accounts", False))
        self.cb_online = ttk.Checkbutton(section, text="隐藏在线账户页面", variable=self.var_hide_online)
        self.cb_online.pack(anchor="w", pady=2)
        if not self.context.supports_online_accounts:
            self.cb_online.configure(state="disabled")

        self.var_hide_local = tk.BooleanVar(value=getattr(self.config, "hide_local_account_screen", False))
        self.cb_local = ttk.Checkbutton(section, text="隐藏 Server 管理员账户页面", variable=self.var_hide_local)
        self.cb_local.pack(anchor="w", pady=2)
        if not self.context.supports_local_account_screen:
            self.cb_local.configure(state="disabled")

        spotlight_section = self.create_section(container, "Windows 聚焦")
        self.var_spotlight = tk.BooleanVar(value=self.config.disable_spotlight and supports_spotlight(self.context))
        self.cb_spotlight = ttk.Checkbutton(spotlight_section, text="禁用 Windows 聚焦", variable=self.var_spotlight)
        self.cb_spotlight.pack(anchor="w", pady=2)
        if not supports_spotlight(self.context):
            self.cb_spotlight.configure(state="disabled")
        tk.Label(spotlight_section, text="适用于 Windows 10 1607+ / 11；专业版、家庭版效果需实测。\n正式执行时应用到当前及后续新用户；取消不撤销已有策略。",
                 font=FONT_BODY, bg=CARD_BG, fg=TEXT, justify="left", wraplength=600).pack(anchor="w", pady=4)

        wallpaper_section = self.create_section(container, "默认桌面壁纸（可选）")
        self.var_wallpaper = tk.StringVar(value=self.config.wallpaper_path)
        wallpaper_row = ttk.Frame(wallpaper_section)
        wallpaper_row.pack(fill="x")
        ttk.Entry(wallpaper_row, textvariable=self.var_wallpaper, width=42).pack(side="left", fill="x", expand=True)
        ttk.Button(wallpaper_row, text="选择图片…", command=self._choose_wallpaper).pack(side="left", padx=6)
        ttk.Button(wallpaper_row, text="清除", command=lambda: self.var_wallpaper.set("")).pack(side="left")
        tk.Label(wallpaper_section, text="支持 JPG / PNG / BMP，最大 32 MB。正式执行时保存到 Windows 壁纸目录，\n作为新用户的默认主题背景；不锁定壁纸，用户之后仍可更换。",
                 font=FONT_BODY, bg=CARD_BG, fg=TEXT, justify="left", wraplength=600).pack(anchor="w", pady=4)

        protect_section = self.create_section(container, "保护设置")
        self.var_protect = tk.IntVar(value=1 if self.config.protect_your_pc == 1 else 3)
        ttk.Radiobutton(protect_section, text="启用推荐的保护设置", variable=self.var_protect, value=1).pack(anchor="w", pady=2)
        ttk.Radiobutton(protect_section, text="不启用推荐设置", variable=self.var_protect, value=3).pack(anchor="w", pady=2)

        owner_section = self.create_section(container, "注册信息（可选）")
        row1 = ttk.Frame(owner_section)
        row1.pack(fill="x", pady=3)
        tk.Label(row1, text="注册所有者：", font=FONT_BODY, bg=CARD_BG, fg=TEXT, width=12, anchor="w").pack(side="left")
        self.var_owner = tk.StringVar(value=self.config.owner)
        ttk.Entry(row1, textvariable=self.var_owner, width=30).pack(side="left", padx=(8, 0))

        row2 = ttk.Frame(owner_section)
        row2.pack(fill="x", pady=3)
        tk.Label(row2, text="组织名称：", font=FONT_BODY, bg=CARD_BG, fg=TEXT, width=12, anchor="w").pack(side="left")
        self.var_org = tk.StringVar(value=self.config.organization)
        ttk.Entry(row2, textvariable=self.var_org, width=30).pack(side="left", padx=(8, 0))

    def _choose_wallpaper(self):
        selected = filedialog.askopenfilename(parent=self, title="选择默认桌面壁纸",
                                             filetypes=[("图片", "*.jpg *.jpeg *.png *.bmp"), ("所有文件", "*.*")])
        if selected:
            self.var_wallpaper.set(selected)

    def collect(self):
        wallpaper = self.var_wallpaper.get().strip()
        if wallpaper:
            try:
                read_wallpaper(wallpaper)
            except (OSError, ValueError) as error:
                return False, str(error)
        self.config.wallpaper_path = wallpaper
        self.config.disable_spotlight = self.var_spotlight.get() if supports_spotlight(self.context) else False
        self.config.hide_eula = self.var_hide_eula.get()
        if self.context.supports_wireless_oobe:
            self.config.hide_wireless = self.var_hide_wireless.get()
        if self.context.supports_online_accounts:
            self.config.hide_online_accounts = self.var_hide_online.get()
        if self.context.supports_local_account_screen:
            self.config.hide_local_account_screen = self.var_hide_local.get()
        self.config.protect_your_pc = self.var_protect.get()
        self.config.owner = self.var_owner.get().strip()
        self.config.organization = self.var_org.get().strip()
        return True, None
