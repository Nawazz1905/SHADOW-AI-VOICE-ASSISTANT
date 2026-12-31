"""Local wake word and speech output; cloud speech recognition only after waking.

Microphone audio stays in memory and is discarded until the wake word is heard. Then what is said is sent for
recognition. For a few seconds after an answer, and while SHADOW speaks, the owner can go on without the wake word.
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import io
import logging
import os
import queue
import random
import re
import threading
import time
import wave
from pathlib import Path

import numpy as np

from .config import ROOT
from .gateway import NoProvider
from .owner import PHRASES, Owner
from .security import unmark
from .winaudio import microphone

log = logging.getLogger("shadow.voice")
MODELS = Path(os.environ.get("SHADOW_MODELS") or ROOT / "runtime" / "models")
RATE = 16000
BLOCK = 1600  # 0.1 seconds
START_WITHIN = 8  # seconds to begin talking after the wake word
FOLLOW_WITHIN = 8  # seconds to go on after an answer
FOLLOW_UPS = 8  # then the wake word is needed again
PAUSE = 0.4  # seconds of silence that end what was said; going on before the answer starts still counts
WAIT = 1.5  # seconds at most that an answer waits because something is still heard; a video in the room never stops
NEAR = 11  # dB below the owner's own loudness that still counts as them; a television, a fan or people further away are quieter
STRANGER = 0.08  # likeness below which it is surely somebody else. The owner over another microphone was once heard at 0.20
LOUDER = 8  # dB above SHADOW's own echo before talking over it counts as an interruption
MUTED = "The microphone is muted in Windows, so I hear nothing."
HINT = "Shadow, haan yaar, theek hai. Chrome, Claude, WhatsApp, Telegram, YouTube, Classroom, event calendar, yourself."  # for the names and the mix of languages; never a command, because silence can come back as this text
INVENTED = re.compile(r"(?i)^\W*((shadow|haan|yaar|theek hai|thank you( (so|very) much)?|thanks( for watching)?|please subscribe|bye|you)\W*)+$")
# What recognition writes for music, breath or a cough: thanks in other languages, film credits, one letter over and over.
NOISE = re.compile(r"(?i)^\W*(?:(?:grazie(?: a tutti| mille)?|gracias|merci(?: beaucoup)?|obrigad[oa]|danke(?: sch\u00f6n)?|sous-titr\w+.*|untertitel.*|subtitles? by.*|.*amara\.org.*)\W*|(?:\w-)*(\w)-\1-\1(?:-\w+)*\W*)$")
HUM = re.compile(r"(?i)^\W*(?:(?:m+[ -]?h+m+|h+m+|m+m+|u+g+h+|a+r+g+h+)\W*)+$")
# "Can you please shut the fuck up for a while?", "I asked you to shut up, not thank you": silence at once, until her name is said again.
SHUSH = re.compile(r"(?i)^(?!.*\b(?:don'?t|never|do not|he|she|they|him|her|them)\b)\W*(?:[\w']+\W+){0,7}?shut (?:(?:the \w+ )?up|your mouth)\b(?!\W*(?:and|then)\b)[^?]{0,45}\??\W*$")
# "Shadow, chill, I'm not talking with you", "I'll let you know when I need you": they are with somebody else.
NOT_YOU = re.compile(r"(?i)^(?!.*\b(?:why|remind|because)\b)(?=.{4,130}$)(?:.*\b(?:i'?m|i am|i was|we'?re|we are) not (?:talking|speaking) (?:to|with) (?:you|u)\b.*|.*\b(?:i'?m|i am) (?:talking|speaking) (?:to|with) (?:someone|somebody|my|him|her|them|another)\b.*|.*\bi(?:'?ll| will) (?:talk|speak)(?: (?:to|with) (?:you|u))? later\b.*|.*\bi(?:'?ll| will) (?:let you know|call you|tell you|ping you|ask you) (?:when|if|once) i need\b.*|\W*(?:(?:shadow|just|please|ok|okay|yaar|hey)\W+)*(?:chill|relax|not you)(?: (?:out|now|shadow|yaar|bro))*\W*)$")
LET_ME = re.compile(r"(?i)^(?=.{4,90}$).*\b(?:wait|hold on|ruko|one second|no)\b.*\b(?:let me (?:complete|finish|talk|speak)|i'?m not (?:done|finished))\b.*$")
# Speech recognition writes Telugu or murmuring in letters nobody here uses.
FOREIGN = re.compile(r"[\u0370-\u052F\u0590-\u05FF\u0E00-\u0E7F\u1100-\u11FF\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]")
THANKS = re.compile(r"(?i)^\W*thank(?:s| you)(?: (?:so|very) much)?\W*$")
# Measured on 51 wake phrases in 4 voices: 50 heard, none falsely in 89 s of similar speech.
WAKE = "▁SHA D OW :1.0 #0.15 @SHADOW\n▁HE Y ▁SHA D OW :1.0 #0.15 @SHADOW"
NOT_WAKE = "▁SHA LL OW :1.5 #0.1 @SHALLOW"  # listened for as well, so that "shallow" is not taken for her name
GOODBYE = re.compile(r"(?i)^(ok(ay)? |thanks?,? )?(good ?bye|bye( bye)?|stop listening|go to sleep|that'?s all)( shadow)?[.! ]*$")
QUIET = re.compile(r"(?i)^((ok(ay)?|hey|no|shadow|please|just)[, ]+)*(stop([, .]+(stop|it|talking|there|speaking|please))*|shut up|be quiet|quiet|enough|never ?mind|wait|hold on|cancel|bas( karo?)?|ruko|ruk jao?|chup( raho?| ho jao?)?|रुको|रुक जाओ?|बस( करो?)?|चुप( रहो| हो जाओ)?)([, ]+(shadow|please|yaar))*[.!, ।]*$")
MIC_OFF = re.compile(r"(?i)^(please )?(mute|turn off|switch off)( the| your)? (mic|microphone)( please)?[.! ]*$")
# Listening noises, not interruptions.
NODDING = re.compile(r"(?i)^((m+|h+m+|uh+|ah+|oh+|yeah|yes|yep|ok(ay)?|right|sure|nice|cool|wow|huh|ha+n?( ?ji)?|ji|accha|acha|achha|theek( hai)?|sahi|true|great|हाँ|हां|जी|अच्छा|ठीक( है)?|हम्म)[,.!? ।]*)+$")
# The sentence is probably not finished yet.
OPEN_END = re.compile(r"(?i)(,|\.\.\.|…|\b(and|or|but|so|because|to|the|a|an|my|with|for|of|in|if|that|then|um+|uh+|like|aur|ki|ke|ka|toh?|lekin|matlab|phir|और|कि|के|का|तो|लेकिन|मतलब|फिर))[.\s]*$")
CALLED = re.compile(r"(?i)^\s*(hey|hi|hello|ok(ay)?)?[\s,]*(shadow|shado|शैडो|शेडो|शॅडो)[\s,.!?।]*")
NEARBY = 0.18  # below this, small talk is a video or somebody in the room who set her off by accident; only an order is still asked about
DOUBT = 0.3  # likeness from which it may well be the owner, a little further away or with only a few words. Synthetic voices reached 0.28
OTHER_FOR = 120  # seconds after somebody else spoke in which a sound too short to judge counts as theirs too
MISHEARD = ((re.compile(r"(?i)^\W*(?:open )?(?:chat|cha|chad|chart|t|j|g|c)?[ .-]?gpt ?\.? ?com\W*$"), "Open ChatGPT."), (re.compile(r"(?i)^\W*(?:okay |ok |shadow |now |and )*love the (pc|laptop|computer)\W*$"), r"Lock the \1."), (re.compile(r"(?i)\b(open|close|start|launch|hide|play)(claude|chrome|youtube|whats ?app|telegram|spotify|yourself|notepad|dashboard)\b"), r"\1 \2"), (re.compile(r"(?i)\b(close|hide|minimi[sz]e|open|show|quit|exit|shut) (?:your|you're|you|ur) ?(?:cell|sell|self|selves|sales?|shelf)\b"), r"\1 yourself"), (re.compile(r"(?i)\b(open|close|start|launch|minimi[sz]e) (?:the )?(?:claudet?|clawde?|cloud|clored|clawed|claud|clod|klaude?)(?= *(?:[.,!?]|$|and\b|app\b|tab\b|window\b))"), r"\1 Claude"),
            (re.compile(r"(?i)\b(open|close|start|launch|minimi[sz]e) (?:the )?(?:(?:class|google) )?(?:cr[ou]ma?e?|kr[ou]me?|chr[ou]m|crown|chrome)\b"), r"\1 Chrome"), (re.compile(r"(?i)^\W*(?:clus|clos|cloth|clo[sz]e)(?:c|k|ch)r[ou]me?\W*$"), "Close Chrome."), (re.compile(r"(?i)^\W*(?:code|cod|goot|could) ?mor?ning?\b"), "Good morning"), (re.compile(r"(?i)\bcalender\b"), "calendar"), (re.compile(r"(?i)\bcla(?:wde|udet|wed|wd)\b"), "Claude"), (re.compile(r"(?i)^halo\b"), "Hello"), (re.compile(r"(?i)\b(?:chat|child|chad|chart)[ ,.-]{0,2}g[ .]?[pb][ .]?t+\b"), "ChatGPT"), (re.compile(r"(?i)\bbook ?(?:my ?show|mess your|miss your|my so)\b"), "BookMyShow"), (re.compile(r"(?i)\b(open|close|show|hide) (the )?clock\.com\b"), r"\1 \2clock"))
CODE = re.compile(r"(?<![/.\w@-])(?=[A-Za-z_-]*\d)(?=[\d_-]*[A-Za-z])[\w-]{10,}(?![/.@]\w)")  # inner numbers such as tsk_3f9a...; nobody wants them read aloud
OWN_MIC, WORN = re.compile(r"(?i)array|realtek|internal|built.?in"), re.compile(r"(?i)head|buds|pods|hands.?free|bluetooth|usb")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")


def to_wav(samples: np.ndarray, rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return buffer.getvalue()


def loudness(samples: np.ndarray) -> float:
    return 20 * float(np.log10(max(float(np.sqrt(np.mean(samples ** 2))), 1e-6))) if len(samples) else -120.0


def words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def mend(text: str) -> str:
    """Words that recognition is known to take for others in an order, such as "close your cell"."""
    for pattern, right in MISHEARD:
        text = pattern.sub(right, text)
    return text


def sentences(text: str) -> list[str]:
    """Speakable pieces, without links, code or markup."""
    text = re.sub(r"```.*?```", " (code is on screen) ", text, flags=re.S)
    text = CODE.sub(" ", unmark(text))
    text = re.sub(r"https?://\S+", " (link is on screen) ", text)
    text = EMOJI.sub(" ", re.sub(r"[*_#`|>]+", " ", text))
    pieces = [re.sub(r"\s+", " ", p).strip(" -") for p in re.split(r"(?<=[.!?।])\s+|\n+", text)]
    return [p for p in pieces if re.search(r"\w", p)]


class Clean:
    """Takes out hum and rumble below the human voice, which a webcam's microphone is full of."""

    def __init__(self) -> None:
        n = np.arange(401) - 200
        low = np.sinc(2 * 95 / RATE * n) * np.blackman(401)
        self.taps = -(low / low.sum())
        self.taps[200] += 1
        self.before = np.zeros(400, dtype=np.float32)

    def __call__(self, samples: np.ndarray) -> np.ndarray:
        x = np.concatenate([self.before, samples])
        self.before = x[-400:]
        return np.convolve(x, self.taps, "valid").astype(np.float32)


