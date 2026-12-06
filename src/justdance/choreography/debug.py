"""Human-readable summaries and lightweight diagnostics."""
import math
import os
import struct
import wave
from pathlib import Path


def write_summary(choreo, path: str | Path):
    lines = [f"Song: {choreo.song['slug']} | strategy: {choreo.generation['strategy']} | partial: {choreo.partial}", ""]
    for phrase in choreo.phrases:
        lines.append(f"Phrase {phrase.phrase_id + 1} | Motif {phrase.motif_id} | Beats {phrase.start_beat + 1}-{phrase.end_beat} | Energy {phrase.energy or 'unknown'}")
        for move in phrase.moves:
            a, b = move.start_beat - phrase.start_beat + 1, move.end_beat - phrase.start_beat
            lines.append(f"  Counts {a}-{b}: {move.name}{' (mirrored)' if move.mirrored else ''}")
        lines.append("")
    if choreo.leading_hold:
        lines.append(f"Leading neutral hold: {choreo.leading_hold['start_time']:.3f}-{choreo.leading_hold['end_time']:.3f}s")
    if choreo.trailing_hold:
        lines.append(f"Trailing neutral hold: {choreo.trailing_hold['start_time']:.3f}-{choreo.trailing_hold['end_time']:.3f}s")
    if choreo.warnings:
        lines += ["Warnings:"] + [f"- {w}" for w in choreo.warnings]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_timeline(choreo, analysis, path: str | Path):
    cache_dir = Path(path).parent / ".mpl-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache_dir))
    os.environ.setdefault("XDG_CACHE_HOME", str(cache_dir))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    fig, ax = plt.subplots(figsize=(max(12, analysis.song.duration_s / 8), 5))
    for beat in analysis.beats:
        ax.axvline(beat.time, color="#d1d5db", linewidth=.5, zorder=0)
        if beat.is_downbeat:
            ax.axvline(beat.time, color="#6b7280", linewidth=1.15, zorder=0)
    phrase_boundaries = {p.start_time for p in choreo.phrases} | {p.end_time for p in choreo.phrases}
    for boundary in sorted(phrase_boundaries):
        ax.axvline(boundary, color="#7c3aed", linestyle="--", linewidth=1.15, alpha=.7)
    colors = {"low": "#93c5fd", "medium": "#86efac", "high": "#fca5a5"}
    short_names = {"Neutral Hold": "Hold", "Reset Step": "Reset", "Shoulder Bounce": "Shoulder", "Freestyle Bounce": "Bounce"}
    for y, phrase in enumerate(choreo.phrases):
        for move in phrase.moves:
            ax.add_patch(Rectangle((move.start_time, y-.32), move.end_time-move.start_time, .64,
                                   facecolor=colors.get(move.energy, "#ddd6fe"), edgecolor="#374151", linewidth=.6))
            width = move.end_time - move.start_time
            label = short_names.get(move.name, move.name) if width < .9 else move.name
            ax.text((move.start_time+move.end_time)/2, y, label, ha="center", va="center",
                    fontsize=6 if width < .9 else 7, clip_on=True)
    ax.set_xlim(0, analysis.song.duration_s)
    ax.set_ylim(-.7, max(.7, len(choreo.phrases)-.3))
    ax.set_yticks(range(len(choreo.phrases)), [f"Phrase {p.phrase_id+1} | {p.energy or 'energy n/a'} | motif {p.motif_id}" for p in choreo.phrases])
    ax.set_xlabel("Time (seconds) — source WAV timestamps")
    ax.set_title(f"Beat-aligned choreography: {choreo.song['slug']} (purple dashed = 8-count boundary)")
    ax.grid(axis="x", alpha=.15)
    ax.plot([], [], color="#d1d5db", label="Beat")
    ax.plot([], [], color="#6b7280", linewidth=1.15, label="Downbeat")
    ax.plot([], [], color="#7c3aed", linestyle="--", label="8-count boundary")
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def write_debug_audio(source: str | Path, choreo, output: str | Path):
    """Copy PCM samples and add brief phrase/move clicks; source remains untouched."""
    with wave.open(str(source), "rb") as src:
        params = src.getparams()
        if params.sampwidth != 2:
            raise ValueError("Debug clicks require 16-bit PCM WAV")
        data = bytearray(src.readframes(params.nframes))
    channels, rate = params.nchannels, params.framerate
    points = []
    for phrase in choreo.phrases:
        points.append((phrase.start_time, 1700.0, 0.7))
        points.extend((move.start_time, 1000.0, 0.35) for move in phrase.moves)
    for time_s, freq, gain in points:
        start = max(0, int(time_s * rate))
        n = min(int(.035 * rate), max(0, params.nframes-start))
        for i in range(n):
            sample = int(12000 * gain * math.sin(2 * math.pi * freq * i / rate) * (1-i/n))
            frame = start + i
            for channel in range(channels):
                pos = (frame * channels + channel) * 2
                old = struct.unpack_from("<h", data, pos)[0]
                struct.pack_into("<h", data, pos, max(-32768, min(32767, old + sample)))
    with wave.open(str(output), "wb") as dst:
        dst.setparams(params)
        dst.writeframes(data)
