import tkinter as tk
from tkinter import ttk

from gui.base_page import BasePage
from gui.styles import CARD_BG, TEXT, TEXT_SECONDARY, SUCCESS, DANGER, WARNING, FONT_BODY, FONT_SMALL, FONT_STRONG


class WelcomePage(BasePage):
    def __init__(self, parent, context, preflight_result):
        super().__init__(parent, "JY Sysprep", "环境检测与系统信息")
        self.context = context
        self.preflight = preflight_result
        self._build_content()

    def _build_content(self):
        container = tk.Frame(self, bg=CARD_BG)
        container.pack(fill="both", expand=True, padx=24, pady=16)

        # Problems come first in the readiness section; it explains what to do about each one.
        readiness = sorted((c for c in self.preflight["checks"] if c.get("group")),
                           key=lambda check: (check["ok"], not check["critical"]))
        if readiness:
            section = self.create_section(container, readiness[0]["group"])
            for check in readiness:
                self._add_readiness(section, check)

        preflight_section = self.create_section(container, "环境预检")
        for check in self.preflight["checks"]:
            if check.get("group"):
                continue
            row = ttk.Frame(preflight_section)
            row.pack(fill="x", pady=1)
            icon = "✓" if check["ok"] else "✗"
            color = SUCCESS if check["ok"] else DANGER
            tk.Label(row, text=f" {icon} ", font=FONT_BODY, bg=CARD_BG, fg=color, width=3).pack(side="left")
            tk.Label(row, text=check["name"], font=FONT_BODY, bg=CARD_BG, fg=TEXT).pack(side="left")
            if not check["ok"]:
                tk.Label(row, text=f"  ({check['path']})", font=FONT_SMALL,
                         bg=CARD_BG, fg=DANGER, wraplength=330, justify="left").pack(side="left")

        if self.preflight["passed"]:
            tk.Label(preflight_section, text="预检通过",
                     font=FONT_STRONG,
                     bg=CARD_BG, fg=SUCCESS).pack(anchor="w", pady=(6, 0))
        else:
            failed_names = [c["name"] for c in self.preflight["critical_failed"]]
            tk.Label(preflight_section, text=f"预检未通过：{', '.join(failed_names)}",
                     font=FONT_BODY, bg=CARD_BG, fg=DANGER).pack(anchor="w", pady=(6, 0))

        info_section = self.create_section(container, "系统信息")
        info_items = [
            ("系统类型", self.context.family),
            ("产品名称", self.context.product_name),
            ("版本", self.context.display_version),
            ("Build", self.context.build),
            ("Edition", self.context.edition),
            ("架构", self.context.arch),
            ("NT 版本", self.context.nt_version),
            ("安装类型", self.context.installation_type),
            ("管理员权限", "是" if self.context.is_admin else "否"),
        ]
        for label, value in info_items:
            row = ttk.Frame(info_section)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=f"{label}：", font=FONT_BODY, bg=CARD_BG,
                     fg=TEXT_SECONDARY, width=12, anchor="w").pack(side="left")
            tk.Label(row, text=str(value or "—"), font=FONT_BODY,
                     bg=CARD_BG, fg=TEXT).pack(side="left")

    def _add_readiness(self, section, check):
        icon, color = ("✓", SUCCESS) if check["ok"] else ("✗", DANGER) if check["critical"] else ("!", WARNING)
        row = ttk.Frame(section)
        row.pack(fill="x", pady=1)
        tk.Label(row, text=f" {icon} ", font=FONT_BODY, bg=CARD_BG, fg=color, width=3).pack(side="left")
        tk.Label(row, text=check["name"], font=FONT_BODY, bg=CARD_BG, fg=TEXT).pack(side="left")
        if not check["ok"]:
            tk.Label(row, text="必须处理" if check["critical"] else "提示", font=FONT_SMALL,
                     bg=CARD_BG, fg=color).pack(side="left", padx=(8, 0))
            tk.Label(section, text=check["path"], font=FONT_SMALL, bg=CARD_BG, fg=TEXT,
                     wraplength=560, justify="left", anchor="w").pack(fill="x", padx=(36, 0), pady=(0, 4))
