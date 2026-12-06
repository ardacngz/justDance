"""Optional local media operations backed by FFmpeg."""
import subprocess
from pathlib import Path


def extract_last_frame(video: str | Path, output: str | Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-sseof", "-0.1", "-i", str(video), "-frames:v", "1", str(output)], check=True, capture_output=True)


def concatenate_videos(first: str | Path, second: str | Path, output: str | Path) -> None:
    listing = Path(output).with_suffix(".concat.txt")
    listing.write_text(f"file '{Path(first).resolve()}'\nfile '{Path(second).resolve()}'\n", encoding="utf-8")
    try:
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(output)], check=True, capture_output=True)
    finally:
        listing.unlink(missing_ok=True)
