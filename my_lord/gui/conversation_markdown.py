"""Render conversation messages into a Tk text widget."""
import webbrowser
from itertools import groupby
from tkinter import font
from unicodedata import bidirectional
from .bidi_text import right_to_left, visual_chars

try:
    from markdown_it import MarkdownIt
except ImportError:
    MarkdownIt = None


class ConversationMarkdown:
    def __init__(self, widget):
        self.widget = widget
        self.link_count = 0
        self.parser = (MarkdownIt("commonmark", {"html": False, "breaks": True})
                       .enable(["table", "strikethrough"]) if MarkdownIt else None)
        base = font.Font(root=widget, font=widget.cget("font"))
        self.base_font = base
        self.fonts = []
        for name, options in {
            "role": {"weight": "bold"},
            "strong": {"weight": "bold"},
            "em": {"slant": "italic"},
            "strong_em": {"weight": "bold", "slant": "italic"},
            "h1": {"weight": "bold", "size": base.cget("size") + 4},
            "h2": {"weight": "bold", "size": base.cget("size") + 2},
            "heading": {"weight": "bold"},
        }.items():
            face = base.copy()
            face.configure(**options)
            self.fonts.append(face)
            widget.tag_configure("md_" + name, font=face)
        widget.tag_configure("md_code", background="#20282e", foreground="#e6c997")
        widget.tag_configure("md_code_block", background="#20282e", lmargin1=12,
                             lmargin2=12, rmargin=12)
        widget.tag_configure("md_quote", lmargin1=16, lmargin2=16, foreground="#a5b6be")
        widget.tag_configure("md_link", underline=True, foreground="#8cc6dd")
        widget.tag_configure("md_s", overstrike=True)
        widget.tag_configure("md_rtl", justify="right")

    def append(self, role, message, tag):
        widget = self.widget
        at_bottom = widget.yview()[1] >= .999
        widget.configure(state="normal")
        try:
            widget.insert("end", role + "\n", (tag, "md_role"))
            if self.parser is None:
                for line in message.splitlines():
                    self._line([(char, (tag,)) for char in line])
            else:
                self._render(self.parser.parse(message), tag)
            widget.insert("end", "\n", (tag,))
            if at_bottom:
                widget.see("end")
        finally:
            widget.configure(state="disabled")

    def _render(self, tokens, tag):
        block_tags = []
        list_counters = []
        table_column = 0
        table_widths = []
        cell_start = 0
        line = []

        def write(text, *inline_tags):
            tags = (tag, *block_tags, *inline_tags)
            for offset, part in enumerate(text.split("\n")):
                if offset:
                    self._line(line, tags)
                    line.clear()
                line.extend((char, tags) for char in part)

        for index, token in enumerate(tokens):
            kind = token.type
            if kind == "inline":
                self._inline(token.children, write)
            elif kind in {"fence", "code_block"}:
                write(token.content.rstrip("\n") + "\n", "md_code", "md_code_block")
                write("\n")
            elif kind == "heading_open":
                block_tags.append("md_" + (token.tag if token.tag in {"h1", "h2"} else "heading"))
            elif kind == "heading_close":
                write("\n\n")
                block_tags.pop()
            elif kind == "blockquote_open":
                block_tags.append("md_quote")
            elif kind == "blockquote_close":
                block_tags.pop()
            elif kind in {"bullet_list_open", "ordered_list_open"}:
                start = token.attrGet("start")
                list_counters.append((int(start) if start is not None else 1)
                                     if kind == "ordered_list_open" else None)
            elif kind in {"bullet_list_close", "ordered_list_close"}:
                list_counters.pop()
                if not list_counters:
                    write("\n")
            elif kind == "list_item_open":
                number = list_counters[-1]
                marker = "•" if number is None else f"{number}."
                write("  " * (len(list_counters) - 1) + marker + " ")
                if number is not None:
                    list_counters[-1] += 1
            elif kind == "paragraph_close":
                write("\n" if list_counters else "\n\n")
            elif kind == "table_open":
                table_widths = self._table_widths(tokens, index + 1)
            elif kind == "tr_open":
                table_column = 0
            elif kind in {"th_open", "td_open"}:
                if table_column:
                    gap = max(0, table_widths[table_column - 1] - len(line) + cell_start)
                    write(" " * gap + "   │   ")
                cell_start = len(line)
                table_column += 1
                if kind == "th_open":
                    block_tags.append("md_strong")
            elif kind == "th_close":
                block_tags.pop()
            elif kind == "tr_close":
                write("\n")
            elif kind == "table_close":
                write("\n")
            elif kind == "hr":
                write("─" * 24 + "\n\n")
        if line:
            self._line(line)

    def _line(self, runs, newline_tags=()):
        text = "".join(char for char, _ in runs)
        code_block = "md_code_block" in newline_tags
        rtl = not code_block and right_to_left(text)
        width = self.widget.winfo_width() - 42
        if not code_block and width > 100 and any(bidirectional(c) in {"R", "AL"} for c in text):
            # Tk wraps already visual text from its left edge. Wrap in logical order
            # first so an Arabic paragraph still reads from its first line downward.
            start = 0
            while self.base_font.measure(text[start:]) > width:
                end = start
                line_width = 0
                space = start
                while end < len(text) and line_width < width:
                    if text[end].isspace():
                        space = end
                    line_width += self.base_font.measure(text[end])
                    end += 1
                split = space if space > start else max(start + 1, end - 1)
                self._visual_line(runs[start:split], rtl, False, newline_tags)
                start = split + int(text[split].isspace()) if split < len(text) else split
            runs = runs[start:]
        self._visual_line(runs, rtl, code_block, newline_tags)

    def _visual_line(self, runs, rtl, code_block, newline_tags):
        text = "".join(char for char, _ in runs)
        glyphs = enumerate(text) if code_block else (
            (offset, char) for char, offset in visual_chars(text, rtl)
        )
        for tags, group in groupby(glyphs, key=lambda pair: runs[pair[0]][1]):
            styled = (*tags, "md_rtl") if rtl else tags
            self.widget.insert("end", "".join(char for _, char in group), styled)
        self.widget.insert("end", "\n", newline_tags)

    @staticmethod
    def _table_widths(tokens, start):
        widths = []
        column = 0
        for token in tokens[start:]:
            if token.type == "table_close":
                break
            if token.type == "tr_open":
                column = 0
            elif token.type == "inline":
                length = sum(len(part.content) for part in token.children
                             if part.type in {"text", "code_inline", "image"})
                if column == len(widths):
                    widths.append(length)
                else:
                    widths[column] = max(widths[column], length)
                column += 1
        return widths

    def _inline(self, tokens, write):
        styles = {"strong": "md_strong", "em": "md_em", "s": "md_s", "link": "md_link"}
        active = []
        for token in tokens:
            kind = token.type
            stem, suffix = kind.rsplit("_", 1) if "_" in kind else (kind, "")
            if stem in styles and suffix == "open":
                active.append(self._link_tags(token.attrGet("href"))
                              if stem == "link" else (styles[stem],))
            elif stem in styles and suffix == "close":
                active.pop()
            elif kind in {"softbreak", "hardbreak"}:
                write("\n", *(tag for group in active for tag in group))
            elif kind in {"text", "code_inline", "image"}:
                tags = tuple(tag for group in active for tag in group)
                if "md_strong" in tags and "md_em" in tags:
                    tags += ("md_strong_em",)
                if kind == "code_inline":
                    write(token.content, *tags, "md_code")
                    continue
                write(token.content, *tags)

    def _link_tags(self, href):
        if not href or not href.lower().startswith(("https://", "http://")):
            return ("md_link",)
        name = f"md_href_{self.link_count}"
        self.link_count += 1
        self.widget.tag_bind(name, "<Button-1>", lambda _event: webbrowser.open(href))
        self.widget.tag_bind(name, "<Enter>", lambda _event: self.widget.configure(cursor="hand2"))
        self.widget.tag_bind(name, "<Leave>", lambda _event: self.widget.configure(cursor=""))
        return "md_link", name