class Sound:
    """PortAudio is started again now and then to learn about new devices. Doing that while any stream is open anywhere
    crashes the whole program, so everyone who opens one stands in here, and starting again waits until nobody does."""

    def __init__(self) -> None:
        self.free, self.users = threading.Condition(), 0

    @contextlib.contextmanager
    def using(self):
        with self.free:
            self.users += 1
        try:
            yield
        finally:
            with self.free:
                self.users -= 1
                self.free.notify_all()

    def renew(self, sd, wait: float = 3) -> bool:
        """False: somebody was still using it, so nothing was touched."""
        with self.free:  # held all the way: nobody can open a stream meanwhile
            if not self.free.wait_for(lambda: not self.users, wait):
                return False
            sd._terminate()
            sd._initialize()
            return True


SOUND = Sound()


def own_microphone(sd) -> int | None:
    """The laptop's own microphone, always, as the owner wants: never that of a webcam or a headset. None: it has none, so the one Windows has chosen."""
    try:
        host = sd.query_devices(kind="input")["hostapi"]
        return next((i for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] and d["hostapi"] == host and OWN_MIC.search(d["name"]) and not WORN.search(d["name"])), None)
    except Exception as exc:
        log.warning("the laptop's own microphone was not found: %s", exc)
        return None


class Near:
    """Lets only the nearest voice through. How loud the owner is comes from the way they just said her name."""

    def __init__(self) -> None:
        self.loud, self.hang, self.idle, self.before = collections.deque(maxlen=30), 0, 0, None

    def start(self, call: np.ndarray) -> None:
        levels = [loudness(call[i:i + BLOCK]) for i in range(0, len(call) - BLOCK + 1, BLOCK)]
        if levels:
            self.loud.clear()
            self.loud.extend(sorted(levels)[-4:])
        self.hang, self.idle, self.before = 0, 0, None

    def take(self, samples: np.ndarray) -> np.ndarray:
        level, before, self.before = loudness(samples), self.before, samples
        if not self.loud or level >= float(np.percentile(self.loud, 85)) - NEAR:
            opening, self.hang, self.idle = not self.hang and before is not None, 2, 0
            self.loud.append(level)
            return np.concatenate([before, samples]) if opening else samples  # with the soft start of the word
        if self.hang:  # the soft end of a word
            self.hang -= 1
            return samples
        self.idle += 1
        if self.idle > 10:  # they may have turned away: listen a little closer every moment
            self.loud = collections.deque((x - 0.2 for x in self.loud), maxlen=30)
        return np.zeros_like(samples)


