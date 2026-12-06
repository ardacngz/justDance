"""Run comparable rule-based, Gemini text, and Gemini audio strategies."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time

from .debug import write_summary
from .library import load_library
from .loader import load_analysis, validate_audio
from .mapping import load_mapping
from .planner import plan_choreography
from .refiner import apply_refinement, proposal_payload


INPUT_PRICE_PER_MILLION = 0.30
OUTPUT_PRICE_PER_MILLION = 2.50


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _new_run_dir(parent, slug):
    safe_slug = re.sub(r"[^A-Za-z0-9_-]+", "-", slug).strip("-") or "song"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    base = parent / f"comparison_{safe_slug}_{stamp}"
    candidate, suffix = base, 1
    while True:
        try:
            candidate.mkdir(parents=True, exist_ok=False)
            return candidate
        except FileExistsError:
            candidate = Path(f"{base}_{suffix}")
            suffix += 1


def _usage_and_cost(usage):
    """Normalize common Interactions usage names and return an estimate if known."""
    if not isinstance(usage, dict):
        return {"input_tokens": None, "output_tokens": None, "thought_tokens": None,
                "estimated_cost_usd": None, "pricing_basis": "No token usage returned by API."}
    fal_cost = usage.get("cost")
    if isinstance(fal_cost, (int, float)):
        return {"input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens"),
                "thought_tokens": None, "estimated_cost_usd": float(fal_cost),
                "pricing_basis": "Per-request cost reported by fal.ai/OpenRouter usage."}
    def first(*keys):
        return next((usage[k] for k in keys if isinstance(usage.get(k), (int, float))), None)
    input_tokens = first("total_input_tokens", "input_tokens", "prompt_token_count")
    output_tokens = first("total_output_tokens", "output_tokens", "candidates_token_count")
    thought_tokens = first("total_thought_tokens", "thought_tokens", "thoughts_token_count")
    billed_output = output_tokens
    # Interactions reports thought tokens separately; price output plus thought tokens.
    if output_tokens is not None and thought_tokens is not None:
        billed_output += thought_tokens
    cost = None
    if input_tokens is not None and billed_output is not None:
        cost = (input_tokens * INPUT_PRICE_PER_MILLION + billed_output * OUTPUT_PRICE_PER_MILLION) / 1_000_000
    return {"input_tokens": input_tokens, "output_tokens": output_tokens,
            "thought_tokens": thought_tokens, "estimated_cost_usd": cost,
            "pricing_basis": "Estimate using Gemini 3.5 Flash-Lite standard token rates; verify against current billing."}


def _move_lines(choreo):
    rows = []
    for phrase in choreo.phrases:
        if phrase.moves:
            rows.append(f"Phrase {phrase.phrase_id + 1} (beats [{phrase.start_beat},{phrase.end_beat})): " +
                        "; ".join(f"{m.name} [ {m.start_beat},{m.end_beat}) (ID {m.move_id})" for m in phrase.moves))
        else:
            rows.append(f"Phrase {phrase.phrase_id + 1} (beats [{phrase.start_beat},{phrase.end_beat})): neutral hold")
    return rows


def _strategy_stats(choreo):
    move_freq = Counter(m.name for p in choreo.phrases for m in p.moves)
    transitions = []
    previous = None
    for phrase in choreo.phrases:
        for move in phrase.moves:
            if previous:
                transitions.append(f"{previous.name} → {move.name}")
            previous = move
    rationales = []
    for phrase in choreo.phrases:
        reasons = [m.refinement_rationale for m in phrase.moves if m.refinement_rationale]
        if reasons:
            rationales.append(f"Phrase {phrase.phrase_id + 1}: " + " | ".join(reasons))
    if choreo.overall_rationale:
        rationales.insert(0, f"Overall: {choreo.overall_rationale}")
    return {"moves_by_phrase": _move_lines(choreo), "transitions": transitions,
            "repetitions": {name: count for name, count in sorted(move_freq.items()) if count > 1},
            "movement_frequency": dict(sorted(move_freq.items())), "reasoning": rationales}


def _write_report(run_dir, strategies, manifest):
    labels = [("rule", "Rule-based"), ("text", "Gemini Text"), ("audio", "Gemini Audio")]
    lines = [f"# Choreography strategy comparison: {manifest['song_slug']}", "",
             f"Run: `{run_dir.name}`  ", f"Status: `{manifest['status']}`  ",
             f"Duration: {manifest['audio_duration_s']:.3f}s | Seed: {manifest['seed']} | Difficulty: {manifest['difficulty']}", "",
             "All strategies share one rule-based baseline, one seed, one canonical movement library, and one source beat grid.", "",
             "## Phrase choreography (half-open beat ranges)", "",
             "| Phrase | Rule-based | Gemini Text | Gemini Audio |", "|---|---|---|---|"]
    phrase_count = max((len(s.get("choreography", {}).get("phrases", [])) for s in strategies.values()), default=0)
    def cell(strategy, idx):
        phrases = strategy.get("choreography", {}).get("phrases", [])
        if idx >= len(phrases):
            return "—"
        p = phrases[idx]
        if not p.get("moves"):
            return f"Hold `[ {p['start_beat']},{p['end_beat']})`"
        return "<br>".join(f"**{m['name']}** `[ {m['start_beat']},{m['end_beat']})` (ID {m['move_id']})" for m in p["moves"])
    baseline_phrases = strategies["rule"].get("choreography", {}).get("phrases", [])
    for idx in range(phrase_count):
        phrase_id = baseline_phrases[idx]["phrase_id"] + 1 if idx < len(baseline_phrases) else idx + 1
        lines.append(f"| {phrase_id} | {cell(strategies['rule'], idx)} | {cell(strategies['text'], idx)} | {cell(strategies['audio'], idx)} |")
    lines += ["", "## Transitions and repetitions", "", "| Strategy | Transitions in sequence | Repeated movement names |", "|---|---|---|"]
    for key, label in labels:
        stat = strategies[key].get("stats", {})
        lines.append(f"| {label} | {'; '.join(stat.get('transitions', [])) or '—'} | {', '.join(f'{k} ×{v}' for k,v in stat.get('repetitions', {}).items()) or '—'} |")
    lines += ["", "## Reasoning, latency and estimated API cost", "", "| Strategy | Reasoning | Latency (s) | Estimated API cost (USD) | Status |", "|---|---|---:|---:|---|"]
    for key, label in labels:
        item = strategies[key]
        meta = item.get("metadata", {})
        cost = meta.get("usage_cost", {}).get("estimated_cost_usd")
        cost_text = f"${cost:.6f} estimate" if isinstance(cost, (int, float)) else ("n/a (local strategy)" if key == "rule" else "n/a (request not sent or usage absent)")
        rationale = "<br>".join(item.get("stats", {}).get("reasoning", [])) or item.get("error") or ("Deterministic baseline; no LLM reasoning." if key == "rule" else "—")
        latency = meta.get("latency_seconds")
        latency_text = f"{latency:.3f}" if isinstance(latency, (int, float)) else "—"
        lines.append(f"| {label} | {rationale} | {latency_text} | {cost_text} | {item['status']} |")
    lines += ["", "Cost figures use fal.ai/OpenRouter's per-request usage cost when present; direct Google provider estimates use Gemini token pricing. No pre-run cost is fabricated.", "",
              "Structural validation does not measure subjective musicality, learnability, or physical feasibility.", ""]
    (run_dir / "comparison.md").write_text("\n".join(lines), encoding="utf-8")


def run_comparison(analysis_path, audio_path, *, library_path="moves.json",
                   mapping_path="assets/choreography/mapping_rules.json", output_root=None,
                   difficulty="easy", seed=42, max_phrases=None, model=None,
                   max_output_tokens=4096, run_models=False, provider=None):
    """Always create a unique comparison directory; only call Gemini with run_models."""
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    provider = provider or os.getenv("GEMINI_PROVIDER", "fal")
    if run_models and provider == "fal" and not os.getenv("FAL_KEY"):
        raise ValueError("FAL_KEY is not configured; set it in the environment or local .env before --run")
    if run_models and provider == "google" and not os.getenv("GEMINI_API_KEY"):
        raise ValueError("GEMINI_API_KEY is not configured; set it in the environment or local .env before --run")
    analysis = load_analysis(analysis_path)
    audio_info = validate_audio(analysis, audio_path)
    if audio_info["duration_s"] > 30.0:
        raise ValueError("Comparison requires a source WAV no longer than 30 seconds")
    library_path, mapping_path = Path(library_path), Path(mapping_path)
    library = load_library(library_path)
    mapping = load_mapping(mapping_path)
    started = time.perf_counter()
    baseline = plan_choreography(analysis, library, mapping, difficulty, seed, max_phrases, audio_info)
    rule_latency = time.perf_counter() - started
    root = Path(output_root) if output_root else Path(analysis_path).parent / "comparisons"
    run_dir = _new_run_dir(root, analysis.song.slug)
    strategy_dirs = {key: run_dir / name for key, name in (("rule", "rule-based"), ("text", "gemini-text"), ("audio", "gemini-audio"))}
    for folder in strategy_dirs.values():
        folder.mkdir()
    (strategy_dirs["rule"] / "choreography.json").write_text(baseline.model_dump_json(indent=2), encoding="utf-8")
    write_summary(baseline, strategy_dirs["rule"] / "summary.txt")
    payload = proposal_payload(analysis, library, baseline, difficulty, baseline.generation["posture"])
    strategies = {"rule": {"status": "completed", "choreography": baseline.model_dump(mode="json"),
                            "stats": _strategy_stats(baseline), "metadata": {"latency_seconds": rule_latency}}}
    for key, mode in (("text", "llm-text"), ("audio", "llm-audio")):
        folder = strategy_dirs[key]
        # This JSON contains the exact shared textual payload, but never audio bytes or API credentials.
        (folder / "request.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if not run_models:
            strategies[key] = {"status": "prepared_not_submitted", "choreography": baseline.model_dump(mode="json"),
                               "stats": _strategy_stats(baseline),
                               "metadata": {"latency_seconds": None, "usage_cost": {"estimated_cost_usd": None}}}
            continue
        call_start = time.perf_counter()
        raw, metadata = None, {}
        try:
            from .gemini_client import refine_with_gemini
            raw, metadata = refine_with_gemini(payload, mode=mode, audio_path=audio_path,
                                               model=model, max_output_tokens=max_output_tokens, provider=provider)
            latency = time.perf_counter() - call_start
            metadata["latency_seconds"] = latency
            metadata["usage_cost"] = _usage_and_cost(metadata.get("usage"))
            (folder / "response.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
            result = apply_refinement(raw, analysis, library, baseline, mapping)
            (folder / "choreography.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
            write_summary(result, folder / "summary.txt")
            (folder / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            strategies[key] = {"status": "completed", "choreography": result.model_dump(mode="json"),
                               "stats": _strategy_stats(result), "metadata": metadata}
        except Exception as exc:
            latency = time.perf_counter() - call_start
            metadata.setdefault("latency_seconds", latency)
            metadata.setdefault("usage_cost", _usage_and_cost(metadata.get("usage")))
            if metadata:
                (folder / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            detail = str(exc)
            for secret in (os.getenv("GEMINI_API_KEY"), os.getenv("FAL_KEY")):
                if secret:
                    detail = detail.replace(secret, "[redacted]")
            status = "rejected" if raw is not None else "failed"
            error = {"status": status, "error": detail, "automatic_retry": False}
            (folder / "error.json").write_text(json.dumps(error, ensure_ascii=False, indent=2), encoding="utf-8")
            strategies[key] = {"status": status, "choreography": baseline.model_dump(mode="json"),
                               "stats": _strategy_stats(baseline),
                               "metadata": metadata, "error": detail}
    manifest = {"song_slug": analysis.song.slug, "status": "models_submitted" if run_models else "dry_run_prepared",
                "provider": provider,
                "audio_duration_s": audio_info["duration_s"], "audio_sha256": audio_info["sha256"],
                "analysis_sha256": _sha256(analysis_path), "moves_sha256": _sha256(library_path),
                "seed": seed, "difficulty": difficulty,
                "model": model or (os.getenv("FAL_GEMINI_MODEL", "google/gemini-3.8-flash") if provider == "fal" else os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")),
                "max_phrases": max_phrases, "same_baseline_for_both_gemini_modes": True,
                "baseline_sha256": hashlib.sha256(baseline.model_dump_json().encode()).hexdigest(),
                "strategies": {key: {"status": val["status"], "metadata": val.get("metadata"), "error": val.get("error")}
                               for key, val in strategies.items()}}
    (run_dir / "run.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "comparison_data.json").write_text(json.dumps(strategies, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_report(run_dir, strategies, manifest)
    return run_dir
