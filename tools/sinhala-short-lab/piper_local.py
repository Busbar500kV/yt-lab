"""Pinned offline Sinhala voices for the private busbar trial."""

import fcntl
import io
import shutil
import tempfile
import urllib.request
import wave
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import monotonic

from providers import cached_call
from source import canonical_digest, digest


PIPER_VERSION = "1.9.2"
VOICES = {
    "maya": (
        "chaturadilan/dilu-tts", "437ddc177e948a1626a8a59fd48a4b6650a5cce3",
        "onnx/si_LK-dilu-medium.onnx",
        "04f56c9ed332e976ff8549b6420387d1b39f59b502a897ebc6b2ea6745502b9d",
    ),
    "alex": (
        "unicef/piper-si_LK-ashoka-medium", "53a757787e4b1f01d19119061a244bf576a3b557",
        "si_LK-ashoka-medium.onnx",
        "7ad3e2fae1c8abbb389abb2cc7b17624b620082193e88407791ae68b9011a166",
    ),
}


def download(root, repo, revision, relative, expected=None):
    path = root / relative.rsplit("/", 1)[-1]
    if not path.exists():
        url = f"https://huggingface.co/{repo}/resolve/{revision}/{relative}"
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as temp:
            temporary = Path(temp.name)
        try:
            with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as output:
                shutil.copyfileobj(response, output)
            if expected and digest(temporary) != expected:
                raise RuntimeError(f"Publisher SHA-256 mismatch for {path.name}")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    if expected and digest(path) != expected:
        raise RuntimeError(f"Cached Piper model has changed: {path.name}")
    return path


class LocalSpeech:
    def __init__(self, root):
        try:
            installed = version("piper-tts")
        except PackageNotFoundError:
            installed = None
        if installed != PIPER_VERSION:
            raise RuntimeError(f"The local Sinhala backend needs piper-tts=={PIPER_VERSION}")
        from piper_tts import PiperVoice
        self.models = {}
        self.bindings = {}
        root.mkdir(parents=True, exist_ok=True)
        with (root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for role, (repo, revision, relative, expected) in VOICES.items():
                model = download(root, repo, revision, relative, expected)
                config = download(root, repo, revision, relative + ".json")
                self.models[role] = PiperVoice.load(str(model), config_path=str(config), use_cuda=False)
                self.bindings[role] = {
                    "voice": model.stem, "repo": repo, "revision": revision,
                    "engine": f"piper-tts=={installed}", "model_sha256": expected,
                    "config_sha256": digest(config),
                }

    def __call__(self, cache, index, role, text):
        binding = self.bindings[role]
        identity = canonical_digest([binding, text])
        name = f"piper-{index:03}-{identity[:16]}"

        def make():
            started = monotonic()
            raw = io.BytesIO()
            with wave.open(raw, "wb") as output:
                self.models[role].synthesize_wav(text, output)
            data = raw.getvalue()
            with wave.open(io.BytesIO(data), "rb") as sample:
                if sample.getnframes() / sample.getframerate() < 0.1:
                    raise RuntimeError(f"Piper generated no usable audio for turn {index}")
            return data, {**binding, "provider": "piper", "characters": len(text),
                          "synthesis_seconds": round(monotonic() - started, 3)}

        return cached_call(cache, name, identity, ".wav", make, local=True)[0]