def waking(sd, voice: "Voice", rate: int) -> np.ndarray:
    """Wireless earphones doze off between sentences and swallow the first half second, which can be a whole "Love you too".
    A breath of noise far below hearing wakes them first. Empty for wired and built-in speakers, or while they are still awake."""
    try:
        if time.monotonic() - (voice.played[-1][0] if voice.played else 0) < 3 or not re.search(r"(?i)head|buds|pods|ear|bluetooth", sd.query_devices(kind="output")["name"]):
            return np.zeros(0, dtype=np.float32)
    except Exception:
        return np.zeros(0, dtype=np.float32)
    return np.random.default_rng().normal(size=int(rate * 0.6)).astype(np.float32) * 2e-4


class Talk:
    """Speaks text while it is still being written. One thread prepares the next sentence while another one plays."""

    def __init__(self, voice: "Voice") -> None:
        self.voice, self.danger = voice, bool(voice.core.settings.get("voice.danger_mode"))
        self.buffer, self.fed, self.said = "", "", []
        self.now, self.first_at = "", 0.0
        self.stopped, self.paused, self.done = threading.Event(), threading.Event(), threading.Event()
        self._text, self._audio, self._begun = queue.Queue(), queue.Queue(maxsize=2), False

    # -- filling, from the event loop ----------------------------------------
    def feed(self, text: str) -> None:
        self.fed += text
        self.buffer += text
        while self.buffer.count("```") % 2 == 0:
            cut = re.search(r"(?<=[.!?।])[\"')\]]*\s+|\n+", self.buffer)
            if not cut and not self._begun and len(self.buffer) > 32:
                cut = re.search(r"(?<=.{20})[,;:]\s+| [-–—] ", self.buffer)  # begin early with the first half of a long sentence
            if not cut:
                return
            piece, self.buffer = self.buffer[:cut.end()], self.buffer[cut.end():]
            self._put(piece)

    def _put(self, text: str) -> None:
        for piece in sentences(text):
            if not self._begun:
                self._begun = True
                threading.Thread(target=self._prepare, daemon=True).start()
                threading.Thread(target=self._play, daemon=True).start()
            self._text.put(piece)

    def finish(self) -> None:
        self._put(self.buffer)
        self.buffer = ""
        self._text.put(None)
        if not self._begun:
            self.done.set()

    def stop(self) -> None:
        self.stopped.set()
        self.paused.clear()
        self._text.put(None)
        if not self._begun:
            self.done.set()

    @property
    def active(self) -> bool:
        return bool(self.now) and not self.done.is_set()

    @property
    def spoken(self) -> str:
        return " ".join(self.said)

    # -- the two threads -----------------------------------------------------
    def _prepare(self) -> None:
        try:
            while (piece := self._text.get()) is not None and not self.stopped.is_set():
                self._offer((piece, *self.voice.synthesize(piece, self.danger)))
        except Exception:
            log.exception("speech could not be made")
        self._offer(None)

    def _offer(self, item) -> None:
        while not self.stopped.is_set():
            try:
                return self._audio.put(item, timeout=0.2)
            except queue.Full:
                pass

    def _play(self) -> None:
        try:
            with SOUND.using():
                self._sound_out()
        finally:
            self.now = self.voice.speaking = ""
            self.done.set()  # only now: whoever waits for it may start the sound system again

    def _sound_out(self) -> None:
        import sounddevice as sd
        out, rate, loop = None, 0, self.voice.core.loop
        try:
            while not self.stopped.is_set():
                try:
                    item = self._audio.get(timeout=0.2)
                except queue.Empty:
                    continue
                if item is None:
                    break
                piece, samples, needed = item
                if out is None or needed != rate:
                    if out:
                        out.stop()
                        out.close()
                    try:
                        rate, out = needed, sd.OutputStream(samplerate=needed, channels=1, dtype="float32", latency="low")
                        out.start()
                    except sd.PortAudioError:  # the headset was switched off: speak through the laptop, and look for devices again afterwards
                        self.voice.stale = True
                        spare = next((i for i, d in enumerate(sd.query_devices()) if d["max_output_channels"] and re.search(r"(?i)speaker", d["name"]) and i != sd.default.device[1]), None)
                        if spare is None:
                            raise
                        out = sd.OutputStream(samplerate=needed, channels=1, dtype="float32", latency="low", device=spare)
                        out.start()
                    if len(lead := waking(sd, self.voice, rate)):
                        out.write(lead.reshape(-1, 1))
                self.now = self.voice.speaking = piece
                self.first_at = self.first_at or time.monotonic()
                step, start = rate // 20, 0
                while start < len(samples) and not self.stopped.is_set():
                    if self.paused.is_set():
                        time.sleep(0.03)
                        continue
                    block = samples[start:start + step]
                    out.write(block.reshape(-1, 1))
                    start += step
                    self.voice.played.append((time.monotonic(), loudness(block)))
                    loop.call_soon_threadsafe(self.voice.core.emit, "level", float(np.sqrt(np.mean(block ** 2))))
                share = min(1.0, start / max(1, len(samples)))
                self.said.append(piece if share >= 0.95 else " ".join(piece.split()[:int(len(piece.split()) * share)]))
            if out:
                (out.abort if self.stopped.is_set() else out.stop)()
        except Exception as exc:
            log.warning("speech could not be played: %s", exc)
            self.stopped.set()
        finally:
            if out:
                out.close()


