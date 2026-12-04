"""Local sound cues for the animated court."""
import os
import time
import wave
from collections import deque
from pathlib import Path

try:
    import winsound
except ImportError:
    winsound = None


SOUNDS = Path(__file__).resolve().parents[1] / "assets" / "gui" / "sound"
# Recorded foley from Warsong (CC0), https://warsong.pages.dev/sounds/rpg/.
# Witness recordings by craigsmith (CC0), https://freesound.org/s/480773/
# and https://freesound.org/s/438384/.
# Small-group murmur by SpliceSound (CC0), https://freesound.org/s/260124/.
# The handoff cue is the existing My Lord desk sound.
STAGE_SOUNDS = {
    "intake": "boots", "intake_kneel": "cloth", "pick_scroll": "scroll_pickup",
    "lord_carry_to_worker": "boots", "work_start": "scroll_pickup",
    "dispatched": "scroll_pickup", "active_report": "boots", "report_carry": "boots",
    "report_arrival": "cloth", "report_handoff": "cloth", "issue_return": "boots",
    "rating_approach": "boots", "rating_return": "boots",
    "guard_approach_whip": "boots", "guard_approach_sword": "boots",
    "guard_whip_coil": "cloth", "guard_sword": "metal",
    "guard_sweep": "swish", "guard_down": "ground_scuff", "sword_down": "ground_scuff",
    "guard_recover": "cloth", "guard_replacement": "boots",
    "guard_replacement_kneel": "cloth", "guard_replacement_return": "boots",
    "guard_gesture": "scroll_pickup", "intervention": "boots",
}
STAGE_DIALOGUE = {
    "intake_kneel": ("lord_intake",),
    "worker_report_handoff": ("worker_report", "lord_receive"),
    "report_handoff": ("lord_deliver",),
    "issue_report": ("worker_retry",),
    "issue_response": ("lord_retry",),
    "guard_apology": ("worker_apology",),
    "guard_gesture": ("lord_resume",),
}
WITNESS_SOUNDS = {
    "guard_approach_whip": "witness_gasp",
    "guard_sword": "witness_gasp",
    "guard_whisper": "witness_whisper",
}


