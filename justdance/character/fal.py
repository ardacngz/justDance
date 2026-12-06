"""Thin fal.ai client over plain HTTP, so the stage needs no extra SDK.

Tests replace FalHttpClient with a fake that has the same two methods.
"""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path
from typing import Any, Protocol

import requests

FAL_RUN_URL = "https://fal.run/{endpoint}"


class FalError(RuntimeError):
    pass


class FalClient(Protocol):
    def run(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]: ...

    def download(self, url: str, dest: Path) -> None: ...


class FalHttpClient:
    def __init__(self, key: str | None = None, timeout_s: float = 300):
        if key is None:
            try:
                from dotenv import load_dotenv

                load_dotenv()
            except ImportError:
                pass
            key = os.environ.get("FAL_KEY")
        if not key:
            raise FalError("FAL_KEY is not set. Put it in .env (see .env.example).")
        self._session = requests.Session()
        self._session.headers.update({"Authorization": f"Key {key}"})
        self._timeout = timeout_s

    def run(self, endpoint: str, arguments: dict[str, Any]) -> dict[str, Any]:
        resp = self._session.post(FAL_RUN_URL.format(endpoint=endpoint), json=arguments, timeout=self._timeout)
        if resp.status_code >= 400:
            raise FalError(f"{endpoint} returned HTTP {resp.status_code}: {resp.text[:500]}")
        return resp.json()

    def download(self, url: str, dest: Path) -> None:
        if url.startswith("data:"):
            dest.write_bytes(base64.b64decode(url.split(",", 1)[1]))
            return
        resp = requests.get(url, timeout=self._timeout)
        resp.raise_for_status()
        dest.write_bytes(resp.content)


def audio_data_uri(wav_path: Path, bitrate: str = "64k", start_s: float | None = None,
                   duration_s: float | None = None) -> str:
    """The song, or the part from `start_s` lasting `duration_s`, as a small mono MP3 data URI.

    A 4-minute song is about 2.5 MB of base64; a 30 s excerpt about 0.3 MB. fal's
    audio endpoint accepts data URIs, so nothing has to be uploaded first.
    """
    cut = []
    if start_s is not None:
        cut += ["-ss", f"{start_s:.3f}"]
    if duration_s is not None:
        cut += ["-t", f"{duration_s:.3f}"]
    result = subprocess.run(
        ["ffmpeg", "-v", "error", *cut, "-i", str(wav_path), "-ac", "1", "-b:a", bitrate, "-f", "mp3", "pipe:1"],
        capture_output=True,
        check=True,
    )
    return "data:audio/mpeg;base64," + base64.b64encode(result.stdout).decode("ascii")
