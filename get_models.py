"""Download the speech models into runtime/models. Each file must have exactly the recorded hash."""
import hashlib
import pathlib
import shutil
import sys
import tarfile
import urllib.request

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
OPENCV = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
FILES = {
    "speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx": "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b",
    "kws-models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01.tar.bz2": "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a",
    "asr-models/silero_vad.onnx": "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6",
    "tts-models/vits-piper-en_US-ljspeech-medium.tar.bz2": "3dfb4b759d8be032a4903a9538d128b0fda2a06ab1de6cbc2d93a97e2dd83dba",
    "tts-models/vits-piper-en_GB-jenny_dioco-medium.tar.bz2": "a0888024569bafbefc05a4b48ddf8419d8dbbf3205f4af37cf7c6f1a87cc20c5",
    "tts-models/vits-piper-hi_IN-priyamvada-medium.tar.bz2": "399d91cc97eb288725633261f26b715f9a971e3bf7ec4fa1d7910cd0080d37eb",
    OPENCV + "face_detection_yunet/face_detection_yunet_2023mar.onnx": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    OPENCV + "face_recognition_sface/face_recognition_sface_2021dec.onnx": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
}


def main(root: pathlib.Path) -> None:
    downloads, models = root / "runtime/downloads", root / "runtime/models"
    downloads.mkdir(parents=True, exist_ok=True)
    models.mkdir(exist_ok=True)
    for name, digest in FILES.items():
        path = downloads / name.split("/")[-1]
        if not path.exists():
            partial = path.with_name(path.name + ".partial")
            with urllib.request.urlopen(name if name.startswith("https:") else BASE + name, timeout=60) as source, partial.open("wb") as target:
                shutil.copyfileobj(source, target)
            partial.replace(path)
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                sys.exit(f"{path} is not the expected file. Delete it and try again; if it happens twice, do not use it.")
        if path.suffix == ".bz2":
            with tarfile.open(path) as archive:
                archive.extractall(models, filter="data")
        else:
            shutil.copyfile(path, models / path.name)
        print("ready:", path.name)


main(pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).parent)
