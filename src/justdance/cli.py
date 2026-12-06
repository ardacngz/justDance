"""Command-line entry point for the justdance tools."""
import argparse
import json
from pathlib import Path


def _choreograph(args):
    from justdance.choreography.debug import write_debug_audio, write_summary, write_timeline
    from justdance.choreography.library import load_library
    from justdance.choreography.loader import load_analysis, validate_audio
    from justdance.choreography.mapping import load_mapping
    from justdance.choreography.planner import plan_choreography

    analysis = load_analysis(args.analysis)
    audio_info = validate_audio(analysis, args.audio)
    library = load_library(args.library)
    mapping = load_mapping(args.mapping)
    result = plan_choreography(analysis, library, mapping, args.difficulty, args.seed, args.max_phrases, audio_info)
    output = args.output or Path(args.analysis).with_name("choreography.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    timeline = output.with_name("choreography_timeline.png")
    summary = output.with_name("choreography_summary.txt")
    evaluation = output.with_name("choreography_evaluation.json")
    write_timeline(result, analysis, timeline)
    write_summary(result, summary)
    evaluation.write_text(json.dumps(result.validation, indent=2), encoding="utf-8")
    if args.debug:
        write_debug_audio(args.audio, result, output.with_name("choreography_debug.wav"))
    print(f"Choreography: {output}\nTimeline: {timeline}\nSummary: {summary}\nEvaluation: {evaluation}")
    if args.debug:
        print(f"Debug audio: {output.with_name('choreography_debug.wav')}")
    print(f"Structural validation: {result.validation['structural_validation']} | beat coverage: {result.validation['beat_coverage_percent']:.1f}%")


def _positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description="Just Dance project tools")
    commands = parser.add_subparsers(dest="command", required=True)
    choreo = commands.add_parser("choreograph", help="generate structured choreography from Team 1 analysis")
    choreo.add_argument("analysis", type=Path)
    choreo.add_argument("--audio", type=Path, required=True)
    choreo.add_argument("--difficulty", choices=["easy", "medium", "hard"], default="easy")
    choreo.add_argument("--seed", type=int, default=42)
    choreo.add_argument("--max-phrases", type=_positive_int)
    choreo.add_argument("--library", type=Path, default=Path("assets/choreography/dance_moves.json"))
    choreo.add_argument("--mapping", type=Path, default=Path("assets/choreography/mapping_rules.json"))
    choreo.add_argument("--output", type=Path)
    choreo.add_argument("--debug", action="store_true", help="also write a diagnostic WAV with phrase/move clicks")
    args = parser.parse_args(argv)
    if args.command == "choreograph":
        try:
            _choreograph(args)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
