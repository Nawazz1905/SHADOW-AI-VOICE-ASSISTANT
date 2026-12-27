"""Remembers faces of people who agreed to it. Works on the laptop alone; no picture is sent anywhere for this.

Only faceprints (lists of numbers) are kept, encrypted in the vault; the pictures are dropped at once.
A good photo of somebody fools it, so knowing a face never opens anything: that is what the PIN is for.
"""
from __future__ import annotations

import json
import threading
import time

import numpy as np

from .voice import MODELS

NAME = "faces.known"
FIND, KNOW = MODELS / "face_detection_yunet_2023mar.onnx", MODELS / "face_recognition_sface_2021dec.onnx"
SAME = 0.40      # the model's authors give 0.363; a little stricter, because a wrong name is worse than none
CLEAR = 0.06     # how much better the best person must fit than the second best
SMALLEST = 60    # pixels


class Faces:
    def __init__(self, vault) -> None:
        self.vault, self._lock, self._models, self._known = vault, threading.Lock(), None, None

    @property
    def available(self) -> bool:
        return FIND.exists() and KNOW.exists()

    def _load(self) -> dict:
        if self._known is None:
            try:
                self._known = json.loads(self.vault.get(NAME) or "{}")
            except (RuntimeError, ValueError):
                return {}
        return self._known

    def names(self) -> list[dict]:
        return [{"name": n, "added": p["added"]} for n, p in self._load().items()]

    def prints(self, image) -> list[tuple[np.ndarray, tuple[int, int, int, int]]]:
        """(faceprint, box) of every face that is large enough, from left to right."""
        import cv2
        if not self.available:
            raise RuntimeError("the face models are missing; run get_models.py")
        picture = image.convert("RGB")
        picture.thumbnail((1280, 1280))
        frame = np.asarray(picture)[:, :, ::-1].copy()
        with self._lock:
            if not self._models:
                self._models = cv2.FaceDetectorYN.create(str(FIND), "", (320, 320), 0.8), cv2.FaceRecognizerSF.create(str(KNOW), "")
            find, know = self._models
            find.setInputSize((frame.shape[1], frame.shape[0]))
            found, out = find.detect(frame)[1], []
            for face in [] if found is None else found:
                if min(face[2:4]) >= SMALLEST:
                    vector = know.feature(know.alignCrop(frame, face)).flatten().astype(np.float32)
                    out.append((vector / max(1e-9, float(np.linalg.norm(vector))), tuple(int(v) for v in face[:4])))
        return sorted(out, key=lambda f: f[1][0])

    def who(self, vector: np.ndarray) -> str:
        scores = sorted(((max(float(vector @ np.asarray(p, np.float32)) for p in person["prints"]), name) for name, person in self._load().items()), reverse=True)
        if not scores or scores[0][0] < SAME or len(scores) > 1 and scores[0][0] - scores[1][0] < CLEAR:
            return ""
        return scores[0][1]

    def look(self, image) -> list[str]:
        """The names from left to right; "" for somebody unknown."""
        return [self.who(vector) for vector, _ in self.prints(image)] if self._load() else []

    def remember(self, name: str, images: list) -> int:
        name = " ".join(name.split())[:40]
        if not name:
            raise ValueError("whose face is it?")
        found = [self.prints(image) for image in images]
        if any(len(f) > 1 for f in found):
            raise ValueError("there is more than one person in the picture; only the one to remember may be in it")
        vectors = [f[0][0] for f in found if f]
        if len(vectors) < max(1, len(images) // 2):
            raise ValueError("I could not see a face clearly; more light, and look at the camera")
        if any(float(a @ vectors[0]) < SAME for a in vectors[1:]):
            raise ValueError("the pictures do not show the same person")
        if (known := self.who(vectors[0])) and known.lower() != name.lower():
            raise ValueError(f"I know this face as {known} already; forget that one first")
        people = {n: p for n, p in self._load().items() if n.lower() != name.lower()}
        people[name] = {"prints": [[round(float(x), 5) for x in v] for v in vectors[:5]], "added": time.time()}
        self.vault.set(NAME, json.dumps(people))
        self._known = people
        return len(vectors)

    def forget(self, name: str = "") -> bool:
        """One person, or everybody when no name is given."""
        people = self._load()
        left = {n: p for n, p in people.items() if name and n.lower() != name.strip().lower()}
        if len(left) == len(people):
            return False
        self.vault.set(NAME, json.dumps(left)) if left else self.vault.delete(NAME)
        self._known = left
        return True
