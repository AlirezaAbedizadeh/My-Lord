"""Keyboard and mouse completion for the court entry."""

import tkinter as tk
from tkinter import ttk

from ..slash_commands import slash_completions


class SlashMenu:
    def __init__(self, entry, format_text, on_change):
        self.entry = entry
        self.format_text = format_text
        self.on_change = on_change
        self.items = []
        self.navigated = False
        self.value = tk.StringVar(master=entry)
        entry.configure(textvariable=self.value)

        self.window = tk.Toplevel(entry)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.transient(entry.winfo_toplevel())
        self.listbox = tk.Listbox(self.window, bg="#171c21", fg="#e0e4e8",
                                  selectbackground="#6c5632", selectforeground="#ffffff",
                                  font=("Cascadia Mono", 10), activestyle="none", bd=0,
                                  highlightthickness=1, highlightcolor="#8d7449",
                                  highlightbackground="#56504a", exportselection=False)
        self.listbox.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(self.window, command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.configure(yscrollcommand=scrollbar.set)
        self.listbox.bind("<Button-1>", self._click)
        self.value.trace_add("write", self._changed)
        for key in ("Left", "Right", "Home", "End"):
            entry.bind(f"<KeyRelease-{key}>", self.refresh, add="+")
        entry.bind("<FocusOut>", lambda _event: self.hide(), add="+")
        entry.bind("<Escape>", lambda _event: self.hide())
        entry.bind("<Tab>", lambda _event: self.accept())
        self.refresh_id = None
        self.dismissed_text = None

    def _changed(self, *_args):
        if self.refresh_id is None:
            self.refresh_id = self.entry.after_idle(self.refresh)

    def refresh(self, _event=None):
        self.refresh_id = None
        self.on_change()
        value = self.value.get()
        if value == self.dismissed_text:
            return
        self.dismissed_text = None
        before = value[:self.entry.index("insert")]
        items = list(slash_completions(before))
        if not items:
            return self.hide()
        if items == self.items:
            return
        self.items = items
        self.navigated = False
        self.listbox.delete(0, "end")
        for value, description, _replace in items:
            row = f"  {value:<17} {self.format_text(description)}" if description else f"  {value}"
            self.listbox.insert("end", row)
        self.listbox.configure(height=min(len(items), 8))
        self.listbox.selection_set(0)
        self.listbox.see(0)
        self.window.update_idletasks()
        x = self.entry.winfo_rootx()
        y = self.entry.winfo_rooty() - self.window.winfo_reqheight() - 4
        self.window.geometry(f"{self.entry.winfo_width()}x{self.window.winfo_reqheight()}{x:+d}{y:+d}")
        self.window.deiconify()
        self.window.lift()

    def hide(self):
        self.items = []
        self.navigated = False
        self.window.withdraw()

    def move(self, delta):
        if not self.items:
            return False
        selected = self.listbox.curselection()
        index = ((selected[0] if selected else 0) + delta) % len(self.items)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index)
        self.listbox.see(index)
        self.navigated = True
        return True

    def accept(self, index=None):
        if not self.items:
            return None
        selected = self.listbox.curselection()
        value, _description, replace = self.items[index if index is not None else selected[0]]
        cursor = self.entry.index("insert")
        self.entry.delete(cursor - replace, cursor)
        self.entry.insert(cursor - replace, value)
        self.entry.icursor(cursor - replace + len(value))
        self.dismissed_text = self.value.get()
        self.hide()
        self.entry.focus_set()
        return "break"

    def _click(self, event):
        return self.accept(self.listbox.nearest(event.y))
