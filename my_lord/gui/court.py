"""Shared court renderer used by the live GUI and offline preview."""
from __future__ import annotations

import math
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import OrderedDict
from fractions import Fraction
from pathlib import Path
from tkinter import ttk

from .scene_sound import SceneSound

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
ASSETS = PACKAGE_ROOT / "assets" / "characters"
GUI_ASSETS = PACKAGE_ROOT / "assets" / "gui"
ANIM_ASSETS = GUI_ASSETS / "anim"
BG = "#080a0c"
GOLD = "#c6a765"
FG = "#d8dcdf"
GUARD_WORKER_X = .487
GUARD_LORD_X = .54
GROUP_SWORD_START = 3.0
GROUP_SWORD_TURN = 2.65
GROUP_SWORD_END = GROUP_SWORD_START + 4 * GROUP_SWORD_TURN
FEEDBACK_WAIT_MS = 30_000
SCROLL_OPEN_SECONDS = .42
SCROLL_CLOSE_SECONDS = .38
REWARDS = {1: "an apple", 2: "plain bread", 3: "a meal", 4: "a pair of coins", 5: "a coin pouch"}


class CourtMock:
    def __init__(self, *, welcome=True):
        self.root = tk.Tk()
        self.root.title("My Lord · CLI mock")
        self.root.geometry("1000x720")
        # The court is authored in a 960x112 virtual coordinate space.  Keep
        # the window freely resizable and fit that space into the canvas.
        self.root.resizable(True, True)
        self.root.minsize(760, 500)
        self.root.configure(bg=BG)

        self._build_transcript()
        self.log.tag_configure("cmd", foreground=GOLD)
        self.log.tag_configure("sys", foreground="#9ca8af")
        self.log.tag_configure("ok", foreground="#bdd3bd")

        self.caption = tk.Label(self.root, text="READY · /help", bg=BG, fg="#a9b5bb",
                                anchor="w", padx=14, font=("Cascadia Mono", 9))
        self.caption.pack(fill="x", pady=(6, 2))
        self.canvas = tk.Canvas(self.root, width=960, height=112, bg=BG,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="x", expand=False, padx=12, pady=(0, 3))
        self._fullscreen = False
        self._fit_after_id = None
        self.root.bind("<F11>", lambda _event: self.toggle_fullscreen())
        self.root.bind("<Escape>", self._leave_fullscreen)
        self.root.bind("<Configure>", self._on_window_configure)

        bar = tk.Frame(self.root, bg=BG, padx=12, pady=8)
        bar.pack(fill="x")
        self.sound = SceneSound(self.root)
        self.sound_button = tk.Button(bar, text="Sound on" if self.sound.enabled else "Sound off",
                                      command=self._toggle_sound, relief="flat", bg=BG,
                                      fg=GOLD, activebackground="#22292e", activeforeground=GOLD,
                                      font=("Cascadia Mono", 9))
        self.sound_button.pack(side="right", padx=(8, 0))
        tk.Label(bar, text="›", bg=BG, fg=GOLD,
                 font=("Cascadia Mono", 13, "bold")).pack(side="left")
        self.entry = tk.Entry(bar, bg="#101418", fg="#e7e9eb", insertbackground=GOLD,
                              relief="flat", font=("Cascadia Mono", 11))
        self.entry.pack(side="left", fill="x", expand=True, ipady=7, padx=(8, 0))
        self.entry.bind("<Return>", self._submit)

        self.tick = 0
        self.last_time = time.monotonic()
        self.effects: list[tuple[str, float]] = []
        self.timers: set[str] = set()
        self.generation = 0
        self.stage = "idle"
        self.worker_x = .36
        self.worker_target = .36
        self.lord_x = .72
        self.lord_target = .72
        self.lord_hand_direction = -1
        self.replacement_x = None
        self.replacement_target = .36
        self.replacement_variant = "alt"
        self.replacement_witness_slot = None
        self.guard_mode = None
        self.intervention = None
        self.rebuke_sound_cycle = -1
        self.group_sound_events = set()
        self.witness_reaction_started = None
        self.whisper_started = None
        self.worker_pose = "idle"
        self.worker_variant = "worker"
        self.lord_pose = "stand"
        self.report = ""
        self.active_command = None
        self.pending_commands: list[str] = []
        self.receipt_queue: list[str] = []
        self.receipt_running = False
        self.take_oldest_when_ready = False
        self.deferred_new_choice = False
        self.awaiting_choice = False
        self.scroll_in_hand = False
        self.scroll_owner = None
        self.scroll_transfer = None
        self.report_scroll_started = None
        self.report_scroll_closing = None
        self.result_tablet = False
        self.worker_thinking = False
        self.worker_activity = "idle"
        self.approval_wait_owner = None
        self.queue_transfer = None
        self.job_generation = 0
        self.awaiting_rate = False
        self.after_skip_commands = None
        self.mock_estimate = 4
        self.rate_score = None
        self.rating_sword = False
        self.reward_owner = None
        self.reward_phase = None
        self.reward_assets = {}
        self.placed_commands = 0
        self.reserved_scroll = None
        self.finish_when_receipts_done = False
        self.guard_assets = {}
        self.worker_pose_mirrors = {}
        self.mouth_bounds = {}
        self._scene_scale = 1.0
        self._scene_left = self._scene_top = 0.0
        self._scaled_images = {}
        self._scaled_image_limit = 192
        self._scaled_fonts = {}
        self._scaled_font_limit = 48
        self._load_sprites()
        self._scene()
        if welcome:
            self._write("Mock ready. Use /help to inspect replayable scene commands.\n", "sys")
        self.entry.focus_set()
        self.root.after(40, self._animate)

    def toggle_fullscreen(self):
        """Toggle borderless fullscreen and return the new state.

        This intentionally lives on the mock object so the live header can
        call ``court.toggle_fullscreen`` without knowing any Tk details.
        """
        self._fullscreen = not self._fullscreen
        self.root.attributes("-fullscreen", self._fullscreen)
        return self._fullscreen

    def _leave_fullscreen(self, _event=None):
        # A live wrapper may toggle Tk directly, so do not trust our mirror.
        if bool(self.root.attributes("-fullscreen")):
            self._fullscreen = False
            self.root.attributes("-fullscreen", False)
        return "break"

    def _on_window_configure(self, _event=None):
        if self._fit_after_id is None:
            self._fit_after_id = self.root.after_idle(self._fit_scene)

    def scene_to_canvas(self, x, y):
        """Convert virtual court coordinates to current canvas coordinates."""
        return (self._scene_left + x * self._scene_scale,
                self._scene_top + y * self._scene_scale)

    def canvas_to_scene(self, x, y):
        """Convert a mouse/event coordinate back to virtual court coordinates."""
        scale = max(self._scene_scale, 1e-9)
        return ((x - self._scene_left) / scale,
                (y - self._scene_top) / scale)

    def _fit_scene(self):
        self._fit_after_id = None
        width = max(1, self.canvas.winfo_width())
        height = max(1, self.canvas.winfo_height())
        # Keep the stage compact on a tall display: its natural height follows
        # the available width instead of consuming the whole transcript area.
        # The canvas is packed at its aspect-ratio height, so fullscreen width
        # changes expand the stage without letting it consume transcript space.
        compact_height = width * 112.0 / 960.0
        target_height = max(112, round(compact_height))
        if self.canvas.winfo_height() != target_height:
            self.canvas.configure(height=target_height)
            height = target_height
            compact_height = width * 112.0 / 960.0
        scale = min(width / 960.0, compact_height / 112.0)
        self._scene_scale = max(.1, scale)
        self._scene_left = (width - 960 * self._scene_scale) / 2
        self._scene_top = (height - 112 * self._scene_scale) / 2

    def _load_sprites(self):
        self.sprites = {}
        for key, file_name in {
            "lord": "lord_2.png", "worker": "artisan_3.png",
            "kneel": "artisan_2.png", "alt": "artisan_alt_3.png",
            "alt_kneel": "artisan_alt_2.png", "walk0": "artisan_0.png",
            "walk1": "artisan_1.png", "left0": "artisan_left_0.png",
            "left1": "artisan_left_1.png", "altleft0": "artisan_alt_left_0.png",
            "altleft1": "artisan_alt_left_1.png", "work0": "artisan_5.png",
            "alt0": "artisan_alt_0.png", "alt1": "artisan_alt_1.png",
            "work1": "artisan_6.png", "deliver": "artisan_8.png",
            "accept": "artisan_4.png", "lordwalk0": "lord_9.png",
            "lordwalk1": "lord_10.png", "lordleftwalk0": "lord_0.png",
            "lordleftwalk1": "lord_1.png",
            "altwork0": "artisan_alt_5.png", "altwork1": "artisan_alt_6.png",
            "altdeliver": "artisan_alt_8.png", "altaccept": "artisan_alt_4.png",
        }.items():
            path = ASSETS / file_name
            image = tk.PhotoImage(master=self.root, file=str(path))
            self.sprites[key] = image.subsample(3, 3)
        # The source reach pose has 134 visible rows versus 175 in the standing pose.
        # Scale the whole frame so the figure matches, keeping its floor pivot.
        reach = tk.PhotoImage(master=self.root, file=str(ASSETS / "lord_7.png"))
        self.sprites["lord_reach"] = reach.zoom(7).subsample(16)
        self.sprites["lord_reach_right"] = self._mirror(self.sprites["lord_reach"])
        seated = tk.PhotoImage(master=self.root,
                               file=str(GUI_ASSETS / "player_seated.png"))
        self.sprites["player"] = seated.subsample(23, 23)
        reading = ANIM_ASSETS / "player_reading.png"
        self.sprites["player_reading"] = tk.PhotoImage(master=self.root, file=str(reading))
        for pose in ("standing", "stride_1", "stride_2", "order"):
            path = ANIM_ASSETS / f"player_{pose}.png"
            self.sprites[f"player_{pose}"] = tk.PhotoImage(master=self.root, file=str(path))
        for stride in (1, 2):
            self.sprites[f"player_return_{stride}"] = self._mirror(self.sprites[f"player_stride_{stride}"])
        self.sprites["lord_right"] = self._mirror(self.sprites["lord"])
        self.sprites["alt_left"] = self._mirror(self.sprites["alt"])
        self.sprites["worker_left"] = self._mirror(self.sprites["worker"])
        guard_assets = ANIM_ASSETS
        self.parchment = tk.PhotoImage(master=self.root, file=str(guard_assets / "parchment_scroll.png"))
        guard_names = (
            "lord_sword_hold", "lord_sword_raise", "lord_sword_low",
            "lord_whip_coil", "lord_whip_extend", "lord_whip_lower",
            "worker_recoil", "worker_buckle", "worker_flat", "worker_push",
            "worker_plead", "worker_rise",
        )
        for name in guard_names:
            path = guard_assets / f"{name}.png"
            if path.exists():
                image = tk.PhotoImage(master=self.root, file=str(path))
                factor = max(1, math.ceil(max(image.width() / 112,
                                             image.height() / 84)))
                self.guard_assets[name] = image.subsample(factor, factor)
        self.object_assets = {}
        for name in ("tablet", "inkpot", "desk_quill"):
            path = guard_assets / f"{name}.png"
            if path.is_file():
                self.object_assets[name] = tk.PhotoImage(master=self.root, file=str(path))
        for score, name in ((1, "apple"), (2, "bread"), (3, "food"),
                            (4, "coins"), (5, "pouch")):
            path = guard_assets / f"reward_{name}.png"
            if path.exists():
                self.reward_assets[score] = tk.PhotoImage(
                    master=self.root, file=str(path)
                )
        self.worker_pose_assets = {"a": {}, "b": {}}
        worker_pose_names = (
            "stand", "walkR0", "walkR1", "walkL0", "walkL1", "kneel",
            "work0", "work1", "deliver", "accept", "recoil", "buckle",
            "flat", "push", "plead", "rise", "startled", "crouch",
            "whisper", "listen",
        )
        for variant in ("a", "b"):
            for pose in worker_pose_names:
                path = guard_assets / f"worker_{variant}_{pose}.png"
                if path.exists():
                    self.worker_pose_assets[variant][pose] = tk.PhotoImage(
                        master=self.root, file=str(path)
                    )
            stand = self.worker_pose_assets[variant].get("stand")
            if stand is not None:
                self.worker_pose_assets[variant]["standL"] = self._mirror(stand)
        kneel_path = GUI_ASSETS / "lord_kneel.png"
        if kneel_path.exists():
            kneeling = tk.PhotoImage(master=self.root, file=str(kneel_path))
            factor = max(1, round(kneeling.height() / 46))
            self.sprites["lord_kneel"] = kneeling.subsample(factor, factor)
        else:
            self.sprites["lord_kneel"] = self.sprites["lord_right"]

    def _mirror(self, source):
        mirrored = tk.PhotoImage(master=self.root, width=source.width(), height=source.height())
        width, height = source.width(), source.height()
        for y in range(height):
            run, start = [], None
            for x in range(width - 1, -1, -1):
                if source.transparency_get(x, y):
                    if run:
                        mirrored.put("{" + " ".join(run) + "}", to=(start, y))
                        run, start = [], None
                    continue
                if start is None:
                    start = width - 1 - x
                r, g, b = source.get(x, y)
                run.append(f"#{r:02x}{g:02x}{b:02x}")
            if run:
                mirrored.put("{" + " ".join(run) + "}", to=(start, y))
        return mirrored

    def _build_transcript(self):
        frame = tk.Frame(self.root, bg=BG, padx=12)
        frame.pack(fill="both", expand=True)
        self.log = self._text_pane(frame)

    @staticmethod
    def _text_pane(parent, background="#0c0f12"):
        widget = tk.Text(parent, bg=background, fg=FG, insertbackground=GOLD,
                         relief="flat", wrap="word", padx=12, pady=8,
                         font=("Cascadia Mono", 10), state="disabled")
        widget.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(parent, command=widget.yview)
        scroll.pack(side="right", fill="y")
        widget.configure(yscrollcommand=scroll.set)
        return widget

    @staticmethod
    def _append_text(widget, text, tag=""):
        at_bottom = widget.yview()[1] >= .999
        widget.configure(state="normal")
        widget.insert("end", text, tag)
        if at_bottom:
            widget.see("end")
        widget.configure(state="disabled")

    def _write(self, text: str, tag=""):
        self._append_text(self.log, text, tag)

    def _scene(self):
        self.sound.observe(self.stage, self.worker_activity,
                           self.approval_wait_owner, self.reward_phase,
                           worker_pose=self.worker_pose, reward_score=self.rate_score,
                           at_bench=abs(self.worker_x - .36) <= .006)
        c = self.canvas
        c.delete("all")
        c.create_line(20, 96, 940, 96, fill="#343b40", width=1)
        if self.intervention is not None:
            self._draw_intervention()
            self._present_scene()
            return
        # Seated user's tinted portrait and standing, red-crested Lord are distinct.
        report_open = self._report_scroll_extent(time.monotonic())
        player_pose = "player_reading" if report_open >= .3 else "player"
        c.create_image(870, 96, image=self.sprites[player_pose], anchor="s")
        lord_image = self.sprites["lord"]
        lord_facing = -1
        moving_left = self.lord_target < self.lord_x
        if abs(self.lord_target - self.lord_x) > .005:
            frame = str((self.tick // 5) % 2)
            walk_key = "lordleftwalk" if moving_left else "lordwalk"
            lord_image = self.sprites[walk_key + frame]
            lord_facing = -1 if moving_left else 1
        elif self.stage in {"lord_thinking", "lord_pacing"}:
            lord_facing = self.lord_hand_direction
            lord_image = (self.sprites["lord"] if self.lord_hand_direction < 0
                          else self.sprites["lord_right"])
        elif self._lord_reaching_worker():
            lord_image = self.sprites["lord_reach"]
        elif self.stage in {
            "lord_carry_to_worker", "active_report", "worker_report_handoff"
        } or self.stage.startswith("guard_"):
            lord_image = self.sprites["lord"]
            lord_facing = -1
        elif self.stage == "rating_reward":
            lord_facing = 1 if self.reward_phase == "to_lord" else -1
            pose = "lord_reach_right" if lord_facing == 1 else "lord_reach"
            lord_image = self.sprites[pose]
        elif self.lord_x > .5:
            lord_image = self.sprites["lord_right"]
            lord_facing = 1
        if self.lord_pose == "kneel":
            lord_image = self.sprites["lord_kneel"]
            lord_facing = 1
        lord_guard_frames = {
            "guard_whip_coil": "lord_whip_coil",
            "guard_whip": "lord_whip_extend",
            "guard_sword": "lord_sword_hold",
            "guard_raise": "lord_sword_raise",
            "guard_sweep": "lord_sword_low",
            "sword_fall": "lord_sword_low",
            "sword_down": "lord_sword_low",
            "guard_dissolve": "lord_sword_low",
        }
        if self.stage in {
            "guard_recoil", "guard_fall", "guard_down", "guard_recover",
            "guard_apology", "guard_response", "guard_rise", "guard_gesture",
            "guard_whisper",
        }:
            lord_guard_frames[self.stage] = (
                "lord_whip_lower" if self.guard_mode == "whip"
                else "lord_sword_low"
            )
        guard_frame = self.guard_assets.get(lord_guard_frames.get(self.stage, ""))
        if guard_frame is not None:
            lord_image = guard_frame
        lord_draw_x = self.lord_x * 960
        lord_baseline = 96
        if self.stage in {"guard_response", "issue_response"}:
            lord_draw_x += lord_facing * 2
        c.create_image(lord_draw_x, lord_baseline,
                       image=lord_image, anchor="s")
        # Three small attendants remain distinct witnesses; one additional worker acts.
        fear_stages = {
            "guard_approach_whip", "guard_whip_coil", "guard_whip",
            "guard_recoil", "guard_fall", "guard_down",
            "guard_sword", "guard_raise",
            "guard_sweep", "sword_fall", "sword_down",
        }
        settled_stages = {
            "guard_recover", "guard_apology", "guard_response",
            "guard_rise", "guard_gesture", "guard_work",
            "guard_dissolve", "guard_replacement",
        }
        fear = self.stage in fear_stages
        witness_elapsed = (time.monotonic() - self.witness_reaction_started
                           if self.witness_reaction_started is not None else 1.0)
        whisper_positions = (58, 120, 182)
        witness_variants = ("b", "a", "b")
        whisper_elapsed = (time.monotonic() - self.whisper_started
                           if self.whisper_started is not None else 0.0)
        whisper_speaker = int(whisper_elapsed / .30) % 3
        witness_drawn = []
        for i, x in enumerate((58, 120, 182)):
            if self.replacement_x is not None and i == self.replacement_witness_slot:
                continue
            if self.stage == "guard_whisper":
                facing = self._witness_facing(i, whisper_speaker)
                pose = "whisper" if i == whisper_speaker else "listen"
                image = self._worker_pose_image(witness_variants[i], pose, facing)
                if image is None:
                    fallback = "alt" if facing > 0 else "alt_left"
                    image = self.sprites[fallback]
                center_x = whisper_positions[i] - (14 if i == 0 else 0)
                c.create_image(center_x, 96,
                               image=image, anchor="s")
                witness_drawn.append((image, center_x, facing, pose))
                continue
            identity = witness_variants[i]
            if fear and i == 0:
                step = min(14, int(max(0.0, witness_elapsed) * 50))
                image = (self._worker_pose_image(identity, "walkR0")
                         if witness_elapsed < .28 else
                         self._worker_pose_image(identity, "recoil"))
                if image is None:
                    image = self.sprites["alt0" if witness_elapsed < .28 else "alt"]
                center_x = x - step
                c.create_image(center_x, 96, image=image, anchor="s")
                witness_drawn.append((image, center_x, 1, "recoil"))
            elif fear and i == 1:
                image = self._worker_pose_image(identity, "kneel") or self.sprites["kneel"]
                c.create_image(x, 96, image=image, anchor="s")
                witness_drawn.append((image, x, 1, "kneel"))
            elif fear and i == 2:
                image = self._worker_pose_image(identity, "crouch") or self.sprites["alt_kneel"]
                c.create_image(x + 16, 91, image=image, anchor="s")
                witness_drawn.append((image, x + 16, 91, 1, "crouch"))
            else:
                pose = "stand"
                center_x = x - (14 if i == 0 and self.stage in settled_stages else 0)
                image = self._worker_pose_image(identity, pose, 1)
                if image is None:
                    image = self.sprites["alt" if identity == "b" else "worker"]
                c.create_image(center_x, 96, image=image, anchor="s")
                witness_drawn.append((image, center_x, 1, pose))
        if self.stage == "guard_whisper":
            image, center_x, facing, pose = witness_drawn[whisper_speaker]
            mouth_x, mouth_y = self._mouth_anchor(image, center_x, 96,
                                                  facing, pose)
            self._whisper_bubble(mouth_x, mouth_y, facing)
        worker_image = self._worker_sprite()
        worker_guard_frames = {
            "guard_recoil": "worker_startled",
            "guard_sweep": "worker_recoil",
            "guard_whip": "worker_recoil",
            "guard_fall": "worker_buckle",
            "guard_down": "worker_flat",
            "sword_fall": "worker_buckle",
            "sword_down": "worker_flat",
            "guard_recover": "worker_push",
            "guard_apology": "worker_plead",
            "guard_rise": "worker_rise",
            "guard_whisper": "worker_flat",
        }
        worker_guard_pose = worker_guard_frames.get(self.stage)
        pose_name = (worker_guard_pose[7:]
                     if worker_guard_pose and worker_guard_pose.startswith("worker_")
                     else worker_guard_pose)
        worker_facing = self._worker_facing()
        worker_guard_frame = self._worker_pose_image(
            self.worker_variant, pose_name, worker_facing
        ) if pose_name else None
        if worker_guard_frame is None:
            worker_guard_frame = self.guard_assets.get(worker_guard_pose or "")
        if self.stage != "guard_dissolve" and self.replacement_x is None:
            if worker_guard_frame is not None:
                c.create_image(self.worker_x * 960, 96,
                               image=worker_guard_frame, anchor="s")
            elif self.stage in {"guard_fall", "guard_down", "sword_fall", "sword_down"}:
                fallback = self.sprites.get("kneel")
                c.create_image(self.worker_x * 960, 96,
                               image=fallback, anchor="s")
            elif self.stage not in {"guard_fall", "sword_fall", "guard_down", "sword_down"}:
                c.create_image(self.worker_x * 960, 96,
                               image=(self.sprites[worker_image]
                                      if isinstance(worker_image, str)
                                      else worker_image), anchor="s")
        replacement_image = None
        if self.replacement_x is not None:
            replacement_moving = abs(self.replacement_target - self.replacement_x) > .005
            replacement_facing = -1 if self.stage == "guard_replacement_return" else 1
            if replacement_moving:
                replacement_pose = ("walkL" if replacement_facing < 0 else "walkR") + str((self.tick // 5) % 2)
            elif self.stage in {"guard_replacement_kneel", "guard_replacement_order"}:
                replacement_pose = "kneel"
            else:
                replacement_pose = "stand"
            replacement_image = self._worker_pose_image(
                self.replacement_variant, replacement_pose, replacement_facing
            )
            if replacement_image is None:
                replacement_image = self.sprites[self.replacement_variant]
            c.create_image(self.replacement_x * 960, 96,
                           image=replacement_image, anchor="s")
        self._draw_desks()

        # Empty speech markers sit over the current pose's actual face.
        lord_speaking = {
            "intake", "intake_kneel", "queue_intake_approach", "queue_intake",
            "queue_receipt", "queue_stack", "pick_scroll", "feedback",
            "report_carry", "report_arrival", "report_handoff", "guard_whip",
            "guard_sword", "guard_response", "issue_response",
            "guard_replacement_call", "guard_replacement_order",
        }
        worker_speaking = {"deliver", "issue_report", "guard_apology", "guard_replacement_kneel"}
        speaker = self.sound.speaker
        lord_talking = speaker == "lord" or (speaker is None and self.stage in lord_speaking)
        worker_talking = speaker == "worker" or (speaker is None and self.stage in worker_speaking)
        if lord_talking and self.approval_wait_owner != "lord":
            mouth_x, mouth_y = self._mouth_anchor(
                lord_image, lord_draw_x, lord_baseline, lord_facing,
                "kneel" if self.lord_pose == "kneel" else "stand"
            )
            self._bubble(mouth_x, mouth_y, lord_facing)
        elif (not worker_talking and self.stage == "work" and self.worker_thinking
              and self.approval_wait_owner != "worker"):
            speaker_image = (self.sprites[worker_image]
                             if isinstance(worker_image, str) else worker_image)
            head_x, head_y = self._mouth_anchor(
                speaker_image, self.worker_x * 960, 96,
                worker_facing, self._worker_pose_name()
            )
            self._thought_bubble(head_x, head_y, head_anchor=True)
        elif worker_talking and self.approval_wait_owner != "worker":
            if replacement_image is not None:
                mouth_x, mouth_y = self._mouth_anchor(
                    replacement_image, self.replacement_x * 960, 96,
                    replacement_facing, replacement_pose,
                )
                self._bubble(mouth_x, mouth_y, replacement_facing)
            else:
                speaker_image = worker_guard_frame or (
                    self.sprites[worker_image] if isinstance(worker_image, str)
                    else worker_image
                )
                speaker_pose = pose_name if worker_guard_frame is not None else self._worker_pose_name()
                mouth_x, mouth_y = self._mouth_anchor(
                    speaker_image, self.worker_x * 960, 96, worker_facing, speaker_pose,
                )
                self._bubble(mouth_x, mouth_y, worker_facing)
        if self.stage in {"lord_thinking", "lord_pacing"} and self.approval_wait_owner != "lord":
            self._thought_bubble(self.lord_x * 960, 22)
        self._draw_scrolls()
        if self.report_scroll_started is not None:
            self._draw_report_scroll(report_open)
        self._draw_prop()
        self._draw_activity_cues()
        self._present_scene()

    def _present_scene(self):
        """Fit the 960x112 authored scene into the current canvas.

        Canvas ``scale`` handles coordinates. Tk image and text items need
        explicit fractional resizing, so those are cached by source and scale.
        The scene is redrawn every animation tick, avoiding accumulated
        transforms.
        """
        self._fit_scene()
        scale = self._scene_scale
        self.canvas.scale("all", 0, 0, scale, scale)
        if self._scene_left or self._scene_top:
            self.canvas.move("all", self._scene_left, self._scene_top)
        if abs(scale - 1.0) < .001:
            return
        # Canvas only stores Tcl image names; retain this frame's PhotoImages
        # even when an older cache entry is evicted.
        active_images = []
        active_fonts = []
        for item in self.canvas.find_all():
            kind = self.canvas.type(item)
            if kind == "image":
                name = self.canvas.itemcget(item, "image")
                source = name
                if source:
                    key = (source, round(scale, 4))
                    image = self._scaled_images.get(key)
                    if image is None:
                        image = self._fractional_image(source, scale)
                        self._scaled_images[key] = image
                        while len(self._scaled_images) > self._scaled_image_limit:
                            self._scaled_images.pop(next(iter(self._scaled_images)))
                    self.canvas.itemconfigure(item, image=image)
                    active_images.append(image)
            elif kind == "text":
                spec = self.canvas.itemcget(item, "font")
                if spec:
                    key = (spec, round(scale, 4))
                    font = self._scaled_fonts.get(key)
                    if font is None:
                        try:
                            base = tkfont.Font(self.root, font=spec)
                            size = base.cget("size")
                            font = tkfont.Font(self.root, family=base.cget("family"),
                                               size=max(1, round(abs(size) * scale)),
                                               weight=base.cget("weight"),
                                               slant=base.cget("slant"),
                                               underline=base.cget("underline"),
                                               overstrike=base.cget("overstrike"))
                            self._scaled_fonts[key] = font
                            while len(self._scaled_fonts) > self._scaled_font_limit:
                                old = next(iter(self._scaled_fonts))
                                self._scaled_fonts.pop(old)
                        except tk.TclError:
                            pass
                    if font is not None:
                        self.canvas.itemconfigure(item, font=font)
                        active_fonts.append(font)
            if kind in {"line", "rectangle", "oval", "polygon", "arc"}:
                raw = self.canvas.itemcget(item, "width")
                if raw:
                    try:
                        self.canvas.itemconfigure(item, width=max(1, float(raw) * scale))
                    except (tk.TclError, ValueError):
                        pass
        self._active_scaled_images = active_images
        self._active_scaled_fonts = active_fonts

    def _fractional_image(self, source, scale):
        """Resize with a bounded rational ratio using Tk's native copy engine."""
        ratio = Fraction(max(.05, scale)).limit_denominator(24)
        # Two passes preserve the source pixels before downsampling; a single
        # combined copy makes Tk sample the original at the coarse denominator.
        enlarged = tk.PhotoImage(master=self.root)
        enlarged.tk.call(enlarged, "copy", source, "-zoom", ratio.numerator)
        image = tk.PhotoImage(master=self.root)
        image.tk.call(image, "copy", enlarged, "-subsample", ratio.denominator)
        return image

    def _draw_activity_cues(self):
        c = self.canvas
        if (self.stage == "work" and self.worker_activity == "writing"
                and not self.worker_thinking and self.approval_wait_owner != "worker"
                and abs(self.worker_target - self.worker_x) <= .005):
            quill = self.object_assets.get("desk_quill")
            if quill is not None:
                # The two writing sprites move the hand between tablet and face.
                raised = (self.tick // 10) % 2
                x = self.worker_x * 960
                y = 52 if self.worker_variant == "alt" else 55
                c.create_image(x - 9 + 2 * raised, y - 6 * raised, image=quill,
                               anchor="sw", tags="worker_writing")
        if self.approval_wait_owner:
            x = self.worker_x * 960 if self.approval_wait_owner == "worker" else self.lord_x * 960
            pulse = (self.tick // 5) % 3
            c.create_oval(x-10-pulse*2, 9-pulse*2, x+10+pulse*2, 29+pulse*2,
                          outline="#d7b765", width=2, tags="approval_wait")
            c.create_text(x, 19, text="?", fill="#f0d993",
                          font=("Cascadia Mono", 9, "bold"), tags="approval_wait")

    def _worker_pose_image(self, variant, pose, facing=None):
        """Return a native-size A/B pose, optionally facing left or right."""
        variant = {"worker": "a", "alt": "b"}.get(variant, variant)
        poses = self.worker_pose_assets.get(variant, {})
        if pose == "standL":
            pose, facing = "stand", -1
        image = poses.get(pose)
        if image is None or facing is None:
            return image
        default_facing = -1 if pose.startswith("walkL") else 1
        if facing == default_facing:
            return image
        key = (variant, pose)
        if key not in self.worker_pose_mirrors:
            self.worker_pose_mirrors[key] = self._mirror(image)
        return self.worker_pose_mirrors[key]

    def _worker_facing(self):
        if abs(self.worker_target - self.worker_x) > .005:
            return -1 if self.worker_target < self.worker_x else 1
        if self.stage in {"work", "guard_work"}:
            return -1  # The writing hand faces the workbench.
        return 1 if self.lord_x >= self.worker_x else -1

    def _lord_reaching_worker(self):
        return (abs(self.lord_target - self.lord_x) <= .005
                and (self.stage == "worker_report_handoff"
                     or (self.stage == "lord_carry_to_worker" and self.worker_pose == "accept")))

    def _worker_pose_name(self):
        guard_pose = {
            "guard_recoil": "recoil", "guard_sweep": "recoil",
            "guard_fall": "buckle", "guard_down": "flat",
            "sword_fall": "buckle", "sword_down": "flat",
            "guard_recover": "push", "guard_apology": "plead",
            "guard_rise": "rise", "guard_whisper": "flat",
        }.get(self.stage)
        if guard_pose:
            return guard_pose
        if abs(self.worker_target - self.worker_x) > .005:
            side = "L" if self._worker_facing() < 0 else "R"
            return f"walk{side}{(self.tick // 5) % 2}"
        if self.active_command and self.stage in {"queue_receipt", "queue_stack", "pick_scroll"}:
            return "work" + str((self.tick // 10) % 2)
        if self.stage in {"active_report", "worker_report_handoff",
                          "deliver", "issue_report"}:
            return "deliver"
        if self.stage in {"guard_gesture", "rating_reward"} or self.worker_pose == "accept":
            return "accept"
        if self.stage == "work" and (self.worker_thinking or self.approval_wait_owner == "worker"):
            return "stand"
        if self.stage in {"work", "guard_work"}:
            return "work" + str((self.tick // 10) % 2)
        if self.worker_pose == "kneel" or self.stage in {"guard_whip", "guard_sword", "guard_fall"}:
            return "kneel"
        return "stand"

    def _witness_facing(self, index, speaker):
        if index == 0:
            return 1
        if index == 2:
            return -1
        if speaker == 0:
            return -1
        return 1

    def _mouth_anchor(self, image, center_x, baseline_y, facing, pose="stand"):
        key = str(image)
        bounds = self.mouth_bounds.get(key)
        if bounds is None:
            width, height = image.width(), image.height()
            xs, ys = [], []
            for y in range(height):
                for x in range(width):
                    if not image.transparency_get(x, y):
                        xs.append(x)
                        ys.append(y)
            if xs:
                bounds = (min(xs), min(ys), max(xs), max(ys))
            else:
                bounds = (0, 0, width - 1, height - 1)
            self.mouth_bounds[key] = bounds
        left, top, right, bottom = bounds
        image_width, image_height = image.width(), image.height()
        content_height = max(1, bottom - top + 1)
        mouth_y_in_image = top + max(2, round(content_height * .18))
        # Most poses use a centered 112x84 pivot. The seated kneel has a
        # portrait crop with its face visibly farther from the pivot.
        if image is self.sprites.get("lord_kneel"):
            mouth_dx = min(10, image_width * .14)
        else:
            mouth_dx = min(7, max(2, image_width * .06))
        mouth_x = center_x + facing * mouth_dx
        mouth_y = baseline_y - (image_height - mouth_y_in_image)
        return round(mouth_x), round(mouth_y)

    def _worker_sprite(self):
        pose = self._worker_pose_name()
        facing = self._worker_facing()
        image = self._worker_pose_image(self.worker_variant, pose, facing)
        if image is not None:
            return image
        if pose.startswith("walk"):
            if self.worker_variant == "alt":
                return ("altleft" if facing < 0 else "alt") + pose[-1]
            return ("left" if facing < 0 else "walk") + pose[-1]
        if self.active_command and self.stage in {"queue_receipt", "queue_stack", "pick_scroll"}:
            return ("altwork" if self.worker_variant == "alt" else "work") + str((self.tick // 10) % 2)
        if pose == "deliver":
            return "altdeliver" if self.worker_variant == "alt" else "deliver"
        if pose == "accept":
            return "altaccept" if self.worker_variant == "alt" else "accept"
        if pose == "kneel":
            return "alt_kneel" if self.worker_variant == "alt" else "kneel"
        if pose.startswith("work"):
            return ("altwork" if self.worker_variant == "alt" else "work") + pose[-1]
        return "alt" if self.worker_variant == "alt" else "worker"

    def _worker_label(self):
        return "ARTISAN" if self.stage not in {"guard_sword", "guard_replacement"} else "NEW ARTISAN"

    def _bubble(self, mouth_x, mouth_y, facing=1):
        c = self.canvas
        cx = mouth_x - facing * 7
        cy = mouth_y - 19
        bottom = cy + 7
        base_x = cx + facing * 6
        c.create_polygon(base_x - 2, bottom - 2,
                         base_x + 2, bottom - 2,
                         mouth_x, mouth_y,
                         fill=BG, outline="#9daab0", width=1,
                         tags=("speech_tail",))
        c.create_oval(cx-12, cy-7, cx+12, cy+7,
                      fill=BG, outline="#9daab0", width=1,
                      tags=("speech_bubble",))

    def _thought_bubble(self, x, y, *, head_anchor=False):
        c = self.canvas
        if not head_anchor:
            # Preserve the fixed-center rendering used by the Lord and mock.
            c.create_oval(x-13, y-8, x+13, y+8, outline="#9daab0", width=1)
            c.create_oval(x-19, y+7, x-16, y+10, outline="#9daab0", width=1)
            c.create_oval(x-23, y+12, x-21, y+14, outline="#9daab0", width=1)
            for offset in (-4, 0, 4):
                c.create_oval(x+offset-1, y-1, x+offset+1, y+1,
                              fill="#c4cbd0", outline="")
            return

        # Keep the worker bubble and its tail inside the 112px scene canvas.
        y = max(8, min(y - 20, 94))
        c.create_oval(x-13, y-8, x+13, y+8, outline="#9daab0", width=1)
        c.create_oval(x-2, y+9, x+2, y+13, outline="#9daab0", width=1)
        c.create_oval(x-1, y+15, x+1, y+17, outline="#9daab0", width=1)
        for dot in (-4, 0, 4):
            c.create_oval(x+dot-1, y-1, x+dot+1, y+1,
                          fill="#c4cbd0", outline="")

    def _whisper_bubble(self, mouth_x, mouth_y, facing):
        cx = mouth_x - facing * 3
        cy = mouth_y - 10
        bottom = cy + 3
        base_x = cx + facing * 2
        self.canvas.create_polygon(base_x - 1, bottom - 1,
                                   base_x + 1, bottom - 1,
                                   mouth_x, mouth_y,
                                   fill=BG, outline="#aab5bb", width=1,
                                   tags=("witness_whisper", "speech_tail"))
        self.canvas.create_oval(cx-5, cy-4, cx+5, cy+4,
                                fill=BG, outline="#aab5bb", width=1,
                                tags=("witness_whisper", "speech_bubble"))

    def _draw_prop(self):
        c = self.canvas
        if self.stage == "guard_dissolve":
            self._draw_sword_shadow(self.worker_x * 960, self.dissolve_step)
        if self.reward_owner:
            self._draw_reward_prop()

    def _draw_sword_shadow(self, center_x, step):
        left = round(center_x - 28)
        for i in range(8 - step):
            x = left + ((i * 17 + step * 11) % 52)
            y = 74 + ((i * 13 + step * 7) % 24)
            self.canvas.create_rectangle(x, y, x+3, y+3, fill="#766d62", outline="", tags="sword_shadow")

    def _reward_hand_anchor(self):
        if self.reward_owner == "player":
            return 848, 66
        if self.reward_owner == "lord":
            return self.lord_x * 960 - 20, 54
        facing = self._worker_facing()
        if self.stage == "rating_reward":
            return self._worker_hand_anchor(self.worker_x * 960, "accept", facing)
        frame = (self.tick // 5) % 2
        reach = 11 if frame == 0 else 13
        return self.worker_x * 960 + facing * reach, 69

    def _draw_reward_prop(self):
        x, y = self._reward_hand_anchor()
        asset = self.reward_assets.get(self.rate_score)
        if asset is not None:
            self.canvas.create_image(x, y, image=asset, anchor="s",
                                     tags=("reward_prop",))
            return
        c = self.canvas
        if self.rate_score == 1:
            c.create_polygon(x, y-4, x-4, y-6, x-8, y-3, x-8, y+2,
                             x-4, y+7, x, y+6, x+4, y+7, x+8, y+2,
                             x+8, y-3, x+4, y-6, smooth=True, fill="#a93c35",
                             outline="#eb8c67", tags="reward_prop")
            c.create_line(x, y-4, x+1, y-9, fill="#af9063", tags="reward_prop")
            c.create_oval(x+1, y-9, x+8, y-6, fill="#7b925b", outline="", tags="reward_prop")
        elif self.rate_score == 2:
            c.create_polygon(x-10, y+5, x-11, y, x-8, y-5, x, y-7, x+8, y-5,
                             x+11, y, x+10, y+5, smooth=True, fill="#b97940",
                             outline="#e0ad68", tags="reward_prop")
            for dx in (-5, 0, 5):
                c.create_line(x+dx-1, y-3, x+dx+1, y, fill="#f1d395", tags="reward_prop")
        elif self.rate_score == 3:
            c.create_oval(x-8, y-4, x+8, y+5, fill="#a9783f",
                          outline="#e0bb70", width=1, tags=("reward_prop",))
            c.create_line(x-3, y-2, x+3, y-3, fill="#f0d195", width=1,
                          tags=("reward_prop",))
        elif self.rate_score == 4:
            for dx, dy in ((-4, 2), (3, -2)):
                c.create_oval(x+dx-4, y+dy-4, x+dx+4, y+dy+4,
                              fill="#d4ae55", outline="#f3d982", width=1,
                              tags=("reward_prop",))
                c.create_oval(x+dx-1, y+dy-1, x+dx+1, y+dy+1,
                              outline="#fff0b0", width=1, tags=("reward_prop",))
        elif self.rate_score == 5:
            c.create_oval(x-7, y-4, x+7, y+8, fill="#a9362f",
                          outline="#e4c87b", width=1, tags=("reward_prop",))
            c.create_line(x-3, y-4, x, y-7, x+3, y-4,
                          fill="#d8bf80", width=2, tags=("reward_prop",))
            c.create_oval(x-2, y-1, x+2, y+3, fill="#ddb85d",
                          outline="#f3dd9b", tags=("reward_prop",))

    def _cancel_sequence(self):
        self.intervention = None
        self._clear_report_scroll()
        self.after_skip_commands = None
        if self.replacement_x is not None:
            self.replacement_x = None
            self.replacement_witness_slot = None
            self.sound.clear_dialogue()
        self.generation += 1
        self.rating_sword = False
        self.reward_owner = None
        self.reward_phase = None
        for timer in self.timers:
            try:
                self.root.after_cancel(timer)
            except tk.TclError:
                pass
        self.timers.clear()

    def _later(self, ms, generation, callback):
        def guarded():
            self.timers.discard(timer)
            if generation == self.generation:
                callback()
        timer = self.root.after(ms, guarded)
        self.timers.add(timer)

    def _submit(self, _event=None):
        command = self.entry.get().strip()
        self.entry.delete(0, "end")
        if not command:
            return "break"
        self._write(f"> {command}\n", "cmd")
        self._command(command)
        return "break"

    def _command(self, command):
        parts = command.split()
        verb = parts[0].lower()
        if self.after_skip_commands is not None:
            self.after_skip_commands.append(command)
            return
        if self.awaiting_rate and verb not in {"/rate", "/skip"}:
            self._write("Rating skipped.\n", "sys")
            self._finish_unrated(command)
            return
        if verb == "/help":
            self._write("/work  /deliver  /feedback  /finish  /scrolls  /new  /rate 0..5  /skip  /retry  /guard 1..10  /demo  /reset\n", "sys")
        elif verb == "/reset":
            self._cancel_sequence()
            self.stage, self.worker_x, self.worker_target = "idle", .36, .36
            self.lord_x = self.lord_target = .72
            self.active_command = None
            self.pending_commands.clear()
            self.receipt_queue.clear()
            self.receipt_running = False
            self.take_oldest_when_ready = False
            self.deferred_new_choice = False
            self.finish_when_receipts_done = False
            self.placed_commands = 0
            self.reserved_scroll = None
            self.awaiting_choice = False
            self.scroll_in_hand = False
            self.worker_pose = "idle"
            self.lord_pose = "stand"
            self.scroll_owner = None
            self.scroll_transfer = None
            self.queue_transfer = None
            self.scroll_in_hand = False
            self.replacement_x = None
            self.replacement_witness_slot = None
            self.replacement_variant = "alt"
            self.worker_variant = "worker"
            self.witness_reaction_started = None
            self.whisper_started = None
            self.awaiting_rate = False
            self.rate_score = None
            self.job_generation += 1
            self.caption.configure(text="READY · /help")
            self._write("Scene reset.\n", "ok")
        elif verb == "/work":
            if self.active_command:
                self._write("A job is active; use /finish or /reset before a demo command.\n", "sys")
            else:
                self._work()
        elif verb == "/deliver":
            self._finish_active_job() if self.active_command else self._deliver()
        elif verb == "/feedback":
            if self.active_command:
                self._write("A job is active; finish it before a demo command.\n", "sys")
            else:
                self._feedback()
        elif verb == "/finish":
            self._finish_active_job()
        elif verb in {"/retry", "/fail"}:
            self._failure_report()
        elif verb == "/scrolls":
            self._take_oldest_scroll()
        elif verb == "/new":
            self._accept_new_command()
        elif verb == "/rate":
            if len(parts) != 2 or len(parts[1]) != 1 or not parts[1].isdecimal() or int(parts[1]) > 5:
                self._write("Usage: /rate 0..5\n", "sys")
            else:
                self._rate(int(parts[1]))
        elif verb == "/skip":
            if self.awaiting_rate:
                self._finish_unrated()
        elif verb == "/demo":
            if self.active_command:
                self._write("A job is active; use /finish or /reset before a demo command.\n", "sys")
            else:
                self._demo()
        elif verb == "/guard":
            if len(parts) != 2 or not parts[1].isdigit() or not 1 <= int(parts[1]) <= 10:
                self._write("Usage: /guard 1..10\n", "sys")
            else:
                self._guard(int(parts[1]))
        elif not verb.startswith("/"):
            self._intake(command)
        else:
            self._write("Unknown command. Try /help.\n", "sys")
        self._scene()

    def _work(self, *, cancel=True):
        if cancel:
            self._cancel_sequence()
            self.worker_activity = "writing"
        self.stage, self.worker_pose = "work", "work"
        self.lord_pose = "stand"
        self.lord_target = .72
        self.worker_target = .36
        self.caption.configure(text="WORK · artisan uses the bench and scroll")
        self._write("ARTISAN → WORKBENCH · using the scroll and tool.\n", "sys")

    def _deliver(self):
        self._cancel_sequence()
        self._write("ARTISAN → REPORTING TO THE LORD.\n", "sys")
        self._start_report_sequence(self.generation, self._feedback)

    def _lord_carries_report(self):
        self._start_report_sequence(self.generation, self._feedback)

    def _start_report_sequence(self, generation, on_complete):
        self._start_worker_report(generation, lambda: self._lord_carries_report_to_player(generation, on_complete))

    def _start_worker_report(self, generation, on_handoff):
        self.stage = "active_report"
        self.worker_target = .55
        self.worker_pose = "stand"
        self.lord_pose = "stand"
        self.lord_target = .60
        self.scroll_owner = "worker"
        self.caption.configure(text="REPORT · artisan meets the Lord")
        self._scene()
        self._wait_for_report_station(generation, on_handoff)

    def _wait_for_report_station(self, generation, on_handoff):
        if generation != self.generation:
            return
        lord_ready = abs(self.lord_x - .60) <= .006
        worker_ready = abs(self.worker_x - .55) <= .006
        if not (lord_ready and worker_ready):
            self._later(40, generation,
                        lambda: self._wait_for_report_station(generation, on_handoff))
            return

        self.lord_x = self.lord_target = .60
        self.worker_x = self.worker_target = .55
        self.stage = "worker_report_handoff"
        self.caption.configure(text="REPORT · artisan places the report in the Lord’s hand")
        self._scene()
        self._later(200, generation,
                    lambda: self._transfer_scroll(
                        "worker", "lord", 300, generation, on_handoff,
                    ))

    def _lord_carries_report_to_player(self, generation, on_complete):
        self.stage = "report_carry"
        self.result_tablet = False
        self.lord_pose = "stand"
        self.lord_target = .85
        self.worker_pose = "idle"
        self.worker_target = .24
        self.scroll_owner = "lord"
        self.caption.configure(text="REPORT · Lord carries it to the seated player")
        self._write("LORD → CARRIES THE REPORT TO YOU.\n", "sys")
        self._scene()
        self._wait_for_lord(.85, generation,
                            lambda: self._report_arrival(generation, on_complete))

    def _report_arrival(self, generation, on_complete):
        self.lord_x = self.lord_target = .85
        self.lord_pose = "stand"
        self.stage = "report_arrival"
        self.caption.configure(text="REPORT · Lord presents the report")
        self._scene()
        self._later(260, generation,
                    lambda: self._finish_report_handoff(generation, on_complete))

    def _feedback(self):
        if not self.active_command:
            self._cancel_sequence()
        self.stage, self.worker_pose = "feedback", "idle"
        self.worker_target = .24
        self.lord_target = .85
        self.lord_pose = "kneel"
        self.awaiting_rate = True
        self._open_report_scroll()
        job_id = self.job_generation
        self._later(FEEDBACK_WAIT_MS, self.generation, lambda: self._expire_mock_rating(job_id))
        self.caption.configure(text="FEEDBACK · reading the report · /rate 0..5 or /skip")
        self._write("LORD PRESENTS THE REPORT AND GIVES PERSONAL FEEDBACK.\n", "sys")

    def _failure_report(self):
        if not self.active_command or self.stage != "work":
            self._write("Use /retry while the artisan is working.\n", "sys")
            return
        self.job_generation += 1
        generation = self.generation
        self.stage = "issue_report"
        self.worker_pose = "stand"
        self.worker_target = .55
        self.lord_pose = "stand"
        self.lord_target = .60
        self.scroll_owner = "worker"
        self.caption.configure(text=f"REVIEW · artisan reports a task issue · {self.active_command}")
        self._write("TEST ISSUE → same artisan reports it to the Lord, then resumes.\n", "sys")
        self._scene()
        self._wait_for_issue_station(generation)

    def _wait_for_issue_station(self, generation):
        if generation != self.generation:
            return
        ready = abs(self.worker_x - .55) <= .006 and abs(self.lord_x - .60) <= .006
        if not ready:
            self._later(40, generation,
                        lambda: self._wait_for_issue_station(generation))
            return
        self.worker_x = self.worker_target = .55
        self.lord_x = self.lord_target = .60
        self.stage = "issue_report"
        self._scene()
        self._later(600, generation, lambda: self._issue_response(generation))

    def _issue_response(self, generation):
        self.stage = "issue_response"
        self.caption.configure(text="REVIEW · Lord considers the report")
        self._scene()
        self._later(480, generation, lambda: self._resume_after_issue(generation))

    def _resume_after_issue(self, generation):
        self.stage = "issue_return"
        self.worker_pose = "work"
        self.worker_target = .36
        self.lord_pose = "stand"
        self.lord_target = .72
        self.scroll_owner = "worker"
        self.caption.configure(text=f"REVIEW · same artisan returns to work · {self.active_command}")
        self._scene()
        self._wait_for_issue_return(generation)

    def _wait_for_issue_return(self, generation):
        if generation != self.generation:
            return
        ready = abs(self.worker_x - .36) <= .006 and abs(self.lord_x - .72) <= .006
        if not ready:
            self._later(40, generation,
                        lambda: self._wait_for_issue_return(generation))
            return
        self.worker_x = self.worker_target = .36
        self.lord_x = self.lord_target = .72
        self.stage = "work"
        self.worker_pose = "work"
        self.lord_pose = "stand"
        self.caption.configure(text=f"WORK · {self.active_command}")
        self._scene()
        self._process_next_receipt()

    def _rating_scene_active(self):
        return self.rating_sword or self.stage in {
            "report_scroll_closing", "rating_approach", "rating_reward", "rating_return",
        }

    def _intake(self, text):
        if self.active_command is None and not self.awaiting_rate and not self._rating_scene_active():
            if not self.receipt_running or self.stage not in {"idle", "rating_done"}:
                self._cancel_sequence()
            self.awaiting_choice = False
            self.take_oldest_when_ready = False
            self.deferred_new_choice = False
            self.active_command = text
            self._begin_active_job(text)
            return
        self.pending_commands.append(text)
        self.receipt_queue.append(text)
        self._write(f"QUEUED #{len(self.pending_commands)} · {text}\n", "sys")
        if not self.receipt_running:
            self._process_next_receipt()

    def _begin_active_job(self, text):
        from_scroll = self.scroll_owner == "lord" and self.stage == "lord_carry_to_worker"
        self.job_generation += 1
        self.awaiting_rate = False
        self.rate_score = None
        self.active_command = text
        if from_scroll:
            self.scroll_owner = "worker"
            self.lord_pose = "stand"
            self.lord_target = .72
            self._start_active_work(text)
            return
        self.lord_pose = "stand"
        self.lord_target = .85
        self.stage = "intake"
        self.scroll_owner = "player"
        self.caption.configure(text=f"LORD RECEIVES · {text}")
        self._write("PLAYER → HANDS THE ORDER TO THE LORD.\n", "sys")
        generation = self.generation

        def kneel_then_work():
            self.lord_pose = "kneel"
            self.stage = "intake_kneel"
            self._scene()
            self._transfer_scroll("player", "lord", 360, generation,
                                  lambda: self._think_before_dispatch(text, generation))

        self._later(460, generation, kneel_then_work)

    def _wait_for_lord(self, target, generation, on_arrive):
        if generation != self.generation:
            return
        if abs(self.lord_x - target) <= .006:
            self.lord_x = target
            on_arrive()
            return
        self._later(40, generation,
                    lambda: self._wait_for_lord(target, generation, on_arrive))

    def _pace_lord(self, target, generation, on_arrive):
        self.stage = "lord_pacing"
        self.lord_hand_direction = 1 if target > self.lord_x else -1
        self.lord_target = target
        self._scene()
        self._wait_for_lord(target, generation, on_arrive)

    def _think_before_dispatch(self, text, generation):
        self.lord_pose = "stand"
        self.scroll_owner = "lord"
        self.stage = "lord_thinking"
        self.caption.configure(text="LORD · pauses to consider the order")
        self.lord_hand_direction = -1
        self.lord_target = .56
        self._scene()

        def first_turn():
            self._later(380, generation,
                        lambda: self._pace_lord(.62, generation, second_turn))

        def second_turn():
            self._later(260, generation,
                        lambda: self._pace_lord(.52, generation, finish_thinking))

        def finish_thinking():
            self._later(300, generation,
                        lambda: self._carry_order_to_worker(text, generation))

        self._wait_for_lord(.56, generation, first_turn)

    def _carry_order_to_worker(self, text, generation):
        self.lord_pose = "stand"
        self.stage = "lord_carry_to_worker"
        self.lord_target = .42
        self.lord_hand_direction = -1
        self.worker_pose = "stand"
        self.worker_target = .36
        self.scroll_owner = "lord"
        self.caption.configure(text="LORD · carries the order to the artisan")
        self._scene()

        def wait_for_worker():
            if generation != self.generation:
                return
            if abs(self.worker_x - .36) > .006:
                self._later(40, generation, wait_for_worker)
                return
            self.worker_x = self.worker_target = .36
            self.worker_pose = "accept"
            self._scene()
            self._later(220, generation,
                        lambda: self._transfer_scroll("lord", "worker", 300, generation,
                                                      lambda: self._start_active_work(text)))

        self._wait_for_lord(.42, generation, wait_for_worker)

    def _start_active_work(self, text):
        self.lord_pose = "stand"
        self.lord_target = .72
        self.stage = "work_start"
        self.scroll_owner = "worker"
        generation = self.generation

        def start():
            self.worker_activity = "writing"
            self._work(cancel=False)
            self.caption.configure(text=f"WORK · {text}")
            self._process_next_receipt()

        self._later(650, generation, start)

    def _process_next_receipt(self):
        if self.receipt_running:
            return
        if not self.receipt_queue:
            self.receipt_running = False
            if self.finish_when_receipts_done and self.active_command:
                self.finish_when_receipts_done = False
                self._finish_active_job()
                return
            if self.active_command and self.stage == "work":
                self._schedule_auto_finish(self.job_generation)
            if self.active_command is None:
                self._finish_rating_choice()
            return
        self.receipt_running = True
        self.receipt_queue.pop(0)
        generation = self.generation
        self.queue_transfer = {"start": time.monotonic(), "duration": .26}
        self._scene()
        self._later(260, generation,
                    lambda: self._finish_scroll_placement(generation))

    def _finish_scroll_placement(self, generation):
        if generation != self.generation:
            return
        self.queue_transfer = None
        self.receipt_running = False
        self.placed_commands += 1
        self.sound.play("handoff")
        self._scene()
        self._process_next_receipt()

    def _finish_active_job(self, job_id=None):
        if job_id is not None and job_id != self.job_generation:
            return
        if self.active_command is None:
            return
        if self.stage in {
            "active_report", "worker_report_handoff", "report_carry",
            "report_arrival", "report_handoff",
        }:
            return
        if self.stage != "work" or self.receipt_running or self.receipt_queue:
            self.finish_when_receipts_done = True
            self._write("REPORT WAIT · Lord is still placing queued receipts.\n", "sys")
            return
        self.job_generation += 1
        finished_job = self.job_generation
        self._write("ARTISAN → LORD · report ready.\n", "sys")
        self._start_report_sequence(
            self.generation,
            lambda: self._complete_active_job(finished_job),
        )

    def _finish_report_handoff(self, generation, on_complete):
        self.lord_pose = "kneel"
        self.stage = "report_handoff"
        self._scene()
        self._later(220, generation,
                    lambda: self._transfer_scroll("lord", "player", 180,
                                                  generation, on_complete))

    def _complete_active_job(self, job_id=None):
        if job_id is not None and job_id != self.job_generation:
            return
        completed = self.active_command
        self.active_command = None
        self.awaiting_choice = False
        self.awaiting_rate = True
        self.stage = "feedback"
        self.lord_pose = "kneel"
        self.lord_target = .85
        self._open_report_scroll()
        suffix = f" · estimate {self.mock_estimate}/5 · /rate 0..5 or /skip"
        self.caption.configure(text=f"DONE · {completed}{suffix}")
        self._write(f"DONE · {completed}\n", "ok")
        self._write(f"Mock estimate: {self.mock_estimate}/5 · optional /rate 0..5 or /skip\n", "sys")
        self._scene()
        rating_job = self.job_generation
        self._later(FEEDBACK_WAIT_MS, self.generation, lambda: self._expire_mock_rating(rating_job))
        self._process_next_receipt()

    def _expire_mock_rating(self, rating_job):
        if self.awaiting_rate and rating_job == self.job_generation:
            self._finish_unrated()

    def _finish_unrated(self, next_command=None):
        self.awaiting_rate = False
        self.after_skip_commands = [] if next_command is None else [next_command]
        self._close_report_scroll(self._settle_unrated)

    def _settle_unrated(self):
        commands, self.after_skip_commands = self.after_skip_commands, None
        self.rate_score = None
        self.scroll_owner = None
        self.stage = "idle"
        self.lord_pose = "stand"
        self.lord_target = .72
        self.worker_pose = "idle"
        self.worker_target = .24
        self.caption.configure(text="READY · /help")
        self._scene()
        self._finish_rating_choice()
        for command in commands or ():
            self._command(command)

    def _take_oldest_scroll(self):
        if self.pending_commands and self.active_command is None and (
                self.awaiting_rate or self._rating_scene_active() or self.receipt_running):
            self.take_oldest_when_ready = True
            self.deferred_new_choice = False
            if self.awaiting_rate:
                self._write("The oldest scroll will start after /rate or /skip.\n", "sys")
            return
        if not self.awaiting_choice or not self.pending_commands:
            self._write("No completed job is waiting for a queued request.\n", "sys")
            return
        command = self.pending_commands[0]
        self.reserved_scroll = command
        self.awaiting_choice = False
        self.active_command = command
        self.job_generation += 1
        self.awaiting_rate = False
        self.rate_score = None
        self.stage = "pick_scroll"
        self.lord_pose = "stand"
        self.lord_target = .81
        self.scroll_owner = "desk"
        self.caption.configure(text=f"LORD · picks up oldest scroll · {command}")
        self._write(f"TAKE OLDEST · {command}\n", "cmd")
        generation = self.generation

        def pick_and_carry():
            if self.pending_commands and self.pending_commands[0] == command:
                self.pending_commands.pop(0)
                self.placed_commands = max(0, self.placed_commands - 1)
            self.reserved_scroll = None
            self.stage = "pick_scroll"
            self.caption.configure(text=f"LORD · lifts the oldest scroll · {command}")
            self._transfer_scroll("desk", "lord", 300, generation, carry_to_worker)

        def carry_to_worker():
            self._think_before_dispatch(command, generation)

        self._later(650, generation, pick_and_carry)

    def _accept_new_command(self):
        if self.pending_commands and self.active_command is None and (
                self.awaiting_rate or self._rating_scene_active() or self.receipt_running):
            self.deferred_new_choice = True
            self.take_oldest_when_ready = False
            self._write("/new will take effect after feedback is finished.\n", "sys")
            return
        if not self.awaiting_choice:
            self._write("/new is available after the active job finishes.\n", "sys")
            return
        self.awaiting_choice = False
        self.caption.configure(text=f"NEW COMMAND READY · {len(self.pending_commands)} queued remain")
        self._write("Queued requests remain in FIFO order. Enter a new command.\n", "sys")

    def _rate(self, score):
        if not self.awaiting_rate:
            self._write("No delivered job is waiting for a rating.\n", "sys")
            return
        self.awaiting_rate = False
        self._close_report_scroll(lambda: self._apply_rating(score))

    def _apply_rating(self, score):
        self.rate_score = score
        self.reward_owner = None
        self.reward_phase = None
        self.scroll_owner = None
        self.caption.configure(text=f"RATING · {score}/5 · estimate {self.mock_estimate}/5")
        self._write(f"RATING {score}/5 · estimate {self.mock_estimate}/5\n", "ok")
        if score == 0:
            self.rating_sword = True
            self._start_sword_guard("RATING 0/5", self.generation)
        else:
            self._write(f"LORD REWARDS THE ARTISAN WITH {REWARDS[score]}.\n", "ok")
            self.stage = "rating_approach"
            self.lord_pose = "stand"
            self.reward_owner = "player"
            self.reward_phase = "approach"
            self.lord_target = .86
            self.worker_pose = "stand"
            self.worker_target = .823
            self._scene()
            self._wait_for_award_station(self.generation)

    def _wait_for_award_station(self, generation):
        if generation != self.generation:
            return
        ready = (abs(self.lord_x - self.lord_target) <= .006
                 and abs(self.worker_x - self.worker_target) <= .006)
        if not ready:
            self._later(40, generation,
                        lambda: self._wait_for_award_station(generation))
            return
        self.lord_x = self.lord_target
        self.worker_x = self.worker_target
        self.stage = "rating_reward"
        self.reward_phase = "to_lord"
        self.worker_pose = "accept"
        self._scene()
        self._later(260, generation, lambda: self._reward_to_lord(generation))

    def _reward_to_lord(self, generation):
        if generation != self.generation:
            return
        self.reward_owner = "lord"
        self.reward_phase = "to_worker"
        self.caption.configure(text="LORD · receives the reward from the seated user")
        self._scene()
        self._later(260, generation, lambda: self._reward_to_worker(generation))

    def _reward_to_worker(self, generation):
        if generation != self.generation:
            return
        self.reward_owner = "worker"
        self.reward_phase = "held_by_worker"
        self.caption.configure(text="LORD · presents the reward to the artisan")
        self._scene()
        self._later(650, generation, lambda: self._return_from_award(generation))

    def _return_from_award(self, generation):
        self.stage = "rating_return"
        self.lord_target = .72
        self.worker_target = .24
        self.worker_pose = "idle"
        self._scene()
        self._wait_for_award_return(generation)

    def _wait_for_award_return(self, generation):
        if generation != self.generation:
            return
        ready = abs(self.lord_x - .72) <= .006 and abs(self.worker_x - .24) <= .006
        if not ready:
            self._later(40, generation,
                        lambda: self._wait_for_award_return(generation))
            return
        self.lord_x = self.lord_target = .72
        self.worker_x = self.worker_target = .24
        self.reward_owner = None
        self.reward_phase = None
        self.stage = "rating_done"
        self.caption.configure(text=f"RATING · {self.rate_score}/5")
        self._scene()
        self._finish_rating_choice()

    def _finish_rating_choice(self):
        if (self.awaiting_rate or self._rating_scene_active() or self.receipt_running
                or self.receipt_queue or not self.pending_commands):
            return
        if not self.awaiting_choice:
            self.awaiting_choice = True
            self.caption.configure(text=f"DONE · /scrolls or /new · {len(self.pending_commands)} queued")
            self._write("Next: /scrolls for oldest, or enter a new command to keep the queue.\n", "sys")
        if self.take_oldest_when_ready:
            self.take_oldest_when_ready = False
            self._take_oldest_scroll()
        elif self.deferred_new_choice:
            self.deferred_new_choice = False
            self._accept_new_command()

    def _schedule_auto_finish(self, job_id):
        if self.active_command and self.stage == "work":
            self._later(4200, self.generation,
                        lambda: self._finish_active_job(job_id))

    def _draw_desks(self):
        c = self.canvas
        # Workbench sits in front of the artisan at writing-hand height.
        c.create_rectangle(313, 72, 377, 77, fill="#3a3023", outline="#756346", width=1)
        c.create_line(319, 76, 319, 96, fill="#675a40", width=2)
        c.create_line(371, 76, 371, 96, fill="#675a40", width=2)
        if "inkpot" in self.object_assets:
            c.create_image(324, 72, image=self.object_assets["inkpot"], anchor="s")

        # Queue desk is high enough to sit outside the worker line and has legs.
        x0, y0 = 803, 72
        c.create_rectangle(x0, y0, x0+42, y0+5, fill="#30281e", outline="#675a40", width=1)
        c.create_line(x0+5, y0+5, x0+5, 96, fill="#675a40", width=1)
        c.create_line(x0+37, y0+5, x0+37, 96, fill="#675a40", width=1)
        for i in range(min(3, self.placed_commands)):
            self._draw_scroll(x0+21, y0-2-i*5)

    def _scroll_anchor(self, owner):
        if owner == "player":
            return 848, 66
        if owner == "lord":
            if self.lord_pose == "kneel":
                return self.lord_x * 960 + 16, 70
            elif self._lord_reaching_worker():
                return self.lord_x * 960 - 20, 52
            elif self.stage == "report_carry":
                hand_offset = 28
            elif self.stage in {"lord_thinking", "lord_pacing"}:
                hand_offset = 28 * self.lord_hand_direction
            elif self.stage in {"lord_carry_to_worker", "active_report", "worker_report_handoff"}:
                hand_offset = -28
            elif self.stage == "pick_scroll":
                hand_offset = 30
            else:
                hand_offset = 16
            return self.lord_x*960 + hand_offset, 65
        if owner == "worker":
            return self._worker_payload_anchor(
                self.worker_x * 960, self._worker_pose_name(), self._worker_facing(),
            )
        if owner == "desk":
            return 824, 69
        return None

    def _worker_hand_anchor(self, x, pose, facing):
        if pose.startswith("walk"):
            reach, height = (12 if pose.endswith("0") else 14), 69
        elif pose == "accept":
            reach, height = 15, 58 if self.worker_variant == "alt" else 62
        elif pose == "deliver":
            reach, height = 15, 49 if self.worker_variant == "alt" else 52
        else:
            reach, height = 4, 73
        return x + facing * reach, height

    def _worker_payload_anchor(self, x, pose, facing):
        hand_x, hand_y = self._worker_hand_anchor(x, pose, facing)
        # Draw from the center with the lower edge resting against the palm.
        return hand_x, hand_y - 2

    def _draw_scroll(self, x, y):
        self.canvas.create_image(x, y, image=self.parchment, tags="parchment")

    def _open_report_scroll(self):
        self.report_scroll_started = time.monotonic()
        self.report_scroll_closing = None
        self.result_tablet = False
        self.scroll_owner = "player"
        self.sound.play("scroll_pickup")

    def _clear_report_scroll(self):
        if self.report_scroll_started is not None and self.scroll_owner == "player":
            self.scroll_owner = None
        self.report_scroll_started = self.report_scroll_closing = None

    def _close_report_scroll(self, on_closed):
        if self.report_scroll_started is None:
            on_closed()
            return
        self.stage = "report_scroll_closing"
        now = time.monotonic()
        self.report_scroll_closing = max(now, self.report_scroll_started + SCROLL_OPEN_SECONDS + .16)
        generation = self.generation

        def finish():
            self._clear_report_scroll()
            on_closed()

        wait = self.report_scroll_closing - now
        self._later(round(wait * 1000), generation, lambda: self.sound.play("scroll_pickup"))
        self._later(round((wait + SCROLL_CLOSE_SECONDS + .17) * 1000), generation, finish)

    def _report_scroll_extent(self, now):
        if self.report_scroll_started is None:
            return 0.0
        elapsed = now - self.report_scroll_started
        if self.report_scroll_closing is not None and now >= self.report_scroll_closing:
            progress = 1 - (now - self.report_scroll_closing) / SCROLL_CLOSE_SECONDS
        else:
            progress = elapsed / SCROLL_OPEN_SECONDS
        return max(0.0, min(progress, 1.0))

    def _draw_report_scroll(self, opened):
        x, y = self._scroll_anchor("player")
        if opened < .13:
            self.canvas.create_image(x, y, image=self.parchment, tags="player_report_scroll")
            return
        x += 5 * opened
        y -= 5 * opened
        half_w = 8.5 + 2.5 * opened
        half_h = 2.5 + 6 * opened
        left, right, top, bottom = x-half_w, x+half_w, y-half_h, y+half_h
        canvas = self.canvas
        tag = "player_report_scroll"
        canvas.create_polygon(left, top+2, right-2, top, right, bottom-2, left+2, bottom,
                              fill="#d0aa72", outline="#90704c", tags=tag)
        canvas.create_line(left+2, top+2, right-2, top, fill="#e9c98e", tags=tag)
        canvas.create_line(left+2, bottom-1, right-1, bottom-3, fill="#a77c52", tags=tag)
        if opened > .55:
            for offset, length in ((-3, 10), (0, 12), (3, 8)):
                canvas.create_line(left+5, y+offset, left+5+length, y+offset-1,
                                   fill="#8b694d", tags=tag)

    def _draw_scrolls(self):
        draw_payload = self._draw_tablet if self.result_tablet else self._draw_scroll
        if self.scroll_transfer and not self.reward_owner:
            transfer = self.scroll_transfer
            progress = min(1.0, (time.monotonic()-transfer["start"]) / transfer["duration"])
            left = self._scroll_anchor(transfer["source"])
            right = self._scroll_anchor(transfer["target"])
            if left and right:
                # Actor transfers stay in a hand and change owner at the midpoint.
                if transfer["source"] != "desk" and transfer["target"] != "desk":
                    point = left if progress < .5 else right
                    draw_payload(*point)
                else:
                    x = left[0] + (right[0]-left[0])*progress
                    y = left[1] + (right[1]-left[1])*progress
                    draw_payload(x, y)
        elif (not self.reward_owner and self.scroll_owner not in (None, "desk")
              and (self.scroll_owner != "player" or self.report_scroll_started is None)
              and (self.stage != "work" or self.scroll_owner != "worker")):
            anchor = self._scroll_anchor(self.scroll_owner)
            if anchor:
                draw_payload(*anchor)
        if self.queue_transfer:
            transfer = self.queue_transfer
            progress = min(1.0, (time.monotonic() - transfer["start"])
                           / transfer["duration"])
            left = self._scroll_anchor("player")
            right = self._scroll_anchor("desk")
            x = left[0] + (right[0] - left[0]) * progress
            y = left[1] + (right[1] - left[1]) * progress
            self._draw_scroll(x, y)

    def _draw_tablet(self, x, y):
        canvas = self.canvas
        if "tablet" in self.object_assets:
            canvas.create_image(x, y, image=self.object_assets["tablet"], tags="result_tablet")
            return
        canvas.create_rectangle(x-10, y-7, x+10, y+7, fill="#94704a", outline="#ddbd89", tags="result_tablet")
        canvas.create_rectangle(x-7, y-4, x+7, y+4, fill="#42312b", outline="", tags="result_tablet")
        for offset in (-2, 1):
            canvas.create_line(x-5, y+offset, x+4, y+offset, fill="#cead82", tags="result_tablet")

    def _transfer_scroll(self, source, target, duration_ms, generation, on_arrive):
        self.scroll_transfer = {
            "source": source, "target": target,
            "start": time.monotonic(), "duration": max(duration_ms, 1)/1000,
        }

        def finish():
            self.scroll_transfer = None
            self.scroll_owner = target
            on_arrive()

        self._later(duration_ms, generation, finish)

    def _demo(self):
        if self.active_command:
            self._finish_active_job()
            return
        self._cancel_sequence()
        self._work()
        generation = self.generation

        self._later(1300, generation, self._deliver)

    def _start_intervention(self, guard):
        self.rebuke_sound_cycle = -1
        self.group_sound_events.clear()
        if self.intervention is not None:
            return
        previous_stage = self.stage
        self.intervention = (guard, time.monotonic())
        self.stage = "intervention"
        self._write(f"GUARD {guard} · the player intervenes.\n", "sys")

        def finish():
            self.intervention = None
            if guard == 7:
                self.worker_variant = "alt" if self.worker_variant == "worker" else "worker"
                self.active_command = None
                self.worker_x = self.worker_target = .36
                self.lord_x = self.lord_target = .72
                self.worker_pose = "idle"
                self.scroll_owner = None
                self.stage = "idle"
            else:
                self.stage = previous_stage
                self.scroll_owner = "worker"
                self.result_tablet = True
            self.caption.configure(text="READY · /help" if self.stage == "idle" else "LORD · reviewing the blocked delegation")
            self._scene()

        duration = 11400 if guard == 6 else round((GROUP_SWORD_END + 4.5) * 1000)
        self._later(duration, self.generation, finish)
        self._scene()

    def _draw_intervention(self):
        canvas = self.canvas
        guard, started = self.intervention
        elapsed = time.monotonic() - started

        def travel(start, end, begin, duration):
            progress = max(0, min(1, (elapsed - begin) / duration))
            return start + (end - start) * progress

        def person(image, x, tag):
            canvas.create_image(x, 96, image=image, anchor="s", tags=tag)

        self._draw_desks()
        walking = (self.tick // 4) % 2
        slots = ((58, "alt"), (120, "worker"), (182, "alt"), (.36 * 960, self.worker_variant))
        if guard == 6:
            self._draw_rebuke(elapsed, travel, person, slots, walking)
            return
        player_x, player_pose = 870, "player"
        lord_x, lord = 650, self.sprites["lord_right"]
        if elapsed < 1.65:
            for x, variant in slots:
                person(self.sprites[variant], x, "intervention_attendant")
            if elapsed < .18:
                self.caption.configure(text="GUARD 7 · the player rises")
            elif elapsed < 1.08:
                self.caption.configure(text="PLAYER · approaches LORD")
                player_x = travel(870, 733, .18, .9)
                player_pose = "player_standing" if elapsed < .29 else f"player_stride_{1 + walking}"
            else:
                player_x, player_pose = 733, "player_order"
                self.caption.configure(text="PLAYER → LORD · The sword ceremony. All four.")
                self._bubble(player_x - 8, 41, -1)
        elif elapsed < GROUP_SWORD_END:
            lord_x = travel(650, 430, 1.65, .9)
            lord = self._draw_group_sword(elapsed, travel, person, slots, walking)
            if elapsed < 2.55:
                player_x = travel(733, 870, 1.65, .9)
                player_pose = f"player_return_{1 + walking}"
        elif elapsed < GROUP_SWORD_END + .8:
            if "replacements" not in self.group_sound_events:
                self.group_sound_events.add("replacements")
                self.sound.say("player_replacements")
            lord_x = 430
            self.caption.configure(text="PLAYER → LORD · Bring four new attendants.")
            canvas.create_text(lord_x, 20, text="!", fill=GOLD, font=("Cascadia Mono", 14, "bold"), tags="lord_shocked")
            self._bubble(player_x - 10, 48, -1)
        elif elapsed < GROUP_SWORD_END + 2.1:
            self.caption.configure(text="LORD · leaves to summon replacements")
            lord_x = travel(430, -75, GROUP_SWORD_END + .8, 1.1)
            lord = self.sprites[f"lordleftwalk{walking}"]
        else:
            self.caption.configure(text="LORD · returns with four new attendants")
            if "recruits" not in self.group_sound_events:
                self.group_sound_events.add("recruits")
                self.sound.play("boots")
                self.sound.witnesses("witness_murmur")
            lord_x = travel(-32, .72 * 960, GROUP_SWORD_END + 2.1, 1.8)
            lord = self.sprites[f"lordwalk{walking}"] if elapsed < GROUP_SWORD_END + 3.9 else self.sprites["lord"]
            for index, (x, variant) in enumerate(reversed(slots)):
                if index == 0:
                    variant = "alt" if variant == "worker" else "worker"
                begin = GROUP_SWORD_END + 2.25 + .16 * index
                recruit_x = travel(-45, x, begin, 1.65)
                pose = f"walkR{walking}" if elapsed < begin + 1.65 else "stand"
                image = self._worker_pose_image(variant, pose, 1) or self.sprites[variant]
                person(image, recruit_x, "intervention_recruit")
        player = self.sprites[player_pose]
        person(player, player_x, "intervention_player")
        person(lord, lord_x, "intervention_lord")

    def _draw_group_sword(self, elapsed, travel, person, slots, walking):
        line = tuple(reversed(slots))
        if elapsed < GROUP_SWORD_START:
            approaching = elapsed < 2.55
            self.caption.configure(text="LORD · calls all four forward" if not approaching else "LORD · approaches the attendants")
            for x, variant in line:
                pose = "stand" if approaching else "startled"
                image = self._worker_pose_image(variant, pose, 1) or self.sprites[variant]
                person(image, x, "intervention_attendant")
                if not approaching:
                    self.canvas.create_text(x, 27, text="!", fill=GOLD, tags="attendant_startled")
            if not approaching:
                if "summon" not in self.group_sound_events:
                    self.group_sound_events.add("summon")
                    self.sound.say("lord_summon")
                    self.sound.witnesses("witness_gasp")
                self._bubble(415, 46, -1)
            return self.sprites[f"lordleftwalk{walking}" if approaching else "lord"]

        turn = int((elapsed - GROUP_SWORD_START) / GROUP_SWORD_TURN)
        turn_start = GROUP_SWORD_START + turn * GROUP_SWORD_TURN
        beat = elapsed - turn_start
        for x, variant in line[turn + 1:]:
            image = self._worker_pose_image(variant, "crouch", 1) or self.sprites[variant]
            person(image, x, "intervention_attendant")

        start_x, variant = line[turn]
        x = travel(start_x, 376, turn_start, .86)
        self.caption.configure(text=f"GUARD 7 · attendant {turn + 1} of 4")
        if beat < .86:
            pose = f"walkR{walking}"
            lord_image = self.sprites["lord"]
        elif beat < 1.18:
            pose = "kneel"
            lord_image = self.guard_assets.get("lord_sword_hold", self.sprites["lord"])
        elif beat < 1.5:
            pose = "kneel"
            lord_image = self.guard_assets.get("lord_sword_raise", self.sprites["lord"])
        else:
            lord_image = self.guard_assets.get("lord_sword_low", self.sprites["lord"])
            if turn not in self.group_sound_events:
                self.group_sound_events.add(turn)
                self.sound.play("swish")
            if beat < 1.72:
                pose = "recoil"
            elif beat < 1.91:
                pose = "buckle"
            elif beat < 2.18:
                pose = "flat"
            else:
                step = int((beat - 2.18) / .09)
                if step <= 4:
                    self._draw_sword_shadow(x, step)
                return lord_image
        image = self._worker_pose_image(variant, pose, 1) or self.sprites[variant]
        person(image, x, "intervention_subject")
        return lord_image

    def _draw_rebuke(self, elapsed, travel, person, slots, walking):
        for index, (x, variant) in enumerate(slots[:-1]):
            pose = "startled" if 6.12 <= elapsed < 6.64 else "crouch" if 6.64 <= elapsed < 8.04 else "stand"
            facing = 1
            if 8.04 <= elapsed < 8.86:
                pose = "whisper" if index == 1 else "listen"
                facing = -1 if index == 2 else 1
            image = self._worker_pose_image(variant, pose, facing) or self.sprites[variant]
            person(image, x, "intervention_attendant")
        if 6.12 <= elapsed < 8.86 and "rebuke_gasp" not in self.group_sound_events:
            self.group_sound_events.add("rebuke_gasp")
            self.sound.witnesses("witness_gasp")
        if 8.04 <= elapsed < 8.86 and "rebuke_whisper" not in self.group_sound_events:
            self.group_sound_events.add("rebuke_whisper")
            self.sound.witnesses("witness_whisper")

        worker_x = travel(self.worker_x * 960, 523, 0, .95)
        lord_x = travel(self.lord_x * 960, 561, 0, .95)
        player_x = 870
        line = ""
        tablet = None
        if elapsed < .95:
            self.caption.configure(text="GUARD 6 · the player interrupts the repeated order")
            lord_pose = f"lordwalk{walking}" if self.lord_x * 960 < 561 else f"lordleftwalk{walking}"
            worker_pose = f"walkR{walking}" if self.worker_x * 960 < 523 else f"walkL{walking}"
        elif elapsed < 1.5:
            self.caption.configure(text="ARTISAN → LORD · hands over the tablet")
            lord_pose, worker_pose = "lord_reach", "deliver"
            tablet = self._worker_payload_anchor(worker_x, worker_pose, 1)
        elif elapsed < 2.55:
            self.caption.configure(text="LORD and the artisan approach the player")
            worker_x = travel(523, 631, 1.5, 1.05)
            lord_x = travel(561, 743, 1.5, 1.05)
            lord_pose, worker_pose = f"lordwalk{walking}", f"walkR{walking}"
        elif elapsed < 3.5:
            self.caption.configure(text="PLAYER → LORD")
            worker_x, lord_x = 631, 743
            lord_pose, worker_pose = "lord_kneel", "stand"
            line = "LORD! You sent it back again."
        elif elapsed < 4.9:
            self.caption.configure(text="PLAYER → ARTISAN")
            worker_x, lord_x = travel(631, 610, 3.65, .22), 743
            lord_pose = "lord_kneel"
            worker_pose = "recoil" if elapsed < 4 else "kneel"
            line = "Show him where it failed!"
        else:
            worker_x, lord_x, worker_pose, lord_pose, tablet = self._rebuke_return(elapsed, travel, walking)

        worker = self._worker_pose_image(self.worker_variant, worker_pose) or self.sprites[self.worker_variant]
        person(worker, worker_x, "intervention_attendant")
        person(self.guard_assets.get(lord_pose) or self.sprites[lord_pose], lord_x, "intervention_lord")
        person(self.sprites["player"], player_x, "intervention_player")
        if tablet is not None:
            tablet_x, tablet_y = tablet
        elif elapsed < .95:
            facing = -1 if worker_pose.startswith("walkL") else 1
            tablet_x, tablet_y = self._worker_payload_anchor(worker_x, worker_pose, facing)
        elif lord_pose == "lord_kneel":
            tablet_x, tablet_y = lord_x + 16, 70
        else:
            tablet_x, tablet_y = lord_x + (19 if elapsed < 4.9 else -19), 62
        self._draw_tablet(tablet_x, tablet_y)
        if line:
            canvas = self.canvas
            font = ("Cascadia Mono", 9, "bold")
            canvas.create_rectangle(player_x - 217, 8, player_x - 7, 28,
                                    fill=BG, outline=GOLD, tags="player_rebuke")
            canvas.create_line(player_x - 49, 28, player_x - 19, 39,
                               player_x - 25, 28, fill=GOLD, tags="player_rebuke")
            canvas.create_text(player_x - 112, 18, text=line, fill=GOLD,
                               font=font, tags="player_rebuke")

    def _rebuke_return(self, elapsed, travel, walking):
        lord_left, lord_right = f"lordleftwalk{walking}", f"lordwalk{walking}"
        worker_left, worker_right = f"walkL{walking}", f"walkR{walking}"
        if elapsed < 5.3:
            self.caption.configure(text="LORD · sets the tablet down before the ceremony")
            lord_x = travel(743, 805, 4.9, .4)
            worker_x = travel(610, 527, 4.9, 1.22)
            return worker_x, lord_x, worker_left, lord_right, (lord_x + 19, 62)
        if elapsed < 6.12:
            self.caption.configure(text="GUARD 6 · LORD returns to the artisan")
            lord_x = travel(805, 580, 5.3, .82)
            worker_x = travel(610, 527, 4.9, 1.22)
            return worker_x, lord_x, worker_left, lord_left, (824, 62)
        if elapsed < 8.04:
            cycle, beat = divmod(elapsed - 6.12, .64)
            self.caption.configure(text=f"GUARD 6 · ceremonial reprimand {int(cycle) + 1}/3")
            if beat < .24:
                lord_pose, worker_pose = "lord_whip_coil", "stand"
            elif beat < .46:
                lord_pose, worker_pose = "lord_whip_extend", "recoil"
                strike = int(cycle)
                if strike != self.rebuke_sound_cycle:
                    self.rebuke_sound_cycle = strike
                    self.sound.whip_cue(first=strike == 0)
            else:
                lord_pose, worker_pose = "lord_whip_lower", "kneel"
            return 527, 580, worker_pose, lord_pose, (824, 62)
        if elapsed < 8.86:
            self.caption.configure(text="LORD · retrieves the tablet")
            lord_x = travel(580, 805, 8.04, .82)
            return 527, lord_x, "kneel", lord_right, (824, 62)
        if elapsed < 9.65:
            self.caption.configure(text="LORD · carries the tablet back to the artisan")
            lord_x = travel(805, 650, 8.86, .79)
            worker_x = travel(527, 615, 8.86, .79)
            hand = 19 - 38 * min(1, (elapsed - 8.86) / .16)
            return worker_x, lord_x, worker_right, lord_left, (lord_x + hand, 62)
        if elapsed < 10.05:
            self.caption.configure(text="LORD → ARTISAN · returns the tablet")
            tablet = self._worker_payload_anchor(615, "deliver", 1)
            return 615, 650, "deliver", "lord_reach", tablet

        self.caption.configure(text="ARTISAN · returns with the tablet")
        worker_x = travel(615, self.worker_x * 960, 10.05, 1.2)
        lord_x = travel(650, self.lord_x * 960, 10.05, 1.2)
        lord_pose = lord_right if self.lord_x * 960 >= 650 else lord_left
        moving = elapsed < 11.25
        worker_pose = worker_left if moving else "stand"
        facing = -1 if moving else (1 if lord_x >= worker_x else -1)
        tablet = self._worker_payload_anchor(worker_x, worker_pose, facing)
        return worker_x, lord_x, worker_pose, lord_pose, tablet

    def _guard(self, n):
        if n in (6, 7):
            self._start_intervention(n)
            return
        if n not in (1, 2, 3, 4, 5):
            self._write(f"GUARD {n} · no action.\n", "ok")
            return
        if self.active_command:
            if self.stage != "work":
                self._write("Guard previews are available while the artisan is working.\n", "sys")
                return
            # Stale only the auto-finish for the current work interval. The
            # shared GUI generation stays valid so queue placements continue.
            self.job_generation += 1
        else:
            self._cancel_sequence()
        generation = self.generation
        if n in (1, 3, 5):
            self.guard_mode = "whip"
            self.witness_reaction_started = time.monotonic()
            self._write(f"GUARD {n} · theatrical whip reprimand, offstage arc only.\n", "sys")
            self.stage, self.worker_pose = "guard_approach_whip", "stand"
            self.lord_pose = "stand"
            self.worker_target = GUARD_WORKER_X
            self.lord_target = GUARD_LORD_X
            self.caption.configure(text=f"GUARD {n} · symbolic reprimand · witnesses recoil")
            self._scene()
            self._wait_for_guard_pair(generation,
                                      lambda: self._start_whip_cue(generation))
        elif n in (2, 4):
            self._start_sword_guard(f"GUARD {n}", generation)

    def _start_sword_guard(self, label, generation):
        self.guard_mode = "sword"
        self._write(f"{label} · sword-shadow dismissal; a new artisan is called.\n", "sys")
        self.stage, self.worker_pose = "guard_approach_sword", "stand"
        self.lord_pose = "stand"
        self.worker_target = GUARD_WORKER_X
        self.lord_target = GUARD_LORD_X
        self.caption.configure(text=f"{label} · non-graphic sword-shadow dismissal")
        self._scene()
        self._wait_for_guard_pair(generation, lambda: self._start_sword_cue(generation))

    def _wait_for_guard_pair(self, generation, on_arrive):
        if generation != self.generation:
            return
        ready = (abs(self.worker_x - GUARD_WORKER_X) <= .006 and
                 abs(self.lord_x - GUARD_LORD_X) <= .006)
        if not ready:
            self._later(40, generation,
                        lambda: self._wait_for_guard_pair(generation, on_arrive))
            return
        self.worker_x = self.worker_target = GUARD_WORKER_X
        self.lord_x = self.lord_target = GUARD_LORD_X
        on_arrive()

    def _start_whip_cue(self, generation):
        self.whip_cycles = 0
        self._whip_coil(generation)

    def _whip_coil(self, generation):
        self.stage, self.worker_pose = "guard_whip_coil", "stand"
        self.caption.configure(
            text=f"GUARD · ceremonial coil {self.whip_cycles + 1}/3"
        )
        self._scene()
        self._later(240, generation, lambda: self._whip_extend(generation))

    def _whip_extend(self, generation):
        self.stage = "guard_whip"
        self.worker_pose = "stand"
        self.sound.whip_cue(first=self.whip_cycles == 0)
        self.caption.configure(
            text=f"GUARD · extended ceremonial cue {self.whip_cycles + 1}/3"
        )
        self._scene()
        self._later(220, generation, lambda: self._whip_recoil(generation))

    def _whip_recoil(self, generation):
        self.stage = "guard_recoil"
        self.worker_pose = "stand"
        self.whip_cycles += 1
        self.caption.configure(
            text=f"GUARD · lowered cue; artisan reacts {self.whip_cycles}/3"
        )
        self._scene()
        if self.whip_cycles < 3:
            self._later(180, generation, lambda: self._whip_coil(generation))
        else:
            self._later(180, generation,
                        lambda: self._fall_then_apologize(generation))

    def _start_sword_cue(self, generation):
        self.stage, self.worker_pose = "guard_sword", "kneel"
        self.witness_reaction_started = time.monotonic()
        self.caption.configure(text="GUARD · Lord draws the sword in warning")
        self._scene()
        self._later(360, generation, lambda: self._sword_raise(generation))

    def _fall_then_apologize(self, generation):
        self.stage = "guard_fall"
        self.worker_pose = "stand"
        self.worker_target = GUARD_WORKER_X
        self._scene()
        self._later(340, generation, lambda: self._settle_whip_fall(generation))

    def _settle_whip_fall(self, generation):
        self.stage = "guard_down"
        self._scene()
        self._later(360, generation,
                    lambda: self._start_witness_whisper(
                        generation, lambda: self._recover_whip(generation)))

    def _start_witness_whisper(self, generation, on_done):
        self.stage = "guard_whisper"
        self.whisper_started = time.monotonic()
        self.caption.configure(text="WITNESSES · exchange a quiet look")
        self._scene()
        self._later(1050, generation, on_done)

    def _recover_whip(self, generation):
        self.stage = "guard_recover"
        self.caption.configure(text="ARTISAN · recovery begins; witnesses settle")
        self._scene()
        self._later(360, generation, lambda: self._apologize(generation))

    def _apologize(self, generation):
        self.stage, self.worker_pose = "guard_apology", "kneel"
        self.caption.configure(text="ARTISAN · kneels in apology; witnesses settle")
        self._scene()
        self._later(720, generation, lambda: self._lord_respond(generation))

    def _lord_respond(self, generation):
        self.stage = "guard_response"
        self.caption.configure(text="LORD · accepts the apology")
        self._scene()
        self._later(600, generation, lambda: self._return_to_work(generation))

    def _return_to_work(self, generation):
        self.stage, self.worker_pose = "guard_rise", "stand"
        self.worker_target = GUARD_WORKER_X
        self.caption.configure(text="ARTISAN · rises after the apology")
        self._scene()
        self._later(420, generation, lambda: self._dismiss_and_return(generation))

    def _dismiss_and_return(self, generation):
        self.stage, self.worker_pose = "guard_gesture", "stand"
        self.worker_target = .36
        self.caption.configure(text="LORD · dismisses the artisan back to the bench")
        self._scene()
        self._later(650, generation, lambda: self._resume_work(generation))

    def _resume_work(self, generation):
        self.stage, self.worker_pose = "guard_work", "work"
        self.worker_target = .36
        self.caption.configure(text="ARTISAN · returns to the workbench")
        self._scene()
        self._later(900, generation, lambda: self._finish_guard(generation))

    def _sword_replace(self, generation):
        self.replacement_variant = "worker" if self.worker_variant == "alt" else "alt"
        # Call forward the witness whose A/B appearance matches the new worker.
        self.replacement_witness_slot = 1 if self.replacement_variant == "worker" else 2
        self.replacement_x = self.replacement_target = (120 if self.replacement_witness_slot == 1 else 182) / 960
        self.stage = "guard_replacement_call"
        self.caption.configure(text="LORD · calls the next worker")
        self.sound.clear_dialogue()
        self._replacement_line("lord_next", generation, self._replacement_approach)

    def _replacement_line(self, line, generation, on_done):
        self.sound.say(line)
        self._scene()
        delay = max(600, self.sound.line_duration(line)) + 120
        self._later(delay, generation, lambda: on_done(generation))

    def _replacement_approach(self, generation):
        self.stage = "guard_replacement"
        self.replacement_target = GUARD_WORKER_X
        self.caption.configure(text="NEW WORKER · approaches the Lord")
        self._scene()
        self._wait_for_replacement(generation, self._replacement_kneel)

    def _wait_for_replacement(self, generation, on_arrive):
        if generation != self.generation or self.replacement_x is None:
            return
        if abs(self.replacement_x - self.replacement_target) > .006:
            self._later(40, generation, lambda: self._wait_for_replacement(generation, on_arrive))
            return
        self.replacement_x = self.replacement_target
        on_arrive(generation)

    def _replacement_kneel(self, generation):
        self.stage = "guard_replacement_kneel"
        self.caption.configure(text="NEW WORKER · kneels before the Lord")
        self._replacement_line("worker_my_lord", generation, self._replacement_order)

    def _replacement_order(self, generation):
        self.stage = "guard_replacement_order"
        self.caption.configure(text="LORD · sends the new worker to the bench")
        self._replacement_line("lord_to_work", generation, self._replacement_return)

    def _replacement_return(self, generation):
        self.stage = "guard_replacement_return"
        self.replacement_target = .36
        self.caption.configure(text="NEW WORKER · walks to the bench")
        self._scene()
        self._wait_for_replacement(generation, self._finish_guard)

    def _sword_raise(self, generation):
        self.stage = "guard_raise"
        self.caption.configure(text="GUARD · sword raised as a distant warning")
        self._scene()
        self._later(360, generation, lambda: self._sword_sweep(generation))

    def _sword_sweep(self, generation):
        self.stage = "guard_sweep"
        self.caption.configure(text="GUARD · abstract sweep passes clear of the artisan")
        self._scene()
        self._later(420, generation, lambda: self._sword_fall(generation))

    def _sword_fall(self, generation):
        self.stage = "sword_fall"
        self.worker_target = GUARD_WORKER_X
        self.caption.configure(text="ARTISAN · theatrical fall, no contact shown")
        self._scene()
        self._later(340, generation, lambda: self._sword_down(generation))

    def _sword_down(self, generation):
        self.stage = "sword_down"
        self._scene()
        self._later(360, generation,
                    lambda: self._start_witness_whisper(
                        generation, lambda: self._sword_dissolve(generation, 0)))

    def _sword_dissolve(self, generation, step):
        self.stage = "guard_dissolve"
        self.dissolve_step = step
        self._scene()
        if step < 4:
            self._later(90, generation, lambda: self._sword_dissolve(generation, step + 1))
        else:
            self._sword_replace(generation)

    def _finish_guard(self, generation):
        replaced = self.replacement_x is not None
        if replaced:
            self.worker_x = self.replacement_x = self.replacement_target
            self.worker_variant = self.replacement_variant
        active = self.active_command is not None
        rated = self.rating_sword
        self.rating_sword = False
        self.stage = "work" if active else "rating_done" if rated else "idle"
        self.worker_pose = "work" if active else "idle"
        self.worker_target = .24 if rated and not replaced else .36
        self.lord_target = .72
        self.lord_pose = "stand"
        self.replacement_x = None
        self.replacement_witness_slot = None
        self.witness_reaction_started = None
        self.whisper_started = None
        if active:
            self.caption.configure(text=f"WORK · {self.active_command}")
        elif rated:
            self.caption.configure(text="RATING · 0/5")
        else:
            self.caption.configure(text="READY · replacement at the workbench" if replaced else "READY · /help")
        self._scene()
        if active:
            self._process_next_receipt()
        elif rated:
            self._finish_rating_choice()

    def _animate(self):
        now = time.monotonic()
        dt = min(.1, now - self.last_time)
        self.last_time = now
        self.tick += 1
        delta = self.worker_target - self.worker_x
        if abs(delta) > .002:
            step = min(abs(delta), .42 * dt)
            self.worker_x += math.copysign(step, delta)
        else:
            self.worker_x = self.worker_target
        lord_delta = self.lord_target - self.lord_x
        if abs(lord_delta) > .002:
            self.lord_x += math.copysign(min(abs(lord_delta), .34 * dt), lord_delta)
        else:
            self.lord_x = self.lord_target
        if self.replacement_x is not None:
            repl_delta = self.replacement_target - self.replacement_x
            self.replacement_x += math.copysign(min(abs(repl_delta), .42 * dt), repl_delta)
        self._scene()
        self.root.after(40, self._animate)

    def run(self):
        self.root.mainloop()

    def _toggle_sound(self):
        self.sound_button.configure(text="Sound on" if self.sound.toggle() else "Sound off")


if __name__ == "__main__":
    CourtMock().run()
