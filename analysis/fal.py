"""Minimal fal.ai client over plain HTTP (same shape as justdance/character/fal.py).

Only Extra 5 (stems) uses it, and only when asked to (`analyze --stems`).
Tests replace FalHttpClient with a fake that has the same two methods; they
never reach fal.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import urllib.request
from pathlib import Path
from typing import Any, Protocol

FAL_RUN_URL = "https://fal.run/{endpoint}"


class FalError(RuntimeError):
    pass


class FalClient(Protocol):
    def run(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]: ...

    def download(self, url: str, dest: Path) -> None: ...


class FalHttpClient:
    def __init__(self, key: str | None = None, timeout_s: float = 600):
        if key is None:
            try:
                from dotenv import load_dotenv

                load_dotenv()
            except ImportError:
                pass
            key = os.environ.get("FAL_KEY")
        if not key:
            raise FalError("FAL_KEY is not set. Put it in .env (see .env.example).")
        self._key = key
        self._timeout = timeout_s

    def run(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            FAL_RUN_URL.format(endpoint=endpoint),
            data=json.dumps(arguments).encode("utf-8"),
            headers={"Authorization": f"Key {self._key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise FalError(f"{endpoint} returned HTTP {e.code}: {e.read()[:500]!r}") from e

    def download(self, url: str, dest: Path) -> None:
        if url.startswith("data:"):
            dest.write_bytes(base64.b64decode(url.split(",", 1)[1]))
            return
        with urllib.request.urlopen(url, timeout=self._timeout) as resp:
            dest.write_bytes(resp.read())


def audio_data_uri(wav_path: Path, bitrate: str = "320k") -> str:
    """The song as a stereo MP3 data URI (a 4-minute song is about 12 MB of base64).

    A WAV would be ~4x larger. MP3 decoders can shift the audio by a few ms, so
    whatever comes back is re-aligned to input.wav (see stems.align_to_input).
    """
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(wav_path), "-ac", "2", "-b:a", bitrate, "-f", "mp3", "pipe:1"],
        capture_output=True,
        check=True,
    )
    return "data:audio/mpeg;base64," + base64.b64encode(result.stdout).decode("ascii")
