"""Display localized labels while retaining Windows IDs in configuration vars."""
import tkinter as tk
from tkinter import ttk


class ChoiceCombo(ttk.Combobox):
    def __init__(self, parent, variable, choices, **kwargs):
        self.raw_variable = variable
        self.by_id = dict(choices)
        self.by_label = {label: code for code, label in choices}
        self.display_variable = tk.StringVar(master=parent)
        super().__init__(parent, textvariable=self.display_variable,
                         values=[label for code, label in choices], state="readonly", height=18, **kwargs)
        self._trace = variable.trace_add("write", self._refresh_label)
        self.bind("<<ComboboxSelected>>", self._selected)
        # Tk changes the choice when the wheel turns above a closed list; here the wheel scrolls the page.
        self.unbind_class("TCombobox", "<MouseWheel>")
        self._refresh_label()

    def _refresh_label(self, *args):
        value = self.raw_variable.get()
        self.display_variable.set(self.by_id.get(value, value))

    def _selected(self, event=None):
        self.raw_variable.set(self.by_label[self.display_variable.get()])

    def destroy(self):
        self.raw_variable.trace_remove("write", self._trace)
        super().destroy()
