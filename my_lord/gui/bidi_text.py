"""Visual bidirectional layout for the court's Tk widgets."""
import tkinter as tk
from tkinter import font
from unicodedata import bidirectional

try:
    from arabic_reshaper import ArabicReshaper
    from bidi import algorithm
except ImportError:
    algorithm = None
    reshaper = None
else:
    reshaper = ArabicReshaper({"support_ligatures": False, "delete_harakat": False,
                               "shift_harakat_position": True})


def right_to_left(text):
    for char in text:
        direction = bidirectional(char)
        if direction in {"L", "R", "AL"}:
            return direction != "L"
    return False


def visual_chars(text, rtl):
    """Return (display glyph, source offset) pairs, preserving styling offsets."""
    fallback = list(zip(text, range(len(text))))
    if algorithm is None or not any(bidirectional(c) in {"R", "AL"} for c in text):
        return fallback
    shaped = reshaper.reshape(text)
    # Reshaping can suppress joining controls or shift vowel marks.
    source = [i for i, char in enumerate(text) if char != "\u200d"]
    if len(shaped) != len(source):
        return fallback
    storage = algorithm.get_empty_storage()
    storage["base_level"] = int(rtl)
    storage["base_dir"] = "R" if rtl else "L"
    try:
        algorithm.get_embedding_levels(shaped, storage)
        for char, index in zip(storage["chars"], source):
            char["source"] = index
        algorithm.explicit_embed_and_overrides(storage)
        algorithm.resolve_weak_types(storage)
        algorithm.resolve_neutral_types(storage, False)
        algorithm.resolve_implicit_levels(storage, False)
        algorithm.reorder_resolved_levels(storage, False)
        algorithm.apply_mirroring(storage, False)
    except AssertionError:
        return fallback
    return [(char["ch"], char["source"]) for char in storage["chars"]]


class BidiEntry:
    """Draw a shaped view over the logical Entry while keeping native text input."""

    def __init__(self, entry):
        self.entry = entry
        self.font = font.Font(root=entry, font=entry.cget("font"))
        self.view = tk.Canvas(entry.master, highlightthickness=0, bd=0,
                              bg=entry.cget("bg"), cursor="xterm")
        self.carets = []
        self.drag_start = None
        self.pending = None
        for event in ("<KeyRelease>", "<FocusIn>", "<FocusOut>", "<Configure>"):
            entry.bind(event, self.schedule, add="+")
        for event in ("<<Paste>>", "<<Cut>>", "<<Selection>>"):
            entry.bind(event, self.schedule, add="+")
        self.view.bind("<Button-1>", self._point)
        self.view.bind("<B1-Motion>", self._drag)
        self.view.bind("<MouseWheel>", lambda event: "break")

    def schedule(self, _event=None):
        if self.pending is None:
            self.pending = self.entry.after_idle(self.refresh)

    def refresh(self):
        self.pending = None
        entry = self.entry
        text = entry.get()
        rtl = right_to_left(text)
        entry.configure(justify="right" if rtl else "left")
        # English base paragraphs with embedded Persian still need shaping.
        if not any(bidirectional(char) in {"R", "AL"} for char in text):
            self.view.place_forget()
            return
        glyphs = visual_chars(text, rtl)
        if not glyphs:
            self.view.place_forget()
            return
        self.view.place(in_=entry, relwidth=1, relheight=1)
        tk.Misc.tkraise(self.view)
        self.view.delete("all")
        width, height = entry.winfo_width(), entry.winfo_height()
        display = "".join(char for char, _ in glyphs)
        positions = [0]
        for char in display:
            positions.append(positions[-1] + self.font.measure(char))
        caret_index = entry.index("insert")
        self.carets = [None] * (len(text) + 1)
        for i, (_char, source) in enumerate(glyphs):
            reverse = bidirectional(text[source]) in {"R", "AL"}
            self.carets[source] = positions[i + int(reverse)]
            if self.carets[source + 1] is None:
                self.carets[source + 1] = positions[i + int(not reverse)]
        cursor = 0
        for i, point in enumerate(self.carets):
            cursor = cursor if point is None else point
            self.carets[i] = cursor
        caret = self.carets[caret_index]
        origin = width - positions[-1] - 4 if rtl else 4
        origin = max(4 - caret, min(width - 4 - caret, origin))
        self.carets = [origin + point for point in self.carets]
        selection = (entry.index("sel.first"), entry.index("sel.last")) if entry.selection_present() else (-1, -1)
        for i, (char, source) in enumerate(glyphs):
            x = origin + positions[i]
            if selection[0] <= source < selection[1]:
                self.view.create_rectangle(x, 3, origin + positions[i + 1], height - 3,
                                           fill="#504328", outline="")
            self.view.create_text(x, height / 2, text=char, font=self.font,
                                  fill=entry.cget("fg"), anchor="w")
        if entry.focus_get() is entry:
            x = self.carets[caret_index]
            self.view.create_line(x, 7, x, height - 7, fill=entry.cget("insertbackground"), width=2)

    def _nearest(self, x):
        return min(range(len(self.carets)), key=lambda index: abs(self.carets[index] - x))

    def _point(self, event):
        self.entry.focus_set()
        self.drag_start = self._nearest(event.x)
        self.entry.icursor(self.drag_start)
        self.entry.selection_clear()
        self.schedule()

    def _drag(self, event):
        end = self._nearest(event.x)
        self.entry.selection_range(min(end, self.drag_start), max(end, self.drag_start))
        self.entry.icursor(end)
        self.schedule()
