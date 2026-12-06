"""Debug outputs for checking the analysis by ear and eye.

    write_click_track: the song with a high click on every downbeat, a low click
    on every other beat, and (optionally) an extra-high, longer click at the start
    of every 8-count. Wrong beats and misplaced phrases are easy to hear.

    write_analysis_plot: analysis_debug.png. A beat-gap panel for the whole song
    (missing, extra or shifted beats show up as dots off the median line), then
    the waveform in 30-second rows with beats, downbeats, shaded 8-counts, the
    pickup and filled-in beats.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import numpy as np
import soundfile as sf

CLICK_S = 0.03
COUNT8_HZ = 2400.0
DOWNBEAT_HZ = 1500.0
BEAT_HZ = 900.0
CLICK_GAIN = 0.5
MUSIC_GAIN = 0.6


def _click(freq: float, sr: int, length_s: float = CLICK_S) -> np.ndarray:
    t = np.arange(int(length_s * sr)) / sr
    return np.sin(2 * np.pi * freq * t) * np.exp(-t / (length_s / 5))


def write_click_track(wav_path: Path | str, beats, downbeats, dest: Path | str,
                      count8_starts=()) -> Path:
    audio, sr = sf.read(str(wav_path), dtype="float64", always_2d=True)
    mix = audio * MUSIC_GAIN
    down = set(np.round(np.asarray(downbeats, float), 6))
    count8 = set(np.round(np.asarray(count8_starts, float), 6))
    top, hi, lo = _click(COUNT8_HZ, sr, 2 * CLICK_S), _click(DOWNBEAT_HZ, sr), _click(BEAT_HZ, sr)

    for t in np.asarray(beats, float):
        key = round(float(t), 6)
        click = top if key in count8 else hi if key in down else lo
        start = int(round(t * sr))
        end = min(start + len(click), len(mix))
        if 0 <= start < len(mix):
            mix[start:end] += CLICK_GAIN * click[: end - start, None]

    dest = Path(dest)
    sf.write(str(dest), np.clip(mix, -1.0, 1.0), sr, subtype="PCM_16")
    return dest


# ------------------------------------------------------------------ plot

ROW_S = 30.0  # seconds of waveform per row
ENVELOPE_BINS = 3000  # per row

# Reference palette (dataviz skill), light surface.
SURFACE = "#ffffff"
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"
WAVE = "#cfcfcf"
BEAT = "#9c9c9c"
DOWNBEAT = "#257de0"  # series 1, blue
COUNT_TINTS = ("#eef5fe", "#d9e9fc")  # two light steps of the blue ramp
PICKUP = "#fde3d5"  # light tint of series 2, orange
FILLED = "#6a4ce2"  # series 7, violet
PAUSE = "#666666"  # hatched neutral, not a status colour


def _envelope(y: np.ndarray, sr: int, a: float, b: float, bins: int) -> tuple[np.ndarray, np.ndarray]:
    i, j = int(a * sr), min(int(b * sr), len(y))
    seg = np.abs(y[i:j])
    if len(seg) == 0:
        return np.array([a, b]), np.zeros(2)
    per = max(1, len(seg) // bins)
    n = len(seg) // per
    env = seg[: n * per].reshape(n, per).max(axis=1) if n else seg
    t = a + (np.arange(len(env)) + 0.5) * per / sr
    return t, env


def write_analysis_plot(wav_path: Path | str, analysis, dest: Path | str) -> Path:
    """Draw analysis_debug.png from input.wav and a validated AnalysisFile."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.transforms import blended_transform_factory

    audio, sr = sf.read(str(wav_path), dtype="float64", always_2d=True)
    y = audio.mean(axis=1)
    peak = float(np.max(np.abs(y))) or 1.0
    duration = len(y) / sr

    beats = analysis.beats
    times = np.array([b.time for b in beats])
    down = times[[b.is_downbeat for b in beats]]
    filled = times[[b.interpolated for b in beats]]
    plain = times[[not b.is_downbeat and not b.interpolated for b in beats]]
    row_s = min(ROW_S, float(np.ceil(duration)))  # a short clip fills the width
    n_rows = max(1, int(np.ceil(duration / row_s)))
    tick_step = 1.0 if row_s <= 15 else 5.0

    warning_lines = textwrap.wrap("warnings: " + "  |  ".join(analysis.warnings), 210) if analysis.warnings else []
    header_in = 0.95 + 0.2 * len(warning_lines)  # title, legend, warnings

    plt.rcParams.update({"font.size": 9, "text.color": TEXT, "axes.labelcolor": TEXT_2,
                         "xtick.color": TEXT_2, "ytick.color": TEXT_2, "axes.edgecolor": GRID})
    has_energy = analysis.energy_curve is not None
    has_inst = beats[0].instruments is not None
    stem_names = list(beats[0].instruments) if has_inst else []
    panel_h = [1.6] + ([1.6] if has_energy else []) + ([0.35 * len(stem_names) + 0.5] if has_inst else [])
    panels = len(panel_h)  # beat gaps (+ loudness, + instruments) above the waveform rows
    fig_h = header_in + 0.4 + 1.25 * sum(panel_h) + 1.35 * n_rows
    fig = plt.figure(figsize=(16, fig_h), facecolor=SURFACE)
    grid = fig.add_gridspec(n_rows + panels, 1, height_ratios=panel_h + [1.0] * n_rows,
                            hspace=0.55, top=1 - (header_in + 0.3) / fig_h, bottom=0.45 / fig_h,
                            left=0.045, right=0.99)

    # Header: title, legend, warnings
    t = analysis.tempo
    full = sum(1 for c in analysis.counts8 if c.n_beats == 8)
    short = sum(1 for c in analysis.counts8 if c.n_beats != 8 and not c.is_pickup)
    pickup = analysis.counts8[0].n_beats if analysis.counts8[0].is_pickup else 0
    fig.text(0.045, 1 - 0.28 / fig_h,
             f"{analysis.song.slug}  ·  {t.bpm:.2f} BPM  ·  {len(beats)} beats  ·  {len(analysis.bars)} bars  ·  "
             f"{full} full 8-counts" + (f" + {short} short" if short else "")
             + (f"  ·  pickup {pickup} beat(s)" if pickup else ""),
             fontsize=12, fontweight="bold", va="center")
    for i, line in enumerate(warning_lines):
        fig.text(0.045, 1 - (0.92 + 0.2 * i) / fig_h, line, fontsize=8.5, color=TEXT_2, va="center")

    # Beat-gap panel
    ax = fig.add_subplot(grid[0])
    gaps = np.diff(times) * 1000
    med = t.median_ibi_s * 1000
    lo, hi = 0.6 * med, 1.4 * med
    shown = np.clip(gaps, lo, hi)
    off = (gaps < lo) | (gaps > hi)
    ax.axhline(med, color=TEXT_2, lw=1, ls="--", zorder=1)
    ax.text(0.998, med + 0.02 * med, f"median {med:.0f} ms", ha="right", va="bottom", fontsize=8, color=TEXT_2,
            transform=blended_transform_factory(ax.transAxes, ax.transData), zorder=4,
            bbox=dict(facecolor=SURFACE, edgecolor="none", alpha=0.85, pad=1.5))
    ax.scatter(times[:-1][~off], shown[~off], s=10, color=DOWNBEAT, zorder=2, linewidths=0)
    ax.scatter(times[:-1][off], shown[off], s=24, marker="^", color=DOWNBEAT, zorder=2, linewidths=0)
    ax.set_xlim(0, duration)
    ax.set_ylim(lo - 0.03 * med, hi + 0.03 * med)
    ax.set_ylabel("gap to next beat (ms)")
    ax.set_title("Beat gaps (dots far from the line = extra, missing or shifted beats; ▲ = off the scale)",
                 loc="left", fontsize=9, color=TEXT_2)
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for s in ax.spines.values():
        s.set_visible(False)

    # Loudness panel (Extra 1)
    if has_energy:
        ax = fig.add_subplot(grid[1])
        curve = analysis.energy_curve
        ct = (np.arange(len(curve.mix)) + 0.5) * curve.hop_s
        ax.plot(ct, curve.mix, color=WAVE, lw=0.8, zorder=1)
        for c in analysis.counts8:
            ax.hlines(c.energy, c.start_time, c.end_time, color=DOWNBEAT, lw=2.2, zorder=2)
        for p in analysis.pauses or []:
            ax.axvspan(p.start_time, p.end_time, facecolor="none", edgecolor=PAUSE, hatch="////", lw=0, zorder=0)
        ax.set_xlim(0, duration)
        ax.set_ylim(-0.03, 1.05)
        ax.set_yticks([0, 0.5, 1])
        ax.set_ylabel("loudness (0-1)")
        ax.set_title(f"Loudness: blue = per 8-count, gray = every 50 ms  "
                     f"(0 = {curve.db_at_0:.1f} dBFS, 1 = {curve.db_at_1:.1f} dBFS)",
                     loc="left", fontsize=9, color=TEXT_2)
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        for s in ax.spines.values():
            s.set_visible(False)

    # Instrument panel (Extra 5): one row per stem, sequential blue = level
    if has_inst:
        from matplotlib.colors import LinearSegmentedColormap

        ax = fig.add_subplot(grid[panels - 1])
        edges = np.append(times, t.grid_end_time)
        levels = np.array([[b.instruments[s] for b in beats] for s in stem_names])
        ramp = LinearSegmentedColormap.from_list("blue", [SURFACE, "#cce3fd", "#6aabf1", DOWNBEAT, "#0e3d7e"])
        ax.pcolormesh(edges, np.arange(len(stem_names) + 1), levels, cmap=ramp, vmin=0, vmax=1, shading="flat")
        ax.set_yticks(np.arange(len(stem_names)) + 0.5, stem_names)
        ax.invert_yaxis()
        ax.set_xlim(0, duration)
        ax.tick_params(axis="y", length=0)
        ax.set_title(f"Instruments per beat: white = silent, dark blue = at its loudest "
                     f"(each stem scaled to itself; {analysis.provenance.stems})",
                     loc="left", fontsize=9, color=TEXT_2)
        for s in ax.spines.values():
            s.set_visible(False)

    # Waveform rows
    for r in range(n_rows):
        a, b = r * row_s, (r + 1) * row_s
        ax = fig.add_subplot(grid[r + panels])
        trans = blended_transform_factory(ax.transData, ax.transAxes)
        k = 0
        for c in analysis.counts8:
            if c.end_time < a or c.start_time > b:
                k += 0 if c.is_pickup else 1
                continue
            color = PICKUP if c.is_pickup else COUNT_TINTS[k % 2]
            ax.axvspan(c.start_time, c.end_time, color=color, lw=0, zorder=0)
            label = "pickup" if c.is_pickup else f"8c {c.index}" + ("" if c.n_beats == 8 else f" ({c.n_beats})")
            if a <= c.start_time < b - 0.04 * row_s:  # no label that would be cut off at the edge
                ax.text(c.start_time + 0.06, 0.97, label, transform=trans, fontsize=7.5, color=TEXT_2, va="top")
            k += 0 if c.is_pickup else 1
        for p in analysis.pauses or []:
            if p.end_time > a and p.start_time < b:
                ax.axvspan(p.start_time, p.end_time, facecolor="none", edgecolor=PAUSE, hatch="////",
                           lw=0, zorder=1.5)
                name = "pause" if p.kind == "silence" else "drum break"
                ax.text(max(p.start_time, a) + 0.06, 0.04, f"{name} ({p.n_beats})", transform=trans,
                        fontsize=7.5, color=TEXT, va="bottom", zorder=4,
                        bbox=dict(facecolor=SURFACE, edgecolor="none", alpha=0.9, pad=1.5))
        et, env = _envelope(y, sr, a, b, ENVELOPE_BINS)
        ax.fill_between(et, -env / peak, env / peak, color=WAVE, lw=0, zorder=1)
        in_row = lambda x: x[(x >= a) & (x < b)]
        ax.vlines(in_row(plain), -1, 0.82, color=BEAT, lw=0.7, zorder=2)
        ax.vlines(in_row(down), -1, 0.82, color=DOWNBEAT, lw=1.8, zorder=3)
        ax.vlines(in_row(filled), -1, 0.82, color=FILLED, lw=1.4, ls=(0, (3, 2)), zorder=3)
        ax.axvline(t.grid_end_time, color=TEXT_2, lw=1, ls=":", zorder=3) if a <= t.grid_end_time < b else None
        ax.set_xlim(a, b)
        ax.set_ylim(-1.02, 1.12)
        ax.set_yticks([])
        ax.set_xticks(np.arange(a, b + 0.01, tick_step))
        ax.tick_params(axis="x", labelsize=8, length=3)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        if r == n_rows - 1:
            ax.set_xlabel("time (s)")

    handles = [
        Line2D([], [], color=BEAT, lw=1, label="beat"),
        Line2D([], [], color=DOWNBEAT, lw=2, label="downbeat (bar start)"),
        Line2D([], [], color=FILLED, lw=1.5, ls=(0, (3, 2)), label="filled-in beat"),
        Patch(color=COUNT_TINTS[1], label="8-count (alternating shade)"),
        Patch(color=PICKUP, label="pickup"),
        Patch(facecolor="none", edgecolor=PAUSE, hatch="////", lw=0, label="pause / drum break"),
        Line2D([], [], color=TEXT_2, lw=1, ls=":", label="grid end"),
    ]
    fig.legend(handles=handles, loc="center left", ncol=7, frameon=False, fontsize=8.5,
               bbox_to_anchor=(0.04, 1 - 0.6 / fig_h), handlelength=2.2, columnspacing=2.0)

    dest = Path(dest)
    fig.savefig(dest, dpi=110, facecolor=SURFACE)
    plt.close(fig)
    return dest