class Wake:
    def __init__(self) -> None:
        import sherpa_onnx
        folder = MODELS / "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
        part = lambda name: str(folder / f"{name}-epoch-12-avg-2-chunk-16-left-64.int8.onnx")
        self.words = folder / "shadow-keywords.txt"
        self.words.write_text(f"{WAKE}\n{NOT_WAKE}\n", "utf-8")
        self.spotter = sherpa_onnx.KeywordSpotter(tokens=str(folder / "tokens.txt"), encoder=part("encoder"), decoder=part("decoder"), joiner=part("joiner"),
                                                  keywords_file=str(self.words), max_active_paths=8, num_threads=1, provider="cpu")
        self.stream = self.spotter.create_stream()
        self.usual = 0.02  # how loud it has been lately
        self.silent = 0
        self.floor, self.part, self.quiet = -60.0, [], 0  # a short sound that stands alone

    def alone(self, samples: np.ndarray) -> bool:
        """Her name with silence around it. While it is heard live the volume is still being adjusted, which spoils such a short word,
        so it is listened to once more as a whole. Measured on 81 calls in 3 voices: 44 found live, 75 or more this way."""
        level = loudness(samples)
        self.floor = min(level, self.floor + 0.15) if level > -90 else self.floor
        if level > max(self.floor + 12, -56):
            self.part.append(samples)
            self.quiet = 0
            return False
        if not self.part:
            return False
        self.part.append(samples)
        self.quiet += 1
        if self.quiet < 3:
            return False
        clip, self.part, self.quiet = np.concatenate(self.part), [], 0
        return 5 <= len(clip) // BLOCK <= 16 and self._whole(clip)

    def _whole(self, clip: np.ndarray) -> bool:
        clip = clip / max(1e-4, float(np.abs(clip).max())) * 0.6
        for speed in (1.0, 1.12):
            x = np.interp(np.arange(int(len(clip) / speed)) * speed, np.arange(len(clip)), clip)
            stream = self.spotter.create_stream()
            stream.accept_waveform(RATE, np.concatenate([np.zeros(4800), x, np.zeros(9600)]).astype(np.float32))
            while self.spotter.is_ready(stream):
                self.spotter.decode_stream(stream)
                if word := self.spotter.get_result(stream):
                    if word == "SHADOW":
                        return True
                    self.spotter.reset_stream(stream)
        return False

    def heard(self, samples: np.ndarray) -> bool:
        # The model knows close, loud speech; a laptop microphone hears its owner far more softly.
        self.silent = self.silent + 1 if loudness(samples) < -60 else 0
        if self.silent == 5:  # half a second: whatever comes next is a new sentence, and it is recognised better from a fresh start
            self.stream = self.spotter.create_stream()
        self.usual = max(float(np.sqrt(np.mean(samples * samples))), self.usual * 0.97, 0.0015)
        self.stream.accept_waveform(RATE, np.clip(samples * min(0.12 / self.usual, 40), -1, 1).astype(np.float32))
        found = False
        while self.spotter.is_ready(self.stream):
            self.spotter.decode_stream(self.stream)
            if word := self.spotter.get_result(self.stream):
                found = found or word == "SHADOW"
                self.spotter.reset_stream(self.stream)
        return found


