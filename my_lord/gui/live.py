"""Connect the compact court to Coder's versioned events."""
from __future__ import annotations

import queue
import time
import tkinter as tk
from tkinter import ttk
from collections import deque
from pathlib import Path

from ..i18n import current_text, get_language, set_language, tr
from .bidi_text import BidiEntry, right_to_left, visual_chars
from .conversation_markdown import ConversationMarkdown
from .court import BG, FEEDBACK_WAIT_MS, CourtMock
from .slash_menu import SlashMenu
from .operation_log import OperationLog
from .resource_usage import ram_summary


class LiveCourt(CourtMock):
    def __init__(self, entry_queue, event_queue, on_ready=None, *, format_text=str):
        self.format_text = format_text
        super().__init__(welcome=False)
        self.root.title("My Lord")
        self.root.resizable(True, True)
        self.root.minsize(860, 560)
        self.entry_queue = entry_queue
        self.event_queue = event_queue
        self.live_prompt = None
        self.submitted_prompt_id = None
        self.prompt_buttons = tk.Frame(self.entry.master, bg=BG)
        self.rating_waiting = None
        self.shown_rating_id = None
        self.submitted_rating_id = None
        self.pending_scene = deque()
        self.backend_queue_count = 0
        self.pending_scroll_lifts = 0
        self.visual_hold_until = 0
        self.coder_assigned = False
        self.status = {"text": "", "effort": "low", "rtl": "auto"}
        self.event_hint = ""
        self.event_started_at = time.monotonic()
        self.last_answer = ""
        self.resource_panel_open = False
        self.session_phase = "starting"
        self.session = {"workspace": "—", "planner": "—", "coder": "—", "phase": "starting", "text": ""}
        self.metrics = {"actor": "—", "model": "—", "input_tokens": None,
                        "output_tokens": None, "context_limit": None, "elapsed_seconds": None}
        self.operation_started_at = time.monotonic()
        self._resource_summary = ""
        self.active_actor = "—"
        self.active_operation = tr("آماده", "Ready")
        self.operation_running = False
        self.operation_elapsed = 0.0
        self.project_name = "—"
        self.queue_prompt = None
        self.input_history = deque(maxlen=250)
        self.history_index = 0
        self.history_draft = ""
        self.input_hint = tk.Label(self.root, bg=BG, fg="#9ca8af", anchor="w", padx=14,
                                   font=("Cascadia Mono", 9))
        self.input_hint.pack(fill="x", pady=(0, 5))
        self.bidi_entry = BidiEntry(self.entry)
        self.menu = SlashMenu(self.entry, self.format_text, self._refresh_hint)
        self.entry.bind("<Up>", lambda _event: self._move_input(-1))
        self.entry.bind("<Down>", lambda _event: self._move_input(1))
        self._refresh_hint()
        self.entry.bind("<FocusIn>", lambda _event: self._set_input_focus(True))
        self.entry.bind("<FocusOut>", lambda _event: self._set_input_focus(False))
        self.log.tag_configure("think", foreground="#859195", lmargin1=12, lmargin2=12)
        self.root.protocol("WM_DELETE_WINDOW", self._close_live)
        self.root.after(20, self._poll_live)
        if on_ready:
            on_ready()

    def _submit(self, _event=None):
        # Startup selection is intentionally interactive; loading remains locked.
        if self.session_phase in {"starting", "loading", "error"}:
            return "break"
        if self.menu.navigated:
            return self.menu.accept()
        command = self.entry.get().strip()
        if not command:
            return
        self.entry.delete(0, "end")
        self.menu.hide()
        if not self.input_history or command != self.input_history[-1]:
            self.input_history.append(command)
        self.history_index = len(self.input_history)
        self.history_draft = ""
        low = command.casefold()
        aliases = {"yes": "y", "approve": "y", "بله": "y", "آره": "y",
                   "always": "a", "no": "n", "reject": "n", "نه": "n", "خیر": "n",
                   "skip": "s"}
        answer = aliases.get(low, low)
        choices = self._approval_choices()
        if answer in ("n", "s"):
            answer = "s" if "s" in choices else "n"
        if answer in choices:
            self._send_approval(answer)
        else:
            self._chat("YOU", command, "cmd")
            self._send_input(command)
        return "break"

    def _send_input(self, command):
        if self.rating_waiting:
            prompt_id = self.rating_waiting["prompt_id"]
            parts = command.split()
            verb = parts[0].casefold()
            if verb == "/skip" or (verb == "/rate" and len(parts) == 2
                                   and len(parts[1]) == 1 and parts[1].isdecimal()
                                   and int(parts[1]) <= 5):
                self.submitted_rating_id = prompt_id
            elif verb != "/rate" and self.submitted_rating_id != prompt_id:
                self.submitted_rating_id = prompt_id
                self.entry_queue.put({"type": "input", "text": "/skip"})
        self.entry_queue.put({"type": "input", "text": command})

    def _approval_choices(self):
        if self.live_prompt and self.live_prompt["type"] == "approval":
            return self.live_prompt.get("choices") or ("y", "n")
        return ()

    def _send_approval(self, answer):
        prompt_id = self.live_prompt["prompt_id"]
        if self.submitted_prompt_id == prompt_id:
            return
        self.submitted_prompt_id = prompt_id
        self._chat("YOU", answer, "cmd")
        self.entry_queue.put({"type": "approval_response", "prompt_id": prompt_id,
                              "answer": answer, "approved": answer in ("y", "a")})
        self._refresh_prompt_buttons()
        self.entry.focus_set()

    def _refresh_prompt_buttons(self):
        self.prompt_buttons.pack_forget()
        for child in self.prompt_buttons.winfo_children():
            child.destroy()
        choices = self._approval_choices()
        if not choices or self.submitted_prompt_id == self.live_prompt["prompt_id"]:
            return
        labels = {"y": "Y · Yes", "a": "A · Always", "s": "S · Skip", "n": "N · No"}
        self.prompt_buttons.pack(side="right", padx=(6, 0))
        prompt = self.live_prompt.get("prompt", "").strip()
        action = prompt.splitlines()[0] if prompt else ""
        if action.startswith("[RUN SCRIPT] "):
            action = action.removeprefix("[RUN SCRIPT] ")
        # Share the row with the controls while preserving the complete prompt in Conversation.
        tk.Label(self.prompt_buttons, text=self.format_text(action), bg=BG, fg="#d8b979",
                 wraplength=250, justify="left").pack(side="left", padx=5)
        for answer in choices:
            tk.Button(self.prompt_buttons, text=labels.get(answer, str(answer)),
                      command=lambda value=answer: self._send_approval(value),
                      bg="#22292e", fg="#ecd8a7", activebackground="#474036",
                      activeforeground="#f6eddd", relief="flat", padx=8, pady=5,
                      font=("Cascadia Mono", 9)).pack(side="left", padx=(3, 0))

    def toggle_fullscreen(self, value=None):
        current = bool(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", (not current) if value is None else bool(value))

    def _set_input_focus(self, focused):
        self.entry.configure(highlightthickness=1 if focused else 0,
                             highlightbackground="#c6a765" if focused else "#101418",
                             highlightcolor="#c6a765" if focused else "#101418")

    def _copy_last_answer(self):
        if not self.last_answer:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.last_answer)
        self.root.update()
        self.copy_button.configure(text="Copied")
        self.root.after(1400, lambda: self.copy_button.configure(text="Copy answer"))

    def _toggle_resources(self):
        self.resource_panel_open = not self.resource_panel_open
        self._refresh_header()

    def _refresh_header(self):
        # CourtMock builds the transcript from ``super().__init__`` before
        # LiveCourt has installed its backend state.
        if not hasattr(self, "status"):
            return
        elapsed = (time.monotonic() - self.operation_started_at
                   if self.operation_running else self.operation_elapsed)
        role = self.active_actor.lower()
        model = self.session.get(role) if role in {"planner", "coder"} else None
        role_label = " / ".join(part for part in (role.title(), model) if part and part != "—")
        parts = [role_label, current_text(self.active_operation), f"{elapsed:.0f}s" if self.operation_running else ""]
        m = self.metrics
        seconds, output = m.get("elapsed_seconds"), m.get("output_tokens")
        used, limit = m.get("input_tokens"), m.get("context_limit")
        measured = []
        if seconds and output is not None:
            measured.append(f"{output / seconds:.1f} tok/s avg")
        if limit and used is not None:
            measured.append(f"context {(used + (output or 0)) / limit:.0%}")
        if measured:
            parts.append(f"Last {m.get('actor', '')}: " + " · ".join(measured))
        self.header_status.configure(text=self.format_text(" · ".join(filter(None, parts))))
        workspace = self.session.get("workspace") or "—"
        self.header_context.configure(text=Path(workspace).name or workspace)
        self.resource_panel.configure(text=("▾ Resources   " + self._resource_summary
                                           if self.resource_panel_open else "▸ Resources"))

    @staticmethod
    def _text_pane(parent, background="#0c0f12"):
        widget = tk.Text(parent, bg=background, fg="#d8dcdf", insertbackground="#c6a765",
                         relief="flat", wrap="word", padx=12, pady=8,
                         font=("Cascadia Mono", 10), state="disabled")
        widget.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(parent, orient="vertical", command=widget.yview,
                               style="Dark.Vertical.TScrollbar")
        scroll.pack(side="right", fill="y")
        widget.configure(yscrollcommand=scroll.set)
        return widget

    def _build_transcript(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Dark.Vertical.TScrollbar", background="#252c31", troughcolor="#0c0f12",
                        bordercolor="#0c0f12", arrowcolor="#9ca8af", relief="flat")
        self.header = tk.Frame(self.root, bg="#0c0f12", padx=12, pady=8)
        self.header.pack(fill="x", side="top")
        tk.Label(self.header, text="MY LORD", bg="#0c0f12", fg="#c6a765",
                 font=("Cascadia Mono", 11, "bold")).pack(side="left")
        self.header_status = tk.Label(self.header, text="READY", bg="#0c0f12", fg="#9ca8af",
                                      font=("Cascadia Mono", 9))
        
        self.header_context = tk.Label(self.header, text="workspace — · planner — · coder —",
                                       bg="#0c0f12", fg="#77838a", font=("Cascadia Mono", 8))
        self.header_context.pack(side="left", padx=(14, 0))
        self.resource_panel = tk.Label(self.root, text="▸ Resources", bg="#171c20", fg="#9ca8af",
                                       font=("Cascadia Mono", 9), anchor="w", padx=12, cursor="hand2")
        self.resource_panel.pack(fill="x", side="top")
        self.resource_panel.bind("<Button-1>", lambda _event: self._toggle_resources())
        tk.Button(self.header, text="F11  Full screen", command=self.toggle_fullscreen,
                  bg="#22292e", fg="#d8b979", activebackground="#474036",
                  activeforeground="#f6eddd", relief="flat", padx=7,
                  font=("Cascadia Mono", 8)).pack(side="right", padx=(0, 6))
        self.language_button = tk.Button(
            self.header, text=self._language_button_text(), command=self._toggle_language,
            bg="#22292e", fg="#d8b979", activebackground="#474036",
            activeforeground="#f6eddd", relief="flat", padx=7, font=("Cascadia Mono", 8),
        )
        self.language_button.pack(side="right", padx=(0, 6))
        self.header_status.pack(side="left", fill="x", expand=True, padx=8)
        self.transcript = tk.PanedWindow(self.root, orient="vertical", bg="#484139",
                                         bd=0, sashwidth=4, sashrelief="flat")
        self.transcript.pack(fill="both", expand=True, padx=12, pady=(8, 0))

        def section(title, background, *, conversation=False):
            panel = tk.Frame(self.transcript, bg=background)
            heading = tk.Frame(panel, bg=background)
            heading.pack(fill="x", pady=(4, 0))
            tk.Label(heading, text=title, bg=background, fg="#b6b0a5", anchor="w", padx=12,
                     font=("Cascadia Mono", 9, "bold")).pack(side="left")
            if conversation:
                self.copy_button = tk.Button(heading, text="Copy answer", command=self._copy_last_answer,
                    bg="#22292e", fg="#d8b979", activebackground="#474036",
                    activeforeground="#f6eddd", relief="flat", padx=7,
                    font=("Cascadia Mono", 8))
                self.copy_button.pack(side="right", padx=8)
            body = tk.Frame(panel, bg=background)
            body.pack(fill="both", expand=True)
            self.transcript.add(panel, minsize=90, stretch="always")
            return self._text_pane(body, background)

        self.log = section("LOG", "#0c0f12")
        self.operation_log = OperationLog(self.log)
        self.conversation = section("CONVERSATION", "#101418", conversation=True)
        self.conversation.tag_configure("cmd", foreground="#d8b979")
        self.conversation.tag_configure("lord", foreground="#e4e9e4")
        self.conversation.tag_configure("request", foreground="#a9c7d8")
        self.conversation_markdown = ConversationMarkdown(self.conversation)
        self.root.after_idle(lambda: self.transcript.sash_place(0, 0, int(self.transcript.winfo_height() * .40)))
        self._resource_timer()

    def _resource_timer(self):
        self._resource_summary = ram_summary()
        if hasattr(self, "header_status") and hasattr(self, "status"):
            self._refresh_header()
        self.root.after(1500, self._resource_timer)

    def _chat(self, role, text, tag):
        if text:
            if role == "LORD":
                self.last_answer = text.rstrip()
            self.conversation_markdown.append(role, text.rstrip(), tag)

    def _language_button_text(self):
        text = tr("Language: FA → English", "Language: EN → فارسی")
        return "".join(ch for ch, _ in visual_chars(text, False))

    def _toggle_language(self):
        set_language("en" if get_language() == "fa" else "fa")
        self.language_button.configure(text=self._language_button_text())
        self.menu.dismissed_text = None
        self.menu.refresh()

    def _refresh_hint(self):
        self.bidi_entry.schedule()
        phase = self.session_phase.casefold()
        hints = {
            "starting": tr("نشست در حال آغاز است…", "Starting session..."),
            "loading": tr("مدل‌ها در حال بارگذاری‌اند…", "Loading models..."),
            "error": tr("خطای نشست · گزارش را بررسی کنید", "Session error. Check the log."),
            "ready": tr("درخواست را بنویسید", "Enter a request"),
            "running": tr("در حال اجرا · پیام تازه به صف می‌رود", "Working. New messages go to the queue."),
            "approval": tr("تأیید لازم است", "Approval required"),
            "rating": tr("امتیاز پاسخ: /rate 0..5 یا /skip", "Rate the answer with /rate 0..5 or /skip"),
        }
        if self.live_prompt:
            message = tr("پاسخ تأیید را انتخاب کنید", "Choose an approval response") if self._approval_choices() else tr("پاسخ را بنویسید", "Type your answer")
        elif self.rating_waiting:
            message = tr("فرمان جدید را شروع کنید یا با /rate امتیاز بدهید", "Start a new command or rate this answer with /rate")
        elif self.entry.get().lstrip().startswith("/"):
            message = tr("اجرای دستور · تکمیل با Tab", "Run command. Press Tab to complete.")
        elif phase == "running":
            message = tr(f"ارسال به صف · {self.backend_queue_count} در انتظار", f"Add to queue ({self.backend_queue_count} waiting)")
        elif phase == "selecting":
            message = tr("شمارهٔ مدل را وارد کنید", "Enter a model number")
        elif self.queue_prompt:
            message = tr("فرمان جدید را بنویسید یا با /scrolls پیام صف را اجرا کنید", "Enter a new command or run the next queued message with /scrolls")
        else:
            message = hints.get(phase, tr("شروع فرمان جدید", "Start a new command"))
        rtl = right_to_left(message)
        self.input_hint.configure(
            text="".join(ch for ch, _ in visual_chars(message, rtl)),
            anchor="e" if rtl else "w",
            justify="right" if rtl else "left",
        )
        if hasattr(self, "header_status"):
            self._refresh_header()

    def _move_input(self, delta):
        if self.menu.move(delta):
            return "break"
        end = len(self.input_history)
        if self.history_index == end and delta < 0:
            self.history_draft = self.entry.get()
        index = min(end, max(0, self.history_index + delta))
        if index != self.history_index:
            self.history_index = index
            self.entry.delete(0, "end")
            self.entry.insert(0, self.history_draft if index == end else self.input_history[index])
            self.menu.dismissed_text = self.entry.get()
        return "break"

    def _poll_live(self):
        for _ in range(64):
            try:
                event = self.event_queue.get_nowait()
            except queue.Empty:
                break
            self._apply_event(event)
        self._advance_scene()
        self.root.after(20, self._poll_live)

    def _apply_event(self, event):
        if not isinstance(event, dict) or event.get("v", 1) != 1:
            return
        kind, action = event.get("type"), event.get("action")
        detail = event.get("text", "")
        if kind == "session":
            self.session.update({key: event[key] for key in ("workspace", "planner", "coder", "phase", "text") if key in event})
            self.session_phase = event.get("phase", self.session_phase or "starting")
            self.active_operation = detail or self.session_phase
            self.session["phase"] = self.session_phase
            self.operation_running = self.session_phase == "running"
            if self.operation_running:
                self.operation_started_at = time.monotonic()
            elif self.session_phase in {"ready", "error"}:
                self.operation_elapsed = 0.0
                self.active_operation = tr("آماده", "Ready") if self.session_phase == "ready" else tr("خطا", "Error")
            self._write(f"SESSION · {self.session_phase.upper()} · {event.get('text', '')}\n", "sys")
            self.caption.configure(text=f"SESSION · {self.session_phase.upper()}")
            self._refresh_header()
            if self.session_phase == "error":
                self._chat("REQUEST", event.get("text", "Session failed"), "request")
            self._refresh_hint()
            return
        if kind == "metrics":
            self.metrics = dict(event)
            actor = event.get("actor", "model").upper()
            model = event.get("model", "unknown")
            elapsed = event.get("elapsed_seconds")
            if "input_tokens" in event or "output_tokens" in event:
                usage = f" · {event.get('input_tokens', '—')} in/{event.get('output_tokens', '—')} out"
            else:
                usage = " · usage unavailable"
            self._write(f"METRICS · {actor} · {model}{usage} · {elapsed:.1f}s\n" if isinstance(elapsed, (int, float))
                        else f"METRICS · {actor} · {model}{usage}\n", "sys")
            self._refresh_header()
            return
        if kind == "stage" and action in {"idle", "/stop"}:
            self.session_phase = "ready"
            self.active_actor = ""
            self.active_operation = detail or "Ready"
            self.operation_running = False
            self._refresh_hint()
        if kind == "display":
            if hasattr(self.operation_log, "display"):
                self.operation_log.display(detail, "think" if event.get("channel") == "think" else "sys")
            else:
                self._write(detail, "think" if event.get("channel") == "think" else "sys")
        elif kind == "operation_result":
            if hasattr(self.operation_log, "result"):
                self.operation_log.result(event.get("tool", "operation"), detail,
                                          event.get("elapsed_seconds"), event.get("returncode"))
            else:
                self._write(detail, "sys")
        elif kind == "coder_activity" and event.get("activity") in {"diagnosis", "writing"}:
            self.pending_scene.append(("coder_activity", event))
        elif kind == "answer":
            self.pending_scene.append(("answer", event))
        elif kind == "request":
            self.event_hint = tr("درخواست پاسخ شما را دارد", "Waiting for your response")
            self.active_operation = tr("پاسخ در انتظار شما", "Awaiting your answer")
            self.operation_running = False
            self._refresh_hint()
            self._chat("REQUEST", detail, "request")
        elif kind == "status":
            self.status.update(text=detail, effort=event["effort"], rtl=event["rtl"])
            self.event_hint = detail
            self._refresh_hint()
        elif kind == "accepted" and action == "/intake":
            self.queue_prompt = None
            self.active_operation = tr("پذیرش درخواست", "Accepting request")
            self.operation_running = True
            self.operation_started_at = time.monotonic()
            self.operation_elapsed = 0.0
            self.session_phase = "running"
            self.event_hint = tr("درخواست پذیرفته شد · پیام تازه به صف می‌رود", "Request accepted. New messages go to the queue.")
            self._refresh_hint()
            self.pending_scene.append(("intake", event))
        elif kind == "stage" and action in {"/work", "/retry", "/deliver", "/stop", "think_start", "think_end", "dispatch", "coder_result"}:
            self.active_actor = event.get("actor") or self.active_actor
            self.operation_started_at = time.monotonic()
            self.operation_elapsed = 0.0
            self.active_operation = detail or action.lstrip("/")
            if action in {"/stop", "coder_result", "/deliver"}:
                self.operation_elapsed += time.monotonic() - self.operation_started_at if self.operation_running else 0
                self.operation_running = False
            else:
                if not self.operation_running:
                    self.operation_started_at = time.monotonic()
                self.operation_running = True
            stage_hints = {"/work": tr("در حال انجام کار", "Working"), "/retry": tr("در حال تلاش دوباره", "Retrying"),
                           "/deliver": tr("گزارش آمادهٔ تحویل است", "The report is ready to deliver"), "/stop": tr("توقف درخواست شد", "Stop requested"),
                           "think_start": tr("فرمانده در حال بررسی است", "Planner is reviewing the request"), "think_end": tr("بررسی پایان یافت", "Review complete"),
                           "dispatch": tr("کار به کدنویس واگذار شد", "Task assigned to Coder"), "coder_result": tr("نتیجهٔ کدنویس دریافت شد", "Coder result received")}
            self.event_hint = stage_hints.get(action, detail)
            self._refresh_hint()
            self.pending_scene.append((action.lstrip("/"), event))
        elif kind == "guard" and type(event.get("guard")) is int and action == f"/guard {event['guard']}":
            self.pending_scene.append(("guard", event))
        elif kind in {"approval", "question"}:
            self.live_prompt = event
            # Coder asks while its work assignment is active; otherwise the
            # Lord owns the prompt. Keep the cue tied to the actor waiting.
            self.approval_wait_owner = event.get("actor") or (
                "worker" if self.coder_assigned else "lord"
            )
            self._chat("LORD ASKS", event.get("prompt", detail), "request")
            self.active_operation = tr("تأیید لازم است", "Approval required") if kind == "approval" else tr("پاسخ لازم است", "Answer required")
            self.operation_running = False
            self.event_hint = tr("تأیید لازم است", "Approval required") if kind == "approval" else tr("پاسخ شما لازم است", "Your answer is needed")
            self._refresh_prompt_buttons()
            self._refresh_hint()
            self._scene()
        elif kind == "approval_cleared" and self.live_prompt:
            if self.live_prompt["prompt_id"] == event.get("prompt_id"):
                self.live_prompt = None
                self.approval_wait_owner = None
                self.event_hint = tr("تأیید ثبت شد · کار ادامه می‌یابد", "Approval recorded. Work is continuing.")
                self._refresh_prompt_buttons()
                self._refresh_hint()
                self._scene()
        elif kind == "rating":
            if event.get("accepted"):
                score = event.get("score")
                if type(score) is int and 0 <= score <= 5 and action == f"/rate {score}":
                    estimate = (self.rating_waiting or {}).get("estimate", self.mock_estimate)
                    self.pending_scene.append(("rate", {**event, "estimate": estimate}))
                    self.rating_waiting = None
                    self.session_phase = "ready"
                    self.event_hint = tr("امتیاز شما ثبت شد", "Your rating was recorded")
                    self._refresh_hint()
            else:
                self.rating_waiting = event
                self.event_hint = tr("امتیاز پاسخ: /rate 0..5 یا /skip", "Rate the answer with /rate 0..5 or /skip")
                self._refresh_hint()
                self.pending_scene.append(("rating_prompt", event))
        elif kind == "rating_cleared":
            if self.rating_waiting and self.rating_waiting["prompt_id"] == event.get("prompt_id"):
                self.rating_waiting = None
                self.session_phase = "ready"
                self._refresh_hint()
            self.pending_scene.append(("rating_cleared", event))
        elif kind == "queue":
            self._update_queue(action, event)
            self.event_hint = tr(f"صف به‌روزرسانی شد · {self.backend_queue_count} پیام در صف", f"Queue updated ({self.backend_queue_count} waiting)")
            self._refresh_hint()
        elif kind == "queue_choice":
            choice = (event["count"], event.get("next_text"))
            if choice != self.queue_prompt:
                self.queue_prompt = choice
                self.event_hint = tr("پیام بعدی صف: /scrolls برای اجرا یا /new برای درخواست تازه", "Next queued message: /scrolls to run it or /new for a new request")
                self._refresh_hint()
                self.pending_scene.append(("queue_choice", event))
        elif kind == "close":
            self.root.after(0, self.root.destroy)

    def _advance_scene(self):
        if self.stage == "lord_thinking" and abs(self.lord_x - self.lord_target) <= .006:
            self.lord_target = .52 if self.lord_target == .62 else .62
            self.lord_hand_direction = 1 if self.lord_target > self.lord_x else -1
        if not self.pending_scene or time.monotonic() < self.visual_hold_until:
            return
        kind, event = self.pending_scene[0]
        if kind != "reset" and self.stage not in {"idle", "lord_ready", "lord_thinking", "dispatched", "work", "rating_done"}:
            return
        if kind == "intake" and event.get("source") == "queue" and self.receipt_running:
            return
        self.pending_scene.popleft()
        if kind == "intake":
            self.worker_thinking = self.result_tablet = False
            self.worker_activity = "idle"
            self.coder_assigned = False
            if event.get("source") == "queue":
                self._lift_queue_scroll(event["text"])
            else:
                self._begin_active_job(event["text"])
        elif kind == "think_start":
            self._start_planner_thinking()
        elif kind == "think_end" and self.stage == "lord_thinking":
            self._planner_ready()
        elif kind == "dispatch":
            self.worker_thinking = self.result_tablet = False
            self.worker_activity = "idle"
            self.coder_assigned = True
            self._carry_order_to_worker(event["text"], self.generation)
        elif kind == "work":
            self.worker_thinking = event.get("actor") == "coder"
            self.worker_activity = ("tools" if event.get("actor") == "tool" else
                                    "diagnosis" if self.worker_thinking else "idle")
            if self.stage != "work":
                self._work(cancel=False)
                self.visual_hold_until = time.monotonic() + .45
            if self.worker_thinking:
                self.caption.configure(text="CODER · " + event["text"])
        elif kind == "coder_activity" and self.coder_assigned:
            self.worker_activity = event["activity"]
            self.worker_thinking = event["activity"] == "diagnosis"
            self.visual_hold_until = time.monotonic() + .3
            self._scene()
        elif kind == "coder_result" and self.coder_assigned:
            self.coder_assigned = False
            self.worker_thinking = False
            self.worker_activity = "idle"
            self.result_tablet = True
            self._start_worker_report(self.generation, self._coder_report_received)
        elif kind == "guard":
            self._guard(event["guard"])
        elif kind == "retry":
            self._failure_report()
        elif kind == "deliver":
            self.worker_thinking = self.result_tablet = False
            self.worker_activity = "idle"
            self._lord_carries_report_to_player(self.generation, self._live_report_arrived)
        elif kind == "answer":
            self._chat("LORD", event["text"], "lord")
        elif kind == "queue_choice":
            self._chat("REQUEST", event["text"], "request")
        elif kind == "rating_prompt" and self.stage == "rating_done":
            prompt_id = event["prompt_id"]
            self.shown_rating_id = prompt_id
            if self.rating_waiting is event:
                seconds = FEEDBACK_WAIT_MS // 1000
                self.caption.configure(text=f"REPORT DELIVERED · /rate 0..5 or /skip · {seconds}s")
                self._chat("REQUEST", tr(f"برآورد Coder: {event.get('estimate', self.mock_estimate)}/5. رضایت شما: /rate 0..5 یا /skip", f"Coder estimate: {event.get('estimate', self.mock_estimate)}/5. Rate with /rate 0..5 or /skip."), "request")
                self._later(FEEDBACK_WAIT_MS, self.generation, lambda: self._expire_live_rating(prompt_id))
        elif kind == "rating_cleared" and self.shown_rating_id == event["prompt_id"]:
            self.shown_rating_id = None
            self._finish_unrated()
        elif kind == "rate":
            self.shown_rating_id = None
            self.awaiting_rate = True
            self.mock_estimate = event["estimate"]
            self._rate(event["score"])
        elif kind in {"reset", "stop"}:
            self._settle(reset=kind == "reset")
            if kind == "stop":
                self.sound.clear_dialogue()
                self.sound.play("stop")

    def _think_before_dispatch(self, text, generation):
        # The intake animation is done. The actual model event starts the pacing.
        self._planner_ready()

    def _planner_ready(self):
        self.stage = "lord_ready"
        self.lord_pose = "stand"
        self.lord_target = self.lord_x
        self.worker_pose = "idle"
        self.worker_target = .36
        self.caption.configure(text="LORD · awaiting the next action")
        self._scene()

    def _start_planner_thinking(self):
        self.stage = "lord_thinking"
        self.worker_thinking = False
        self.worker_target = .36
        self.worker_pose = "idle"
        self.lord_pose = "stand"
        self.lord_target = .52 if self.lord_x >= .57 else .62
        self.lord_hand_direction = 1 if self.lord_target > self.lord_x else -1
        self.caption.configure(text="LORD · Planner is thinking")
        self.visual_hold_until = time.monotonic() + .65
        self._scene()

    def _coder_report_received(self):
        self._planner_ready()
        self.caption.configure(text="LORD · receives the coder’s tablet")
        self.visual_hold_until = time.monotonic() + .25

    def _start_active_work(self, text):
        # The order has reached the worker. The actual /work event starts coding.
        self.lord_pose = "stand"
        self.lord_target = .72
        self.worker_pose = "idle"
        self.scroll_owner = "worker"
        self.stage = "dispatched"
        self.caption.configure(text=f"DISPATCHED · {text}")
        self._scene()

    def _live_report_arrived(self):
        self.active_command = None
        self.stage = "rating_done"
        self._open_report_scroll()
        self.caption.configure(text="REPORT DELIVERED")
        self._write("LORD → REPORT DELIVERED TO YOU.\n", "ok")
        self._scene()

    def _expire_live_rating(self, prompt_id):
        if self.shown_rating_id == prompt_id:
            self.entry_queue.put({"type": "rating_timeout", "prompt_id": prompt_id})

    def _update_queue(self, action, event):
        self.backend_queue_count = event["count"]
        if action != "queue add":
            self.queue_prompt = None
        if action == "/reset":
            self.pending_scene.clear()
            self.pending_scene.append(("reset", event))
        elif action == "queue add":
            self.receipt_queue.append(event["text"])
            self._process_next_receipt()
        elif action == "queue pop":
            self.pending_scroll_lifts += 1
        else:
            self.placed_commands = max(
                0, self.backend_queue_count + self.pending_scroll_lifts
                - len(self.receipt_queue) - int(self.receipt_running)
            )

    def _process_next_receipt(self):
        if self.receipt_running or not self.receipt_queue:
            return
        self.receipt_running = True
        self.receipt_queue.pop(0)
        self.queue_transfer = {"start": time.monotonic(), "duration": .26}
        self._later(260, self.generation, lambda: self._finish_scroll_placement(self.generation))

    def _finish_scroll_placement(self, generation):
        if generation != self.generation:
            return
        self.queue_transfer = None
        self.sound.play("handoff")
        self.receipt_running = False
        self.placed_commands = min(
            self.placed_commands + 1, self.backend_queue_count + self.pending_scroll_lifts
        )
        self._process_next_receipt()

    def _lift_queue_scroll(self, text):
        self.active_command = text
        self.awaiting_rate = False
        self.rate_score = None
        self.stage = "pick_scroll"
        self.lord_pose = "stand"
        self.lord_target = .81
        self.scroll_owner = "desk"
        self.caption.configure(text=f"LORD · takes a queued scroll · {text}")
        generation = self.generation

        def lift():
            self.pending_scroll_lifts = max(0, self.pending_scroll_lifts - 1)
            self.placed_commands = max(0, self.placed_commands - 1)
            self._transfer_scroll("desk", "lord", 300, generation,
                                  lambda: self._think_before_dispatch(text, generation))

        self._wait_for_lord(.81, generation, lift)

    def _settle(self, *, reset):
        self._cancel_sequence()
        self.active_command = None
        self.awaiting_rate = False
        self.shown_rating_id = None
        self.stage = "idle"
        self.lord_pose = "stand"
        self.lord_target = .72
        self.worker_pose = "idle"
        self.worker_target = .24
        self.scroll_owner = self.scroll_transfer = self.queue_transfer = None
        self.worker_thinking = self.result_tablet = self.coder_assigned = False
        self.receipt_queue.clear()
        self.receipt_running = False
        self.replacement_x = None
        self.replacement_witness_slot = None
        self.guard_mode = None
        self.witness_reaction_started = None
        self.whisper_started = None
        self.rate_score = None
        if reset:
            self.pending_scroll_lifts = 0
            self.worker_variant = "worker"
        self.placed_commands = self.backend_queue_count + self.pending_scroll_lifts
        self.caption.configure(text="READY · /help")

    def _close_live(self):
        if self.session_phase in {"starting", "selecting", "loading", "error"}:
            self.root.destroy()
            return
        self.entry_queue.put({"type": "input", "text": "/exit"})


def run_scene(entry_queue, event_queue, on_ready=None, *, format_text=str):
    LiveCourt(entry_queue, event_queue, on_ready, format_text=format_text).run()

