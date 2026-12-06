import hashlib
import json
import wave
from pathlib import Path


def write_wav(path: Path, duration=8.0):
    rate, frames = 44100, int(44100 * duration)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2); out.setsampwidth(2); out.setframerate(rate)
        out.writeframes(b"\0\0\0\0" * frames)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def analysis_data(bpm=120, n_beats=16, drift=False, meter=4, sha="0"*64, duration=None,
                  optional=False, pickup=False, sections=None):
    ibi = 60 / bpm
    times = [0.2]
    for i in range(1, n_beats):
        times.append(times[-1] + ibi + ((i % 3) - 1) * .006 if drift else times[-1] + ibi)
    end_time = times[-1] + ibi
    duration = duration or end_time + .4
    pickup_beats = 2 if pickup else 0
    beats = []
    for i, t in enumerate(times):
        rel = i-pickup_beats
        count8 = 0 if i < pickup_beats else 1 + max(0, rel)//8 if pickup else i//8
        count_in_8 = i+1 if i < pickup_beats else (rel % 8)+1 if pickup else i%8+1
        b = {"index": i, "time": round(t, 6), "bar": max(0, rel)//4 if i >= pickup_beats else 0,
             "beat_in_bar": (3+i) if i < pickup_beats else max(0, rel)%4+1,
             "is_downbeat": i >= pickup_beats and rel%4 == 0, "count8": count8,
             "count_in_8": count_in_8, "interpolated": i == 3}
        if optional: b["energy"] = .2 if i < 8 else .85
        beats.append(b)
    counts = []
    ranges = [(0, pickup_beats)] if pickup_beats else []
    next_start = pickup_beats
    while next_start < n_beats:
        end = min(next_start+8, n_beats)
        ranges.append((next_start,end)); next_start=end
    for start, end in ranges:
        counts.append({"index": len(counts), "start_beat": start, "end_beat": end,
                       "start_time": times[start], "end_time": times[end] if end < n_beats else end_time,
                       "is_pickup": bool(pickup and start == 0), "energy": "low" if optional and start == 0 else "high" if optional else None})
    data = {"schema_version":"1.0", "song":{"slug":"synthetic", "sha256":sha, "duration_s":duration,"sample_rate":44100},
            "tempo":{"bpm":bpm,"meter":meter,"median_ibi_s":ibi,"grid_start_time":times[0],"grid_end_time":end_time},
            "beats":beats,"bars":[],"counts8":counts,"warnings":[],"provenance":{"beats":"fixture","checkpoint":"test"}}
    if sections is not None: data["sections"] = sections
    if optional:
        data["accents"] = [{"beat_index": 4, "strength": 1.0}]
        data["pauses"] = []
        data["sections"] = sections or [{"label":"hook","start_beat":0,"end_beat":8},{"label":"hook","start_beat":8,"end_beat":16}]
    return data


def write_analysis(path, **kwargs):
    data=analysis_data(**kwargs)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data
