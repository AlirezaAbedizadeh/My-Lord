"""Keyboard-accessible folding of actual controller tool results in the Tk log."""
import re
import tkinter as tk
from tkinter import ttk


class OperationLog:
    def __init__(self, widget):
        self.widget = widget
        self.sequence = 0
        style = ttk.Style(widget)
        style.configure("Operation.TButton", anchor="w", padding=(2, 1),
                        background="#182126", foreground="#d8dfdf",
                        font=("Cascadia Mono", 9))
        style.map("Operation.TButton", background=[("active", "#303b42")])

    def display(self, text, tag):
        if not text:
            return
        log = self.widget
        follow = log.yview()[1] >= .999
        log.configure(state="normal")
        log.insert("end", text, tag)
        log.configure(state="disabled")
        if follow:
            log.see("end")

    def result(self, tool, text, elapsed_seconds=None, returncode=None):
        log = self.widget
        self.sequence += 1
        tag = f"result_{self.sequence}"
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        issue = (returncode not in (None, 0) or
                 re.match(r"(?:RUN FAILED|ERROR|ESCALATION|BLOCKED|PAUSED|FAIL)", first, re.I))
        path = re.search(r"`([^`]+)`", first)
        summary = path.group(1) if path and first.startswith("RUN OK") else first
        passed = sum(line.startswith("PASS:") for line in text.splitlines())
        failed = sum(line.startswith(("FAIL:", "ERROR:")) for line in text.splitlines())
        title = f"{tool}  ·  {summary[:95]}" if summary else tool
        if passed:
            title += f"  ·  {passed} passed"
        if failed:
            title += f"  ·  {failed} failed"
        if returncode not in (None, 0):
            title += f"  ·  exit {returncode}"
        if isinstance(elapsed_seconds, (int, float)):
            title += f"  ·  {elapsed_seconds:.1f} s"
        expanded = bool(issue)
        button = ttk.Button(log, style="Operation.TButton", takefocus=True)
        def refresh():
            button.configure(text=("▾ " if expanded else "▸ ") + title)
            log.tag_configure(tag, elide=not expanded)
        def toggle():
            nonlocal expanded
            expanded = not expanded
            refresh()
        button.configure(command=toggle)
        button.bind("<Return>", lambda _: (toggle(), "break")[1])
        button.bind("<space>", lambda _: (toggle(), "break")[1])
        follow = log.yview()[1] >= .999
        log.configure(state="normal")
        if log.index("end-1c").split(".")[1] != "0":
            log.insert("end", "\n")
        log.window_create("end", window=button)
        log.insert("end", "\n")
        log.insert("end", text.rstrip("\n") + "\n", tag)
        log.configure(state="disabled")
        refresh()
        if follow:
            log.see("end")

