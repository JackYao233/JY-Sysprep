import tkinter as tk
from tkinter import ttk
from gui.base_page import BasePage
from gui.choice_combo import ChoiceCombo
from gui.styles import CARD_BG, TEXT, FONT_BODY
from osdetect.regional import fixture_settings


class LocalePage(BasePage):
    def __init__(self, parent, config, regional_settings=None):
        super().__init__(parent, "区域设置", "从当前系统支持的语言、区域及输入法列表中选择")
        self.config = config
        self.regional_settings = regional_settings if regional_settings is not None else fixture_settings(config)
        container = tk.Frame(self, bg=CARD_BG)
        container.pack(fill="both", expand=True, padx=24, pady=16)
        section = self.create_section(container, "语言和区域")
        self.var_input = tk.StringVar(value=config.input_locale)
        self.var_system = tk.StringVar(value=config.system_locale)
        self.var_ui = tk.StringVar(value=config.ui_language)
        self.var_user = tk.StringVar(value=config.user_locale)
        self.entry_input = self._add_row(section, "输入法区域：", self.var_input, "input_locale")
        self.entry_system = self._add_row(section, "系统区域：", self.var_system, "system_locale")
        self.entry_ui = self._add_row(section, "显示语言：", self.var_ui, "ui_language")
        self.entry_user = self._add_row(section, "用户区域：", self.var_user, "user_locale")
        ttk.Label(section, text="默认使用当前系统设置；显示语言仅列出本机可用的语言包。",
                  wraplength=600).pack(anchor="w", pady=(10, 0))
        if self.regional_settings["warnings"]:
            ttk.Label(section, text="部分系统选项读取失败，请检查程序日志。", wraplength=600).pack(anchor="w")

    def _add_row(self, parent, label, variable, field):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=6)
        tk.Label(row, text=label, font=FONT_BODY, bg=CARD_BG, fg=TEXT,
                 width=12, anchor="w").pack(side="left")
        entry = ChoiceCombo(row, variable, self.regional_settings["choices"][field], width=52)
        entry.pack(side="left", fill="x", expand=True, padx=(8, 0))
        return entry

    def collect(self):
        selected = {}
        for field, variable in (("input_locale", self.var_input), ("system_locale", self.var_system),
                                ("ui_language", self.var_ui), ("user_locale", self.var_user)):
            value = variable.get().strip()
            if value not in dict(self.regional_settings["choices"][field]):
                return False, "请选择系统实际支持的语言、区域或输入法；读取失败时请检查日志。"
            selected[field] = value
        for field, value in selected.items():
            setattr(self.config, field, value)
        return True, None
