"""Optional: tell the owner's voice from others. Off until the owner enrols, and never a replacement for the PIN.

Only a voiceprint (a list of numbers) is kept, encrypted in the vault. Recordings are discarded at once.
A good recording or imitation can fool this, so it only ever lowers rights: an unknown voice is treated as a guest.
"""
from __future__ import annotations

import json
import threading

import numpy as np

NAME = "voice.owner"
MODEL = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
THRESHOLD = 0.45
SHORTEST = 1.0  # seconds; less says too little about who is talking
PHRASES = ["Hey Shadow, good morning. What does my day look like?", "Shadow, remind me to call my brother after lunch.",
           "Yaar, aaj bahut kaam hai, thoda help kar do.", "I think we should finish the project before Friday evening.",
           "Shadow, open my notes and turn the volume down a little.", "Kal subah gym jaana hai, mujhe jaldi utha dena.",
           "Open Claude and play the Hangover song.", "Set a timer for ten minutes, please.", "Close Chrome and open the event calendar.", "What is waiting for me today?"]  # short orders too: those are where a voice is hardest to tell


class Owner:
    def __init__(self, vault, models) -> None:
        self.vault, self.path = vault, models / MODEL
        self._lock, self._model, self._print = threading.Lock(), None, None

    @property
    def available(self) -> bool:
        return self.path.exists()

    @property
    def enrolled(self) -> bool:
        return self._load() is not None

    @property
    def limit(self) -> float:
        return (self._load() or {}).get("threshold", THRESHOLD)

    def _load(self) -> dict | None:
        if self._print is None:
            try:
                raw = self.vault.get(NAME)
                self._print = json.loads(raw) if raw else {}
            except (RuntimeError, ValueError):
                self._print = {}
        return self._print or None

    def embed(self, samples: np.ndarray, rate: int = 16000) -> np.ndarray:
        import sherpa_onnx
        with self._lock:
            if self._model is None:
                self._model = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(self.path), num_threads=2))
            stream = self._model.create_stream()
            stream.accept_waveform(rate, samples)
            stream.input_finished()
            vector = np.asarray(self._model.compute(stream), dtype=np.float32)
        return vector / max(1e-9, float(np.linalg.norm(vector)))

    def enrol(self, recordings: list[np.ndarray]) -> dict:
        """Refuses recordings that do not sound like one and the same person."""
        if len(recordings) < 4:
            raise ValueError("at least four phrases are needed")
        vectors = np.stack([self.embed(r) for r in recordings])
        rate = lambda vs: [float(v @ (m := (vs.sum(0) - v)) / np.linalg.norm(m)) for v in vs]  # each phrase against the average of the others
        scores = rate(vectors)
        for _ in range(2):  # one or two phrases spoiled by a cough or a door do not cost all the others
            if len(vectors) > 8 and min(scores) < 0.45:
                vectors = np.delete(vectors, int(np.argmin(scores)), 0)
                scores = rate(vectors)
        pairs = (vectors @ vectors.T)[np.triu_indices(len(vectors), 1)]  # two people taking turns can still look fine on average
        if min(scores) < 0.4 or min(pairs) < 0.25:
            raise ValueError("the phrases did not sound alike enough; try again in a quieter place")
        mean = vectors.mean(0)
        # Halfway to what strangers score, but never so strict that the owner is often refused.
        threshold = round(float(np.clip(min(scores) - 0.15, 0.35, 0.55)), 3)
        self.vault.set(NAME, json.dumps({"print": [round(float(x), 5) for x in mean / np.linalg.norm(mean)], "threshold": threshold}))
        self._print = None
        return {"agreement": round(float(np.mean(scores)), 2), "threshold": threshold}

    def forget(self) -> None:
        self.vault.delete(NAME)
        self._print = None

    def score(self, samples: np.ndarray, rate: int = 16000) -> tuple[bool | None, float]:
        """(is it the owner, similarity). None: not enrolled, or too short to tell."""
        known = self._load()
        if not known or not self.available or len(samples) < SHORTEST * rate:
            return None, 0.0
        value = float(self.embed(samples, rate) @ np.asarray(known["print"], dtype=np.float32))
        return value >= known["threshold"], value
