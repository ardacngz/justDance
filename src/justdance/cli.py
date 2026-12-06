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


def _refine(args):
    import os
    from justdance.choreography.debug import write_summary, write_timeline
    from justdance.choreography.library import load_library
    from justdance.choreography.loader import load_analysis, validate_audio
    from justdance.choreography.mapping import load_mapping
    from justdance.choreography.planner import plan_choreography
    from justdance.choreography.refiner import apply_refinement, proposal_payload

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    analysis = load_analysis(args.analysis)
    audio_info = validate_audio(analysis, args.audio)
    if audio_info["duration_s"] > 30.0:
        raise ValueError("Gemini refinement supports WAV clips up to 30 seconds")
    library = load_library(args.library)
    mapping = load_mapping(args.mapping)
    baseline = plan_choreography(analysis, library, mapping, args.difficulty, args.seed,
                                 args.max_phrases, audio_info)
    posture = baseline.generation["posture"]
    payload = proposal_payload(analysis, library, baseline, args.difficulty, posture)
    output = args.output or Path(args.analysis).with_name("choreography.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    baseline_path = output.with_name("choreography_baseline.json")
    baseline_path.write_text(baseline.model_dump_json(indent=2), encoding="utf-8")
    if not args.run:
        provider = getattr(args, "provider", None) or os.getenv("GEMINI_PROVIDER", "fal")
        default_model = os.getenv("FAL_GEMINI_MODEL", "google/gemini-3.8-flash") if provider == "fal" else os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        print(f"Provider: {provider}\nMode: {args.mode} (dry-run; no model request sent)\nModel: {args.model or default_model}\nAudio duration: {audio_info['duration_s']:.3f}s\nPhrases: {len(baseline.phrases)}\nBaseline: {baseline_path}\nPayload bytes (text JSON): {len(json.dumps(payload, ensure_ascii=False).encode('utf-8'))}")
        return
    from justdance.choreography.gemini_client import refine_with_gemini
    try:
        raw, metadata = refine_with_gemini(payload, mode=args.mode, audio_path=args.audio,
                                           model=args.model, max_output_tokens=args.max_output_tokens,
                                           provider=getattr(args, "provider", None))
    except Exception as exc:
        detail = str(exc)
        for secret in (os.getenv("GEMINI_API_KEY"), os.getenv("FAL_KEY")):
            if secret:
                detail = detail.replace(secret, "[redacted]")
        raise RuntimeError(f"Gemini request failed; no automatic retry was made. Valid baseline is at {baseline_path}. Details: {detail}") from exc
    raw_path = output.with_name("choreography_refinement_response.json")
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    metadata_path = output.with_name("choreography_refinement_metadata.json")
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        refined = apply_refinement(raw, analysis, library, baseline, mapping)
    except (ValueError, TypeError) as exc:
        # Keep a valid deterministic result available when a proposal is malformed.
        baseline.warnings.append(f"Gemini refinement rejected; baseline retained: {exc}")
        refined = baseline
        refined.generation["strategy"] = "rule_based+refinement_rejected"
        refined.validation = __import__("justdance.choreography.validator", fromlist=["validate_choreography"]).validate_choreography(refined, analysis, library, mapping)
        output.write_text(refined.model_dump_json(indent=2), encoding="utf-8")
        raise ValueError(f"Refinement rejected; valid baseline retained at {output}: {exc}") from exc
    output.write_text(refined.model_dump_json(indent=2), encoding="utf-8")
    write_timeline(refined, analysis, output.with_name("choreography_timeline.png"))
    write_summary(refined, output.with_name("choreography_summary.txt"))
    print(f"Final choreography: {output}\nBaseline: {baseline_path}\nRaw structured response: {raw_path}\nMetadata: {metadata_path}\nStructural validation: {refined.validation['structural_validation']}")


def _compare(args):
    from justdance.choreography.comparison import run_comparison
    run_dir = run_comparison(
        args.analysis, args.audio, library_path=args.library, mapping_path=args.mapping,
        output_root=args.output_root, difficulty=args.difficulty, seed=args.seed,
        provider=getattr(args, "provider", None),
        max_phrases=args.max_phrases, model=args.model,
        max_output_tokens=args.max_output_tokens, run_models=args.run,
    )
    print(f"Comparison directory: {run_dir}\nReport: {run_dir / 'comparison.md'}\n"
          f"Status: {'Gemini requests submitted' if args.run else 'dry-run; no Gemini requests sent'}")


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
    choreo.add_argument("--library", type=Path, default=Path("moves.json"))
    choreo.add_argument("--mapping", type=Path, default=Path("assets/choreography/mapping_rules.json"))
    choreo.add_argument("--output", type=Path)
    choreo.add_argument("--debug", action="store_true", help="also write a diagnostic WAV with phrase/move clicks")
    refine = commands.add_parser("refine", help="refine a rule-based choreography with Gemini (dry-run by default)")
    refine.add_argument("analysis", type=Path)
    refine.add_argument("--audio", type=Path, required=True)
    refine.add_argument("--mode", choices=["llm-text", "llm-audio"], default="llm-text")
    refine.add_argument("--provider", choices=["fal", "google"], help="defaults to GEMINI_PROVIDER (fal)")
    refine.add_argument("--model")
    refine.add_argument("--difficulty", choices=["easy", "medium", "hard"], default="easy")
    refine.add_argument("--seed", type=int, default=42)
    refine.add_argument("--max-phrases", type=_positive_int)
    refine.add_argument("--library", type=Path, default=Path("moves.json"))
    refine.add_argument("--mapping", type=Path, default=Path("assets/choreography/mapping_rules.json"))
    refine.add_argument("--output", type=Path)
    refine.add_argument("--max-output-tokens", type=_positive_int, default=4096)
    refine.add_argument("--run", action="store_true", help="submit one Gemini request")
    compare = commands.add_parser("compare", help="prepare or run rule/text/audio strategies on the same clip")
    compare.add_argument("analysis", type=Path)
    compare.add_argument("--audio", type=Path, required=True)
    compare.add_argument("--difficulty", choices=["easy", "medium", "hard"], default="easy")
    compare.add_argument("--seed", type=int, default=42)
    compare.add_argument("--max-phrases", type=_positive_int)
    compare.add_argument("--library", type=Path, default=Path("moves.json"))
    compare.add_argument("--mapping", type=Path, default=Path("assets/choreography/mapping_rules.json"))
    compare.add_argument("--output-root", type=Path)
    compare.add_argument("--model")
    compare.add_argument("--provider", choices=["fal", "google"], help="defaults to GEMINI_PROVIDER (fal)")
    compare.add_argument("--max-output-tokens", type=_positive_int, default=4096)
    compare.add_argument("--run", action="store_true", help="submit one text and one audio Gemini request")
    args = parser.parse_args(argv)
    if args.command == "choreograph":
        try:
            _choreograph(args)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    elif args.command == "refine":
        try:
            _refine(args)
        except (ValueError, OSError, ImportError, RuntimeError) as exc:
            parser.error(str(exc))
    elif args.command == "compare":
        try:
            _compare(args)
        except (ValueError, OSError, ImportError, RuntimeError) as exc:
            parser.error(str(exc))
