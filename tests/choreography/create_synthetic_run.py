"""Create a deterministic local Team 1-shaped demo run (no private song data)."""
import json
from pathlib import Path

from tests.choreography.helpers import analysis_data, write_wav


def create(destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    wav = destination / "input.wav"
    sha = write_wav(wav, duration=8.4)
    data = analysis_data(sha=sha, duration=8.4, optional=True)
    (destination / "analysis.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


if __name__ == "__main__":
    create(Path("runs/synthetic-demo"))