class SceneSound:
    def __init__(self, root):
        self.enabled = winsound is not None
        self.root = root
        self.stage = "idle"
        self.approval = None
        self.reward = None
        self.worker_pose = None
        self.started_work = False
        self.bench_activity = None
        self.next_pen_stroke = 0.0
        self.lines = deque()
        self.voice_timer = None
        self.speaker = None
        self.deferred_handoff = False
        self.clips = {}
        self.mixer, self.fx_channel, self.voice_channel, self.witness_channel = None, None, None, None
        self.narrator_channel = None
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        try:
            from pygame import mixer
        except ImportError:
            pass
        else:
            try:
                mixer.init()
                self.mixer = mixer
                self.fx_channel = mixer.Channel(0)
                self.voice_channel = mixer.Channel(1)
                self.witness_channel = mixer.Channel(2)
                self.narrator_channel = mixer.Channel(3)
                self.enabled = True
            except RuntimeError:
                pass
        root.bind("<Destroy>", self._destroy, add="+")

    def play(self, cue):
        if not self.enabled:
            return
        if self.fx_channel is None and self.speaker:
            self.deferred_handoff |= cue == "handoff"
            return
        self._play_clip(cue, self.fx_channel)

    def witnesses(self, cue):
        if self.enabled:
            if self.witness_channel is not None:
                self._play_clip(cue, self.witness_channel)
            elif self.speaker is None:
                self.play(cue)

    def _play_clip(self, cue, channel):
        path = SOUNDS / f"{cue}.wav"
        try:
            if channel is not None:
                if cue not in self.clips:
                    self.clips[cue] = self.mixer.Sound(str(path))
                clip = self.clips[cue]
                channel.play(clip)
                return round(1000 * clip.get_length())
            with wave.open(str(path), "rb") as clip:
                duration = round(1000 * clip.getnframes() / clip.getframerate())
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return duration
        except (OSError, RuntimeError, wave.Error):
            return 0

    def observe(self, stage, activity, approval, reward, *, worker_pose=None,
                reward_score=None, at_bench=True):
        stage_changed = stage != self.stage
        cue = STAGE_SOUNDS.get(stage) if stage_changed else None
        dialogue = STAGE_DIALOGUE.get(stage, ()) if stage_changed else ()
        if stage in {"idle", "intake", "pick_scroll", "dispatched", "work_start"}:
            self.started_work = False
        if stage == "lord_carry_to_worker" and worker_pose == "accept" and self.worker_pose != "accept":
            dialogue = ("lord_dispatch", "worker_accept")
        bench_activity = (activity if stage == "work" and at_bench and approval != "worker"
                          and activity in {"writing", "tools"} else None)
        if bench_activity == "writing" and not self.started_work:
            self.started_work = True
            dialogue = ("worker_work",)
        now = time.monotonic()
        if bench_activity == "writing" and (self.bench_activity != "writing" or
                                            now >= self.next_pen_stroke):
            if self.fx_channel is None or not self.fx_channel.get_busy():
                cue = "pen"
            self.next_pen_stroke = now + 1.8
        elif bench_activity == "tools" and self.bench_activity != "tools":
            cue = "bench"
        self.bench_activity = bench_activity
        if reward == "to_lord" and reward != self.reward:
            dialogue = ("lord_reward",)
        if reward == "held_by_worker" and reward != self.reward:
            cue = "coins" if reward_score in (4, 5) else "cloth"
            dialogue = ("worker_reward",)
        if approval and approval != self.approval:
            self.clear_dialogue()
            dialogue = ("worker_approval" if approval == "worker" else "lord_approval",)
        self.stage, self.approval, self.reward = stage, approval, reward
        self.worker_pose = worker_pose
        if cue:
            self.play(cue)
        if stage_changed and stage in WITNESS_SOUNDS:
            self.witnesses(WITNESS_SOUNDS[stage])
        self.say(*dialogue)

    def say(self, *lines):
        if not self.enabled or not lines:
            return
        self.lines.extend(lines)
        if self.voice_timer is None:
            self._next_line()

    def whip_cue(self, first):
        self.play("whip")
        if first and self.enabled:
            self.clear_dialogue()
            if self.narrator_channel is not None:
                self._play_clip("narrator_whip", self.narrator_channel)
            else:
                self.say("narrator_whip")

    @staticmethod
    def line_duration(cue):
        try:
            with wave.open(str(SOUNDS / f"{cue}.wav"), "rb") as clip:
                return round(1000 * clip.getnframes() / clip.getframerate())
        except (OSError, wave.Error):
            return 0

    def _next_line(self):
        self.voice_timer = None
        self.speaker = None
        while self.lines:
            line = self.lines.popleft()
            duration = self._play_clip(line, self.voice_channel)
            if duration:
                self.speaker = line.split("_", 1)[0]
                self.voice_timer = self.root.after(duration + 65, self._next_line)
                return
        if self.deferred_handoff:
            self.deferred_handoff = False
            self.play("handoff")

    def clear_dialogue(self):
        self.lines.clear()
        if self.voice_timer is not None:
            self.root.after_cancel(self.voice_timer)
            self.voice_timer = None
        if self.voice_channel is not None:
            self.voice_channel.stop()
        elif self.speaker and winsound is not None:
            winsound.PlaySound(None, 0)
        self.speaker = None

    def toggle(self):
        if self.mixer is not None or winsound is not None:
            self.enabled = not self.enabled
            if not self.enabled:
                self._stop()
        return self.enabled

    def _stop(self):
        self.deferred_handoff = False
        self.clear_dialogue()
        if self.fx_channel is not None:
            self.fx_channel.stop()
            self.witness_channel.stop()
            self.narrator_channel.stop()
        elif winsound is not None:
            winsound.PlaySound(None, 0)

    def _destroy(self, event):
        if event.widget is self.root:
            self._stop()