class Voice:
    def __init__(self, core) -> None:
        self.stale = False  # a sound device went away
        self.core = core
        self._tts: dict[str, object] = {}
        self._tts_used = 0.0
        self._tts_lock = threading.Lock()
        self.talk: Talk | None = None
        self.speaking = ""
        self.state = "off"
        self.error = ""
        self.level = -120.0          # of the microphone now, in dB
        self.timing: dict = {}       # how long the last answer took, in seconds
        self.last_owner = None       # was the last voice the owner's?
        self._unsure = -1e9          # when she last asked for a sentence again
        self._cuts = 0               # answers in a row they talked over
        self._thanked = -1e9         # when she last answered a thank-you
        self._sure = -1e9            # when a voice was last surely theirs
        self._other = -1e9           # when it was last somebody else's
        self.played = collections.deque(maxlen=12)     # (when, how loud) for the last 0.6 s of SHADOW's own voice
        self.by_name = True          # did her name interrupt her, or only a sound
        self._echo = collections.deque(maxlen=150)     # how much of it the microphone hears, in dB
        self._hold = threading.Event()                 # the owner is still talking: do not answer yet
        self._committed = False                        # an answer or a tool has started
        self._recording = False
        self._greetings: list[tuple[str, np.ndarray, int]] = []  # what she says when she is called, ready to play
        self._greeted, self._greeting, self._hush = 0.0, threading.Event(), threading.Event()
        self.device = None                             # the microphone in use; None is the one Windows has chosen
        self.likeness = 1.0                            # of the last voice to the owner's
        self.owner = Owner(core.vault, MODELS) if hasattr(core, "vault") else None

    # -- speech output -----------------------------------------------------
    def _engine(self, language: str):
        if language not in self._tts:
            import sherpa_onnx
            name = {"en": "en_GB-jenny_dioco-medium", "video": "en_US-ljspeech-medium", "hi": "hi_IN-priyamvada-medium"}[language]
            folder = MODELS / f"vits-piper-{name}"
            model = sherpa_onnx.OfflineTtsVitsModelConfig(model=str(folder / f"{name}.onnx"), tokens=str(folder / "tokens.txt"), data_dir=str(folder / "espeak-ng-data"))
            self._tts[language] = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(vits=model, num_threads=3)))
        self._tts_used = time.monotonic()
        return self._tts[language]

    def synthesize(self, text: str, danger: bool = False, language: str | None = None) -> tuple[np.ndarray, int]:
        language = language or ("hi" if re.search(r"[\u0900-\u097F]", text) else "en")
        with self._tts_lock:
            audio = self._engine(language).generate(text, sid=0, speed=(1.45 if language == "en" else 1.25) if danger else 1.0)
        samples = np.asarray(audio.samples, dtype=np.float32)
        if danger and samples.size:
            # Same voice, denser and more forceful.
            samples = np.tanh(samples / max(1e-6, float(np.abs(samples).max())) * 2.2) * 0.9
        return samples, audio.sample_rate

    def synthesize_file(self, text: str, path) -> None:
        """Always the public-domain English voice: the Hindi one is non-commercial, and her own asks for attribution."""
        if re.search(r"[\u0900-\u097F]", text):
            raise ValueError("videos can only be narrated in English with the licensed voice")
        samples, rate = self.synthesize(text, language="video")
        path.write_bytes(to_wav(samples, rate))

    def release_idle(self) -> None:
        keep = {"en"} if self.wanted else set()  # loading it takes seconds, so it stays ready while SHADOW listens
        if set(self._tts) - keep and time.monotonic() - self._tts_used > 300 and self._tts_lock.acquire(blocking=False):
            try:
                self._tts = {k: v for k, v in self._tts.items() if k in keep}
            finally:
                self._tts_lock.release()

    def interrupt(self) -> None:
        if self.talk:
            self.talk.stop()

    async def speak(self, text: str) -> None:
        """Say something that is already complete."""
        if self.quiet:
            return
        self.interrupt()
        talk = self.talk = Talk(self)
        self.core.emit("core", "speaking")
        try:
            talk.feed(text)
            talk.finish()
            await self._until(talk)
        finally:
            talk.stop()
            self.core.emit("core", "idle")

    @staticmethod
    async def _until(talk: Talk) -> None:
        while not talk.done.is_set():
            await asyncio.sleep(0.05)

    # -- listening ---------------------------------------------------------
    @property
    def wanted(self) -> bool:
        conf = self.core.settings.get("voice")
        return conf["wake_enabled"] and not conf["muted"] and not self.core.engine.locked and not self.quiet

    @property
    def quiet(self) -> bool:
        return bool(hasattr(self.core, "silent") and self.core.silent())

    async def run(self) -> None:
        """Hold the microphone only while the wake word is switched on."""
        while True:
            self.release_idle()
            if not self.wanted or self._recording:
                self.state, self.level = "off", -120.0
                await asyncio.sleep(0.5)
                continue
            try:
                await asyncio.to_thread(self._engine, "en")
                await asyncio.to_thread(self._make_greetings)
                if self.owner and self.owner.enrolled and self.owner.available:
                    await asyncio.to_thread(self.owner.embed, np.zeros(RATE, dtype=np.float32) + 1e-4)  # loaded now, not during the first question
                await asyncio.to_thread(self._listen, asyncio.get_running_loop())
                self.error = ""
            except Exception as exc:
                self.state, self.error = "off", f"{type(exc).__name__}: {exc}"[:200]
                log.warning("microphone stopped: %s", self.error)
                await asyncio.sleep(5)

    def _detector(self, shortest: float = 0.15):
        import sherpa_onnx
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model, config.sample_rate = str(MODELS / "silero_vad.onnx"), RATE
        config.silero_vad.min_silence_duration, config.silero_vad.max_speech_duration = PAUSE, 25
        config.silero_vad.min_speech_duration = shortest
        return sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)

    def _over_echo(self, level: float) -> bool:
        """Is somebody louder than SHADOW's own voice as the microphone hears it?"""
        now = time.monotonic()
        recent = [db for when, db in list(self.played) if now - when < 0.6]
        if not recent or max(recent) < -45:
            return level > -45
        share = level - max(recent)
        usual = float(np.percentile(self._echo, 95)) if len(self._echo) >= 10 else -8.0
        if share < usual + LOUDER:
            self._echo.append(share)
        return level > -50 and share >= usual + LOUDER

    def _speaks(self, clip: np.ndarray, near: "Near") -> bool:
        """Is this somebody close talking, about as loud as the owner does? A door, keys or a fan must not cut her off."""
        parts = [loudness(clip[i:i + BLOCK]) for i in range(0, len(clip) - BLOCK + 1, BLOCK)]
        if near.loud and sorted(parts)[-min(3, len(parts))] < float(np.percentile(near.loud, 85)) - NEAR:
            return False
        vad = self._detector(0.1)
        vad.accept_waveform(np.concatenate([np.zeros(BLOCK, dtype=np.float32), clip]).astype(np.float32))
        return vad.is_speech_detected() or not vad.empty()

    def _listen(self, loop) -> None:
        import sounddevice as sd
        if hasattr(sd, "_initialize") and not (self.talk and not self.talk.done.is_set()):
            SOUND.renew(sd)  # otherwise a headset connected later stays unknown
        with SOUND.using():
            self._hear(sd, loop)

    def _hear(self, sd, loop) -> None:
        wake, vad, blocks, clean = Wake(), self._detector(), queue.Queue(maxsize=100), Clean()
        self.device = own_microphone(sd) if hasattr(sd, "query_devices") else None
        now_mic = microphone() if hasattr(sd, "_initialize") else None
        ring = collections.deque(maxlen=15)  # the last 1.5 seconds
        call = np.zeros(0, dtype=np.float32)  # the wake word itself, which helps to tell who is talking
        suspect = 0  # blocks left in which a loud sound may turn out to be somebody talking
        mode, until, follow, job, held, talking, loud, checked, ticks = "rest", 0.0, 0, None, None, False, collections.deque(maxlen=4), time.monotonic(), 0
        whole: collections.deque = collections.deque(maxlen=400)  # 40 seconds, more than the detector keeps
        near, called, still, peak, begun, others, was_me, dead = Near(), 0, 0, -120.0, 0, 0, False, 0  # called: the block in which her name was heard, while it is open whether they go on
        post = lambda kind, data: loop.call_soon_threadsafe(self.core.emit, kind, data)

        def incoming(data, frames, when, status):
            try:
                blocks.put_nowait(clean(data[:, 0]))
            except queue.Full:
                pass

        def listen_for(seconds: float) -> None:
            nonlocal mode, until, talking
            mode, until, talking = "open", time.monotonic() + seconds, False
            vad.reset()
            whole.clear()
            self.state = "listening"
            post("core", "listening")

        def take(passed: np.ndarray, recent: np.ndarray) -> None:
            """The detector only gets the nearest voice. Beside it the same stretch is kept with its quiet parts lowered instead of cut out:
            soft word endings in there ("yourself") are needed to understand the sentence."""
            vad.accept_waveform(passed)
            whole.append((passed, recent[-len(passed):] if len(recent) >= len(passed) else passed))

        def full(start: int, said: np.ndarray) -> np.ndarray:
            gated = np.concatenate([p for p, _ in whole]) if whole else said[:0]
            if start < 0 or start + len(said) > len(gated) or not np.allclose(gated[start:start + len(said)], said, atol=1e-4):
                return said  # not the same stretch: better the plain one than a wrong one
            raw = np.concatenate([r for _, r in whole])[start:start + len(said)]
            return np.where(said == 0, raw * 0.35, said).astype(np.float32)

        def rest() -> None:
            nonlocal mode, talking, follow
            mode, talking, follow = "rest", False, 0
            self._hold.clear()
            self.state = "waiting for wake word"
            post("core", "idle")
        with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=incoming, **({} if self.device is None else {"device": self.device})):
            rest()
            while self.wanted and not self._recording:
                try:
                    samples = blocks.get(timeout=1)
                except queue.Empty:
                    continue
                ticks += 1
                if self.stale and mode == "rest" and not (self.talk and not self.talk.done.is_set()):
                    self.stale = False
                    return  # start again with the devices that are really there
                self.level = loudness(samples)
                dead = dead + 1 if self.level < -115 else 0
                if self.device is not None and dead in (0, 50):  # Windows only tells whether the chosen one is muted; exact silence says it for this one
                    self.error = MUTED if dead else "" if self.error == MUTED else self.error
                if ticks % 2 == 0:
                    post("mic", max(0.0, min(1.0, (self.level + 65) / 45)))
                if now_mic and time.monotonic() - checked > 4:
                    checked, mic = time.monotonic(), microphone()
                    self.error = self.error if self.device is not None else MUTED if mic and mic["muted"] else "" if mic else "There is no microphone."
                    if mic and mic["id"] != now_mic["id"]:
                        return  # another microphone was connected: start again with that one
                ring.append(samples)
                talk = self.talk if self.talk and self.talk.active else None
                live, alone = wake.heard(samples), wake.alone(samples) if mode in ("rest", "open") and not talk else False
                heard = live or alone and time.monotonic() - self._greeted > 2
                if heard and not re.search(r"(?i)shadow|शैडो", self.speaking):
                    self.by_name = True
                    if talk:
                        talk.paused.set()
                    call, held, follow = np.concatenate(list(ring)), None, FOLLOW_UPS
                    self._hush.set()
                    near.start(call)
                    called, still, peak = ticks, 0 if live else 3, max(near.loud)
                    listen_for(START_WITHIN)
                    take(near.take(samples), samples)
                    loop.call_soon_threadsafe(self._woken, bool(talk))
                    continue
                if talk and not talk.paused.is_set() and mode != "open":
                    loud.append(self._over_echo(self.level))
                    if sum(loud) >= 3:
                        suspect = 6  # a short "stop" is only recognised as speech a moment later
                    if suspect:  # somebody talks over SHADOW: fall silent at once and hear them out
                        suspect -= 1
                        if not self._speaks(np.concatenate(list(ring)[-9:]), near):
                            continue
                        suspect, self.by_name = 0, False
                        loud.clear()
                        talk.paused.set()
                        held = None
                        listen_for(2.5)
                        lately = np.concatenate(list(ring)[-7:])
                        take(lately, lately)
                    continue
                if job is not None and job.done():
                    result = "" if job.cancelled() or job.exception() else job.result()
                    if not job.cancelled() and job.exception():
                        log.error("voice turn failed", exc_info=job.exception())
                    job, held = None, None
                    if mode != "open":
                        typing = getattr(self.core, "dictation", None) and self.core.dictation.on
                        if result == "answered" and (follow > 0 or typing):
                            follow -= not typing
                            listen_for(60 if typing else 25 if getattr(self.core, "interview", None) and self.core.interview.session("voice") else FOLLOW_WITHIN)
                        else:
                            rest()
                if mode == "rest" or mode == "busy" and (self._committed or held is None):
                    self._hold.clear()
                    continue
                if self._greeting.is_set():  # her own "Yes?" is not the owner; but they may talk over it
                    loud.append(self._over_echo(self.level))
                    if sum(loud) < 2:
                        continue
                    self._hush.set()
                    self._greeting.clear()
                    loud.clear()
                    samples = np.concatenate(list(ring)[-5:])
                elif called:
                    still = still + 1 if self.level < peak - NEAR else 0
                    if mode != "open" or ticks - called > 14:
                        called = 0  # they went straight on
                    elif still >= 4 and self._greetings:  # only her name, then silence: answer like a person
                        called = 0
                        listen_for(START_WITHIN + 1)
                        loud.clear()
                        self._greet(loop)
                        continue
                # Open: waiting for the owner. Busy: an answer is being prepared, but they may still go on talking.
                passed = near.take(samples)
                take(passed, samples if len(passed) <= len(samples) else passed)
                speech = vad.is_speech_detected()
                if speech and not talking:
                    talking, begun, others, was_me = True, ticks, 0, False
                    if mode == "busy":
                        self._hold.set()
                    self.state = "hearing you"
                    post("core", "hearing")
                if talking and speech and mode == "open" and ticks - begun >= 20 and (ticks - begun) % 7 == 0:  # still hearing something: is it still them?
                    if self._stranger(np.concatenate(list(ring))):
                        others += 1
                        if others == 2 and was_me:
                            vad.flush()
                    else:
                        others, was_me = 0, True
                if not vad.empty():
                    said = np.array(vad.front.samples, dtype=np.float32)
                    said = full(getattr(vad.front, "start", -1), said)
                    vad.pop()
                    talking = False
                    if others >= 2 and was_me:
                        said = said[:-int(RATE * 1.4)]  # what the others said meanwhile
                    if len(said) <= RATE * 0.3:
                        self._hold.clear()
                        continue
                    if mode == "busy" and self._committed:
                        self._hold.clear()
                        continue
                    if mode == "busy" and self._stranger(said):  # somebody else, or a television
                        self._hold.clear()
                        continue
                    if mode == "busy" and job is not None:  # they went on: put both parts together and start over
                        job.cancel()
                        said = np.concatenate([held, np.zeros(RATE // 4, dtype=np.float32), said])
                    held, mode, self._committed = said, "busy", False
                    self.state = "understanding"
                    post("core", "transcribing")
                    paused = self.talk if self.talk and self.talk.paused.is_set() else None
                    job = asyncio.run_coroutine_threadsafe(self.turn(said, call, paused, job, follow < FOLLOW_UPS), loop)
                    self._hold.clear()
                elif mode == "open" and time.monotonic() > until and not speech:
                    if self.talk and self.talk.paused.is_set():  # it was only a noise: go on where it stopped
                        self.talk.paused.clear()
                        mode, self.state = "busy", "answering"
                        post("core", "speaking")
                    else:
                        rest()

    def _woken(self, interrupted: bool) -> None:
        self.core.spawn(self.core.gateway.warm()) if hasattr(self.core.gateway, "warm") else None
        if not interrupted and not self._greetings and self.core.settings.get("voice.chime", True):
            threading.Thread(target=self._chime, daemon=True).start()

    def _make_greetings(self) -> None:
        name = re.sub(r"[^\w ]", "", str(self.core.settings.get("owner_name", "") or ""))[:30].strip()
        lines = ["Yes?", "Haan?", "Hmm?", "What's up?", "I'm here.", *([f"Yes, {name}?", f"Haan, {name}?", f"Hey {name}."] if name else [])]
        if [line for line, _, _ in self._greetings] != lines:
            self._greetings = [(line, *self.synthesize(line, language="en")) for line in lines]

    def _greet(self, loop) -> None:
        """Called by her name and nothing after it: "Yes?", never the same twice in a row."""
        line, samples, rate = random.choice([g for g in self._greetings if g[0] != getattr(self, "_last_greeting", "")])
        self._last_greeting, self._greeted = line, time.monotonic()
        self._hush.clear()
        self._greeting.set()

        def play() -> None:
            post = lambda kind, data: loop.call_soon_threadsafe(self.core.emit, kind, data)
            try:
                import sounddevice as sd
                post("core", "speaking")
                with SOUND.using(), sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency="low") as out:
                    if len(lead := waking(sd, self, rate)):
                        out.write(lead.reshape(-1, 1))
                    for start in range(0, len(samples), rate // 20):
                        if self._hush.is_set():
                            break
                        block = samples[start:start + rate // 20]
                        out.write(block.reshape(-1, 1))
                        self.played.append((time.monotonic(), loudness(block)))
                        post("level", float(np.sqrt(np.mean(block ** 2))))
                if not self._hush.is_set():
                    time.sleep(0.15)  # the last of it in the room
            except Exception as exc:
                log.debug("no greeting: %s", exc)
            finally:
                if not self._hush.is_set():
                    self._greeting.clear()
                post("core", "listening")
        threading.Thread(target=play, daemon=True).start()

    def _chime(self) -> None:
        """Two soft notes: SHADOW heard its name."""
        try:
            import sounddevice as sd
            t = np.arange(int(22050 * 0.07)) / 22050
            tone = np.concatenate([np.sin(2 * np.pi * f * t) * np.hanning(len(t)) for f in (660, 990)]) * 0.07
            with SOUND.using(), sd.OutputStream(samplerate=22050, channels=1, dtype="float32") as out:
                out.write(tone.astype(np.float32).reshape(-1, 1))
        except Exception as exc:
            log.debug("no chime: %s", exc)

    def _hint(self) -> str:
        """The names recognition should expect, the owner's own among them: "Kabir" was written as Kabeer."""
        try:
            row = self.core.db.one("SELECT content FROM memories WHERE superseded_by IS NULL AND lower(title) IN ('owner name','name') ORDER BY updated DESC LIMIT 1")
            name = re.search(r"(?:is|called) ([A-Z][\w'-]{1,20})\b", row["content"]) if row else None
        except Exception:  # no database in some tests; the plain hint is fine
            name = None
        return HINT.replace("yourself.", f"yourself, ChatGPT{', ' + name[1] if name else ''}.")

    async def _gate(self, tool: str = "") -> None:
        """Passed once the owner has really finished. From here on a new sentence is an interruption."""
        end = time.monotonic() + WAIT
        while self._hold.is_set() and time.monotonic() < end:
            await asyncio.sleep(0.03)
        self._committed = True

    async def turn(self, samples: np.ndarray, call: np.ndarray | None = None, paused: Talk | None = None, before=None, later: bool = False) -> str:
        """One thing said: understand it, answer it aloud. paused is speech that was interrupted by it."""
        if not self.wanted:
            return "ok"  # switched off in the meantime
        ended = time.monotonic() - PAUSE
        try:
            who = asyncio.create_task(asyncio.to_thread(self._who, samples, call if not later else None))
            hint = self._hint()
            heard = await self.core.gateway.transcribe(to_wav(samples, RATE), len(samples) / RATE, hint=hint)
            if heard.get("language", "").lower() in ("urdu", "ur"):  # spoken Hindi is often taken for Urdu
                heard = await self.core.gateway.transcribe(to_wav(samples, RATE), len(samples) / RATE, hint=hint, language="hi")
            mine = await who
        except NoProvider as exc:
            if paused:
                paused.stop()
            await self.speak(f"I heard you, but I can't understand speech right now: {exc.reason}.")
            return "ok"
        showing = bool(getattr(getattr(self.core, "stage", None), "show", None))  # visitors may talk to her in the showcase
        if mine:
            self._sure, self._other = time.monotonic(), -1e9
        elif mine is False:
            self._other = time.monotonic()  # a friend at the laptop reached 0.36: "a little unlike" is not the owner, whoever spoke before
        elif self.owner and self.owner.enrolled and time.monotonic() - self._other < OTHER_FOR:
            mine, self.likeness = False, DOUBT  # too short to tell, and the last voice was somebody else's
        self.last_owner = mine
        understood = time.monotonic()
        text = heard["text"].strip()
        if heard.get("noise") or len(FOREIGN.findall(text)) > len(text) / 4 or NOISE.match(text) or HUM.match(text) and not (self.talk and self.talk.fed.rstrip().endswith("?")) or INVENTED.match(text) and loudness(samples) < -48:
            text = ""  # speech recognition makes things up when it gets near-silence
        if mine is not True and (words(text) and words(text) in (words(HINT) - {"shadow"}, words(hint) - {"shadow"}) or paused and not self.by_name and INVENTED.match(text)):
            text = ""  # what recognition writes for a noise; the first is its own hint coming back
        murmur = paused and not self.by_name and mine is not True and len(text.split()) <= 4 and not QUIET.match(text) and not CALLED.match(text)
        echo = paused and (w := words(text)) and len(w & words(f"{paused.spoken} {paused.now}")) >= 0.75 * len(w)
        if paused and (not re.search(r"\w", text) or NODDING.match(text) and not paused.now.endswith("?") or echo or murmur or later and mine is False):
            paused.paused.clear()  # not meant as an interruption
            self.core.emit("core", "speaking")
            await self._until(paused)
            return "answered"
        if mine is False and not showing and not later and not paused and self.core.settings.get("voice.owner_only", True) and getattr(self.core, "principal", "owner") == "owner" and (self.likeness < STRANGER or self.likeness < NEARBY and hasattr(self.core, "is_order") and not self.core.is_order(mend(CALLED.sub("", text)))):
            log.warning("ignored a voice that is clearly not the owner's (%.2f)", self.likeness)
            return "ok"
        if later and mine is False and not showing and self.core.settings.get("voice.owner_only", True):
            log.warning("not taken as the owner (%.2f)", self.likeness)
            if text and not paused:
                await self._closer()
            return "answered"  # somebody else is talking nearby; keep waiting for the owner
        principal = "guest" if mine is False and self.core.settings.get("voice.owner_only", True) else getattr(self.core, "principal", "owner")
        if principal == "guest" and not showing and getattr(self.core, "principal", "owner") == "owner" and hasattr(self.core, "ask_phone") and self.core.is_order(mend(CALLED.sub("", text))):
            if self.core.can_ask_phone():
                await self.speak("I'm not sure that's your voice, so I sent a quick yes or no to your phone.")
                if await self.core.ask_phone(mend(CALLED.sub("", text))):
                    principal = "owner"
                else:
                    await self.speak("Okay, I'm leaving that one.")
                    return "answered"
        if principal == "guest" and not showing and getattr(self.core, "principal", "owner") == "owner" and text and not paused and await self._closer():
            return "answered"
        if paused:
            paused.stop()
            await self._until(paused)
        if before is not None and not before.done():  # a new request replaces the one still in progress
            before.cancel()
            await asyncio.sleep(0.05)
        if paused:
            self.core.cut(principal, paused.spoken)
        self._committed = False
        text = mend(CALLED.sub("", text) or text)
        if not re.search(r"\w", text):
            return "ok"
        self.core.emit("transcript", text)
        if SHUSH.match(text):
            if getattr(self.core, "clock", None):
                self.core.clock.hush()
            if hasattr(self.core, "db"):
                self.core.db.kv_set("hush_until", time.time() + 3600)
            return "ok"  # and no listening for more: only her name brings her back
        if NOT_YOU.match(text) and not showing:
            return "ok"
        if LET_ME.match(text):
            return "answered"  # she only listens
        if later and not showing and not self.by_name and self._elsewhere(text, heard.get("language", "")):
            return "ok"  # she was not called, and this is a talk in another language with somebody else
        self._cuts = self._cuts + 1 if paused and not self.by_name else 0
        if later and self._cuts > 2 and not showing and not re.search(r"(?i)\?|\b(?:you|your|shadow|tell me)\b", text) and not self.core.is_order(text):
            self._cuts = 0
            return "ok"  # three answers in a row talked over: they are talking to somebody else
        if THANKS.match(text) and mine is not True:  # too short to know whose it was; "shut up" has come out like this too
            again, self._thanked = time.monotonic() - self._thanked < 120, time.monotonic()
            if not again:
                await self.speak("Anytime.")
            return "answered"
        if QUIET.match(text) and getattr(self.core, "clock", None) and self.core.clock.hush() or QUIET.match(text) and (paused or not re.fullmatch(r"(?i)\W*(?:stop|cancel|wait)\W*", text)):
            if (job := getattr(self.core, "hands_job", None)) and not job.done():
                job.cancel()
            return "answered"  # "stop stop stop" when nothing is being said wants silence, not an answer
        if GOODBYE.match(text):
            await self.speak("Bye for now.")
            return "goodbye"
        if MIC_OFF.match(text):
            await self.speak("Microphone off. Use the button to bring me back.")
            self.core.settings.set("voice.muted", True)
            return "goodbye"
        if CALLED.fullmatch(text):
            if time.monotonic() - self._greeted > 6:  # otherwise she has just answered
                await self.speak("Yes?")
            return "answered"
        if getattr(self.core, "interview", None) and self.core.interview.session("voice"):
            await asyncio.sleep(2)  # a real answer has pauses for thinking
        elif OPEN_END.search(text):
            await asyncio.sleep(1.4 if re.search(r"(?:\.\.\.|…)\s*$", text) else 0.6)  # they probably go on
        return await self._answer(text, principal, ended, understood)

    async def _answer(self, text: str, principal: str, ended: float, understood: float) -> str:
        if self.quiet:  # muted from the phone while this was being understood
            return "ok"
        self.state, first = "answering", 0.0
        self.interrupt()
        talk, waiting = Talk(self), []
        self.talk = talk

        def words_in(piece: str) -> None:
            nonlocal first
            first = first or time.monotonic()
            if self._committed:
                talk.feed("".join(waiting) + piece)
                waiting.clear()
            else:
                waiting.append(piece)
                if len(waiting) == 1:
                    self.core.spawn(release())

        async def release() -> None:
            await self._gate()
            if waiting and not talk.stopped.is_set():
                talk.feed("".join(waiting))
                waiting.clear()

        async def bridge() -> None:
            """Silence feels long. If the answer takes a while, say so like a person would."""
            await asyncio.sleep(1.6)
            await self._gate()
            if not talk.fed.strip() and not talk.stopped.is_set():
                talk.feed(random.choice(("Hmm, let me see. ", "One second. ", "Let me check. ")))

        filler, reply = asyncio.create_task(bridge()), None

        async def gate(tool: str) -> None:
            await self._gate()
            if tool in SLOW and not talk.fed.strip():
                talk.feed("One second. ")
        try:
            reply = await self.core.handle(text, "voice", "voice", on_text=words_in, gate=gate, principal=principal)
            filler.cancel()
            await self._gate()
            if waiting:
                talk.feed("".join(waiting))
                waiting.clear()
            if reply.strip() not in talk.fed:
                talk.feed("\n" + reply)
            self.core.emit("reply", reply)
            talk.finish()
            self.core.emit("core", "speaking")
            await self._until(talk)
        except asyncio.CancelledError:
            talk.stop()
            if reply is not None and not talk.first_at and principal == "owner":
                self.core.cut(principal, "")  # written down, but they never heard a word of it
            raise
        finally:
            filler.cancel()
            if talk.first_at:
                self.timing = {"understanding": round(understood - ended, 2), "first_words": round((first or talk.first_at) - understood, 2),
                               "first_sound": round(talk.first_at - ended, 2)}
                log.warning("voice answer took %s, likeness %.2f", self.timing, self.likeness)
            if not self.talk or self.talk is talk:
                self.core.emit("core", "idle")
        return "answered"

    # -- whose voice ---------------------------------------------------------
    def _who(self, samples: np.ndarray, call: np.ndarray | None) -> bool | None:
        if not self.owner or not self.owner.enrolled:
            return None
        same, self.likeness = self.owner.score(np.concatenate([call, samples]) if call is not None and len(call) else samples)
        return same

    async def _closer(self) -> bool:
        """Perhaps the owner, but not surely: ask for the sentence again instead of a guest's answer or silence. Not again and again."""
        if self.likeness < DOUBT or time.monotonic() - self._unsure < 25:
            return False
        self._unsure = time.monotonic()
        await self.speak("I'm not sure that was you. Say it once more, a little closer?")
        return True

    def _elsewhere(self, text: str, language: str) -> bool:
        """Said without her name while she still listened, in a language that is only spoken with other people here. An order counts in any language."""
        if re.search(r"(?i)shadow|\u0c37\u0c3e\u0c21\u0c4b|\u0936\u0948\u0921\u094b", text) or self.core.is_order(text):
            return False
        letters = re.findall(r"[^\W\d_]", text)
        return bool(letters) and (len(re.findall(r"[\u0980-\u0DFF]", text)) > len(letters) / 3 or language.lower() in ("telugu", "te", "kannada", "kn", "tamil", "ta", "malayalam", "ml", "gujarati", "gu", "punjabi", "pa", "bengali", "bn"))

    def _stranger(self, samples: np.ndarray) -> bool:
        """Clearly somebody else. False when in doubt, when no voice is enrolled, or while she shows herself to visitors."""
        if getattr(getattr(self.core, "stage", None), "show", None):
            return False
        if not self.owner or not self.owner.enrolled or not self.core.settings.get("voice.owner_only", True):
            return False
        same, value = self.owner.score(samples)
        return same is False and value < STRANGER

    def record(self, seconds: float = 9) -> np.ndarray:
        """One phrase for enrolment, from the first sound to the pause after it. Raises if it is not usable."""
        import sounddevice as sd
        self._recording = True
        try:
            time.sleep(0.3)  # the listening loop lets go of the microphone
            vad, blocks, stop, clean = self._detector(), queue.Queue(), time.monotonic() + seconds, Clean()
            with SOUND.using(), sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=lambda d, *_: blocks.put(clean(d[:, 0])), **({} if self.device is None else {"device": self.device})):
                while time.monotonic() < stop and vad.empty():
                    samples = blocks.get(timeout=2)
                    self.core.loop.call_soon_threadsafe(self.core.emit, "mic", max(0.0, min(1.0, (loudness(samples) + 65) / 45)))
                    vad.accept_waveform(samples)
            vad.flush()
            if vad.empty():
                raise ValueError(MUTED if (microphone() or {}).get("muted") else "I heard nothing. Try again, a little louder.")
            said = np.array(vad.front.samples, dtype=np.float32)
            if len(said) < RATE * 1.2:
                raise ValueError("That was too short. Please read the whole sentence.")
            return said
        finally:
            self._recording = False


SLOW = {"use_laptop", "watch_time", "study_answer", "web_search", "weather", "read_page", "browser_open", "look_at_screen", "look_through_camera", "search_files", "search_inside_files", "calendar_events", "discover_projects"}
