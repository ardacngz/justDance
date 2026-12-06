"""Extra 5, part 1: stem separation with fal-ai/demucs (paid, opt-in).

    Input:  input.wav
    Output: <out_dir>/stems/{vocals,drums,bass,guitar,piano,other}.wav, aligned
            sample-for-sample with input.wav, plus stems/manifest.json

Parameters are from https://fal.ai/models/fal-ai/demucs/llms.txt:
  audio_url (required), model (default "htdemucs_6s"), stems, output_format
  ("wav" | "mp3"); outputs one File per stem (vocals, drums, bass, other,
  guitar, piano; guitar and piano only with htdemucs_6s).
  Price: $0.0007 per second of audio.

The call happens only when asked (`analyze --stems`), never in tests. A song is
paid for once: the result is cached by a hash of the input and parameters.
`--dry-run` logs the estimated cost and sends nothing. Stems separated some
other way can be used with `analyze --stems-dir DIR` (same file names).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from analysis.audio import sha256_of

ENDPOINT = "fal-ai/demucs"
MODEL = "htdemucs_6s"
STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")
OUTPUT_FORMAT = "wav"
PRICE_PER_S = 0.0007  # from the model page
MAX_ALIGN_S = 0.1  # stems may be shifted by up to this much (MP3 decoder delay)
ALIGN_WINDOW_S = 30.0


class StemsError(RuntimeError):
    pass


@dataclass(frozen=True)
class StemsResult:
    paths: dict[str, Path]  # stem name -> aligned WAV
    source: str  # "fal-ai/demucs htdemucs_6s" or "local: <dir>"
    cached: bool = False
    cost_usd: float = 0.0
    warnings: tuple[str, ...] = field(default_factory=tuple)


def estimate_cost(duration_s: float) -> float:
    return round(duration_s * PRICE_PER_S, 4)


def cache_key(input_sha256: str) -> str:
    params = {"endpoint": ENDPOINT, "model": MODEL, "stems": list(STEMS),
              "output_format": OUTPUT_FORMAT, "input_sha256": input_sha256}
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()


def log_cost(out_dir: Path, **entry) -> None:
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "endpoint": ENDPOINT, **entry}
    with open(out_dir / "costs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


# ------------------------------------------------------------ alignment


def find_offset(reference: np.ndarray, other: np.ndarray, sr: int) -> int:
    """Samples by which `other` lags `reference` (positive = other is late)."""
    from scipy.signal import fftconvolve

    n = min(len(reference), len(other), int(ALIGN_WINDOW_S * sr))
    max_lag = int(MAX_ALIGN_S * sr)
    a = reference[:n] - reference[:n].mean()
    b = other[:n] - other[:n].mean()
    corr = fftconvolve(b, a[::-1], mode="full")  # index n-1 = zero lag
    lags = np.arange(-(n - 1), n)
    keep = np.abs(lags) <= max_lag
    return int(lags[keep][np.argmax(corr[keep])])


def align_to_input(stems: dict[str, np.ndarray], mix: np.ndarray, sr: int) -> tuple[dict[str, np.ndarray], int]:
    """Shift and pad/trim all stems together so their sum lines up with the mix."""
    total = sum(s if s.ndim == 1 else s.mean(axis=1) for s in stems.values())
    lag = find_offset(mix if mix.ndim == 1 else mix.mean(axis=1), total, sr)
    out = {}
    for name, s in stems.items():
        if lag > 0:  # stem is late: drop its first `lag` samples
            s = s[lag:]
        elif lag < 0:  # stem is early: pad its start
            s = np.concatenate([np.zeros((-lag,) + s.shape[1:]), s])
        if len(s) < len(mix):
            s = np.concatenate([s, np.zeros((len(mix) - len(s),) + s.shape[1:])])
        out[name] = s[: len(mix)]
    return out, lag


def _write_aligned(raw: dict[str, Path], wav_path: Path, stems_dir: Path) -> tuple[dict[str, Path], list[str]]:
    mix, sr = sf.read(str(wav_path), dtype="float64")
    data = {}
    for name, p in raw.items():
        s, s_sr = sf.read(str(p), dtype="float64")
        if s_sr != sr:
            raise StemsError(f"{p.name} is {s_sr} Hz, input.wav is {sr} Hz")
        data[name] = s
    aligned, lag = align_to_input(data, mix, sr)
    warnings = []
    if lag:
        warnings.append(f"stems were {lag / sr * 1000:+.1f} ms off input.wav and were re-aligned")
    stems_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, s in aligned.items():
        dest = stems_dir / f"{name}.wav"
        sf.write(str(dest), s, sr, subtype="PCM_16")
        paths[name] = dest
    return paths, warnings


# ------------------------------------------------------------ sources


def load_cached(out_dir: Path) -> StemsResult | None:
    """Stems from an earlier fal run for this exact input.wav, if present."""
    stems_dir, wav = out_dir / "stems", out_dir / "input.wav"
    manifest = stems_dir / "manifest.json"
    if not (manifest.is_file() and wav.is_file()):
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if data.get("cache_key") != cache_key(sha256_of(wav)):
        return None
    paths = {name: stems_dir / f"{name}.wav" for name in STEMS}
    if not all(p.is_file() for p in paths.values()):
        return None
    return StemsResult(paths, data.get("source", f"{ENDPOINT} {MODEL}"), cached=True)


def from_dir(stems_src: Path, out_dir: Path) -> StemsResult:
    """Stems separated some other way: <dir>/<stem>.wav for any of STEMS."""
    raw = {name: stems_src / f"{name}.wav" for name in STEMS if (stems_src / f"{name}.wav").is_file()}
    if not raw:
        raise StemsError(f"no stem files ({', '.join(s + '.wav' for s in STEMS)}) in {stems_src}")
    paths, warnings = _write_aligned(raw, out_dir / "input.wav", out_dir / "stems")
    missing = [s for s in STEMS if s not in raw]
    if missing:
        warnings.append(f"no {', '.join(missing)} stem(s) in {stems_src}")
    return StemsResult(paths, f"local: {stems_src.name}", warnings=tuple(warnings))


def separate(out_dir: Path | str, client=None, dry_run: bool = False) -> StemsResult | None:
    """Stems for <out_dir>/input.wav via fal-ai/demucs, using the cache when possible.

    Returns None in dry-run mode (nothing is sent; the estimate is logged).
    """
    out_dir = Path(out_dir)
    wav = out_dir / "input.wav"
    if (cached := load_cached(out_dir)) is not None:
        log_cost(out_dir, est_usd=0.0, cached=True, dry_run=dry_run)
        return cached

    duration = sf.info(str(wav)).duration
    cost = estimate_cost(duration)
    if dry_run:
        log_cost(out_dir, est_usd=cost, cached=False, dry_run=True, duration_s=round(duration, 3))
        return None

    if client is None:
        from analysis.fal import FalHttpClient

        client = FalHttpClient()
    from analysis.fal import audio_data_uri

    result = client.run(ENDPOINT, {
        "audio_url": audio_data_uri(wav),
        "model": MODEL,
        "stems": list(STEMS),
        "output_format": OUTPUT_FORMAT,
    })
    log_cost(out_dir, est_usd=cost, cached=False, dry_run=False, duration_s=round(duration, 3))

    raw_dir = out_dir / "stems" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw = {}
    for name in STEMS:
        file = result.get(name)
        if not file or not file.get("url"):
            raise StemsError(f"{ENDPOINT} returned no '{name}' stem")
        raw[name] = raw_dir / f"{name}.wav"
        client.download(file["url"], raw[name])

    paths, warnings = _write_aligned(raw, wav, out_dir / "stems")
    source = f"{ENDPOINT} {MODEL}"
    (out_dir / "stems" / "manifest.json").write_text(json.dumps({
        "cache_key": cache_key(sha256_of(wav)),
        "source": source,
        "files": {k: p.name for k, p in paths.items()},
        "est_cost_usd": cost,
        "warnings": warnings,
    }, indent=2) + "\n", encoding="utf-8")
    return StemsResult(paths, source, cached=False, cost_usd=cost, warnings=tuple(warnings))
