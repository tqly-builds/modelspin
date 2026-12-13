"""Fetch -> filter -> score -> annotate -> write public/data/latest.json.

Usage:
  python scripts/run_pipeline.py                    # live APIs (needs env keys)
  python scripts/run_pipeline.py --fixtures scripts/fixtures --skip-notes
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import CATEGORIES, MIN_MODELS, NOTES_MODEL_DEFAULT, ROSTER_WINDOW_DAYS, TIERS  # noqa: E402
from external_sources import (attach_external_scores, fetch_epoch, fetch_livebench,  # noqa: E402
                              fetch_openrouter_benchmarks, fetch_vectara, parse_epoch_benchmarks,
                              parse_epoch_eci, parse_livebench, parse_openrouter_benchmarks,
                              parse_vectara_readme)
from fetch_data import (fetch_aa_models, flatten_aa, fetch_openrouter_models, fetch_uptime,  # noqa: E402
                        filter_openrouter, has_scores, match_models, provider_for, select_roster,
                        closest_aa)
from generate_notes import generate_notes, suggest_aliases  # noqa: E402
from score_models import score_roster  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "public" / "data" / "latest.json"
ALIASES_FILE = Path(__file__).resolve().parent / "aliases.json"


def per_million(value):
    try:
        return round(float(value) * 1_000_000, 4)
    except (TypeError, ValueError):
        return None


def display_name(or_model):
    name = or_model.get("name") or or_model["id"]
    return name.split(": ", 1)[1] if ": " in name else name


def blended(pricing):
    """Industry-standard 3:1 input:output blend, used for sorting by price."""
    i, o = pricing.get("input_per_m"), pricing.get("output_per_m")
    return round((3 * i + o) / 4, 4) if i is not None and o is not None else None


def validate(output, min_models):
    """Return a list of problems; an empty list means the snapshot is safe to publish."""
    problems = []
    models = output.get("models", [])
    if len(models) < min_models:
        problems.append(f"only {len(models)} models (minimum {min_models})")

    def walk(value, path):
        if isinstance(value, float) and not math.isfinite(value):
            problems.append(f"non-finite number at {path}")
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{path}.{k}")
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, f"{path}[{i}]")

    walk(output, "$")
    for m in models:
        for field in ("id", "provider", "name", "tiers"):
            if not m.get(field):
                problems.append(f"{m.get('id', '?')}: missing {field}")
        for tier in TIERS:
            cells = m.get("tiers", {}).get(tier, {})
            if set(cells) != set(output["categories"]):
                problems.append(f"{m.get('id')}: tier {tier} has categories {sorted(cells)}")
            elif all(c["stars"] is None for c in cells.values()):
                problems.append(f"{m.get('id')}: tier {tier} has no scores at all")
    return problems


def load_inputs(args):
    if args.fixtures:
        fx = Path(args.fixtures)
        or_models = json.loads((fx / "openrouter_models.json").read_text())["data"]
        aa_body = json.loads((fx / "aa_models.json").read_text())
        aa_models = aa_body["data"]
        aa_meta = {"tier": aa_body.get("tier"),
                   "intelligence_index_version": aa_body.get("intelligence_index_version")}
        uptime = json.loads((fx / "uptime.json").read_text()) if (fx / "uptime.json").exists() else {}

        externals = {"livebench": ({}, {}), "vectara": ({}, {}), "epoch": ({}, {}), "orbench": ({}, {})}
        lb_csv, lb_cats = fx / "livebench_table.csv", fx / "livebench_categories.json"
        if lb_csv.exists() and lb_cats.exists():
            externals["livebench"] = (parse_livebench(lb_csv.read_text(), json.loads(lb_cats.read_text())),
                                      {"release": "fixture", "url": "https://livebench.ai"})
        if (fx / "vectara_readme.md").exists():
            externals["vectara"] = (parse_vectara_readme((fx / "vectara_readme.md").read_text()),
                                    {"url": "https://github.com/vectara/hallucination-leaderboard"})
        if (fx / "epoch_eci.csv").exists():
            eci = parse_epoch_eci((fx / "epoch_eci.csv").read_text())
            benches = (parse_epoch_benchmarks((fx / "epoch_benchmarks.csv").read_text())
                       if (fx / "epoch_benchmarks.csv").exists() else {})
            externals["epoch"] = ({k: {**benches.get(k, {}), **eci.get(k, {})} for k in set(eci) | set(benches)},
                                  {"url": "https://epoch.ai/data", "license": "CC BY 4.0"})
        if (fx / "openrouter_benchmarks.json").exists():
            body = json.loads((fx / "openrouter_benchmarks.json").read_text())
            externals["orbench"] = (parse_openrouter_benchmarks(body),
                                    {"url": "https://openrouter.ai/benchmarks", "citation": "OpenRouter Benchmarks"})
        return or_models, [flatten_aa(a) for a in aa_models], aa_meta, uptime.get, externals

    or_key = os.environ.get("OPENROUTER_API_KEY")
    aa_key = os.environ.get("ARTIFICIAL_ANALYSIS_API_KEY")
    if not aa_key:
        sys.exit("ARTIFICIAL_ANALYSIS_API_KEY is not set")
    aa_models, aa_meta = fetch_aa_models(aa_key)
    # Each external source soft-fails to ({}, {}) so an outage never blocks a run.
    externals = {
        "livebench": fetch_livebench(),
        "vectara": fetch_vectara(),
        "epoch": fetch_epoch(),
        "orbench": fetch_openrouter_benchmarks(or_key),
    }
    return (fetch_openrouter_models(or_key), aa_models, aa_meta,
            lambda model_id: fetch_uptime(model_id, or_key), externals)


def build_record(item, uptime_for):
    m = item["or"]
    pricing = m.get("pricing") or {}
    speed_src = item["aa"].get("medium") or item["aa"].get("high") or {}
    return {
        "id": m["id"],
        "provider": provider_for(m["id"]),
        "name": display_name(m),
        "canonical_slug": m.get("canonical_slug"),
        "created": m.get("created"),
        "context_length": m.get("context_length"),
        "uptime": uptime_for(m["id"]),
        "pricing": {
            "input_per_m": per_million(pricing.get("prompt")),
            "output_per_m": per_million(pricing.get("completion")),
            "cache_read_per_m": per_million(pricing.get("input_cache_read")),
        },
        "speed": {
            "tok_per_s": speed_src.get("median_output_tokens_per_second"),
            "ttft_s": speed_src.get("median_time_to_first_token_seconds"),
        },
        "aa": item["aa"],
        "tier_sources": item["tier_sources"],
    }


def active_categories(coverage, categories=CATEGORIES):
    """Category keys to publish: stand-ins drop out once the category they replace has data."""
    return [key for key, cat in categories.items()
            if not (cat.get("only_if_empty") and coverage[cat["only_if_empty"]]["used"])]


def build_output(records, scores, coverage, previous, sample, aa_meta=None, extra_sources=None):
    old_notes = {m["id"]: m.get("takeaway", "") for m in (previous or {}).get("models", [])}
    published = active_categories(coverage)
    categories = {
        key: {"label": cat["label"], "answers": cat["answers"],
              "metrics": coverage[key]["used"], "metrics_unavailable": coverage[key]["missing"]}
        for key, cat in CATEGORIES.items() if key in published
    }
    models = []
    for r in records:
        models.append({
            "id": r["id"],
            "provider": r["provider"],
            "name": r["name"],
            "released_at": (datetime.fromtimestamp(r["created"], timezone.utc).date().isoformat()
                            if r.get("created") else None),
            "context_length": r["context_length"],
            "pricing": {**r["pricing"], "blended_per_m": blended(r["pricing"])},
            "speed": r["speed"],
            "takeaway": old_notes.get(r["id"], ""),
            "tier_sources": r["tier_sources"],
            # One AA entry serves both tiers: the UI tags these "Default tier".
            "single_tier": r["aa"].get("medium") is r["aa"].get("high"),
            "tiers": {tier: {k: v for k, v in cells.items() if k in published}
                      for tier, cells in scores[r["id"]].items()},
        })
    out = {"updated_at": None, "categories": categories, "models": models}
    sources = {}
    if aa_meta and aa_meta.get("intelligence_index_version"):
        # Scores are only comparable within one major index version.
        sources["artificial_analysis"] = aa_meta
    for name, meta in (extra_sources or {}).items():
        if meta:
            sources[name] = meta
    if sources:
        out["sources"] = sources
    if sample:
        out["sample"] = True
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixtures", help="read API responses from this directory instead of the network")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--skip-notes", action="store_true")
    ap.add_argument("--min-models", type=int, default=MIN_MODELS)
    args = ap.parse_args()

    out_path = Path(args.out)
    previous = json.loads(out_path.read_text()) if out_path.exists() else None
    aliases = json.loads(ALIASES_FILE.read_text()) if ALIASES_FILE.exists() else {}

    or_models, aa_models, aa_meta, uptime_for, externals = load_inputs(args)
    eval_keys = sorted({k for aa in aa_models for k, v in (aa.get("evaluations") or {}).items()
                        if v is not None})
    print(f"AA evaluation keys with data: {', '.join(eval_keys) or '(none)'}")
    if aa_models:  # field names only, to diagnose schema changes from the Actions log
        sample = aa_models[0]
        print(f"AA record fields: {', '.join(sorted(sample))}")
        nested = {k: sorted(v) for k, v in sample.items() if isinstance(v, dict) and k != "evaluations"}
        print(f"AA nested fields: {nested}")
        with_speed = sum(1 for a in aa_models if a.get("median_output_tokens_per_second") is not None)
        print(f"AA records with speed data: {with_speed}/{len(aa_models)}")
        v3 = next((a["performance_v3"] for a in aa_models if a.get("performance_v3")), None)
        if v3 is not None:
            print(f"AA performance_v3 sample: {json.dumps(v3)[:600]}")
    candidates = filter_openrouter(or_models)
    matched = match_models(candidates, aa_models, aliases)
    roster, skipped = select_roster(matched)
    print(f"OpenRouter: {len(or_models)} models, {len(candidates)} after filter, "
          f"{len(matched)} matched to AA, {len(roster)} in roster")
    unmatched = sorted({m["id"] for m in candidates} - {i["or"]["id"] for i in matched})
    by_provider = {}
    for item in roster:
        by_provider.setdefault(provider_for(item["or"]["id"]), []).append(item["or"]["id"].split("/", 1)[1])
    for provider, ids in sorted(by_provider.items()):
        print(f"  roster {provider}: {', '.join(ids)}")
    for model_id, reason in sorted(skipped.items()):
        if reason != "older than window":
            print(f"  not listed: {model_id} ({reason})")
    # Recent unmatched models are the ones worth an alias; show the nearest AA names.
    newest_created = max((m.get("created") or 0 for m in candidates), default=0)
    recent = [m for m in candidates if m["id"] in set(unmatched)
              and (m.get("created") or 0) >= newest_created - ROSTER_WINDOW_DAYS * 86400]
    print(f"  unmatched: {len(unmatched)} total, {len(recent)} released in the roster window")
    for m in sorted(recent, key=lambda m: m.get("created") or 0, reverse=True):
        near = closest_aa(m["id"], aa_models)
        print(f"    {m['id']}  nearest AA: {', '.join(near) or '(none)'}")
    if not roster:
        sys.exit("roster is empty; refusing to overwrite latest.json")

    records = [build_record(item, uptime_for) for item in roster]
    hits = attach_external_scores(records, {name: data for name, (data, _) in externals.items()})
    print("External sources matched: " + ", ".join(f"{name} {n}/{len(records)}" for name, n in hits.items()))
    for name in ("epoch", "orbench"):  # which of each source's metrics reach the roster
        counts = {}
        for r in records:
            for metric in r.get(name) or {}:
                counts[metric] = counts.get(metric, 0) + 1
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:80]
        print(f"  {name} metrics on roster: " + ", ".join(f"{m} {n}" for m, n in top))
    print("Uptime:", ", ".join(f"{r['id'].split('/')[1]}={r['uptime']}" for r in records))
    scores, coverage = score_roster(records)
    for key, cov in coverage.items():
        sparse = cov.get("sparse", {})
        absent = [m for m in cov["missing"] if m not in sparse]
        if absent:
            print(f"  {key}: no data for {', '.join(absent)}")
        if sparse:
            detail = ", ".join(f"{m} ({n}/{len(records)})" for m, n in sparse.items())
            print(f"  {key}: too few models to score: {detail}")

    extra_sources = {name: meta for name, (_, meta) in externals.items()}
    output = build_output(records, scores, coverage, previous, sample=bool(args.fixtures),
                          aa_meta=aa_meta, extra_sources=extra_sources)

    or_key = os.environ.get("OPENROUTER_API_KEY")
    # An unset repo variable reaches the workflow as "", so fall back on empty too.
    notes_model = os.environ.get("NOTES_MODEL") or NOTES_MODEL_DEFAULT
    if not args.skip_notes and or_key and unmatched:
        # Log-only: suggestions are for a human to review, never applied here.
        newest = sorted((m for m in candidates if m["id"] in set(unmatched)),
                        key=lambda m: m.get("created", 0), reverse=True)[:40]
        try:
            pairs = suggest_aliases([m["id"] for m in newest], [a for a in aa_models if has_scores(a)],
                                    or_key, notes_model)
            if pairs:
                print("Suggested aliases (review before adding to scripts/aliases.json):")
                print(json.dumps(pairs, indent=2, sort_keys=True))
            else:
                print("No alias suggestions.")
        except Exception as e:
            print(f"  alias suggestion failed: {e}", file=sys.stderr)

    if not args.skip_notes and or_key:
        try:
            notes = generate_notes(output["models"], or_key, notes_model)
            for m in output["models"]:
                m["takeaway"] = notes.get(m["id"], m["takeaway"])
        except Exception as e:  # keep last month's notes rather than fail the run
            print(f"  takeaway generation failed, keeping previous notes: {e}", file=sys.stderr)

    # Only bump the timestamp when the data actually changed.
    if previous and {**previous, "updated_at": None} == output:
        output["updated_at"] = previous["updated_at"]
        print("No changes since last run.")
    else:
        output["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    problems = validate(output, args.min_models)
    if problems:
        print("Validation failed; latest.json left untouched:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        sys.exit(1)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output, indent=2) + "\n")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
