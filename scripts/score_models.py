"""Deterministic 0-5 star scoring, relative to the active roster."""
import math
import re

from config import CATEGORIES, MIN_METRIC_COVERAGE, TIERS


def _norm_key(key):
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _apply(value, transform):
    if value is None:
        return None
    if transform == "one_minus":
        return 100 - value if value > 1 else 1 - value
    return value


def lookup(source_dict, aliases):
    """Find a value by alias: exact normalized match first, then prefix match."""
    if not source_dict:
        return None
    normalized = {_norm_key(k): v for k, v in source_dict.items() if isinstance(v, (int, float))}
    specs = [a if isinstance(a, dict) else {"key": a} for a in aliases]
    for spec in specs:
        hit = normalized.get(_norm_key(spec["key"]))
        if hit is not None:
            return _apply(hit, spec.get("transform"))
    for spec in specs:
        prefix = _norm_key(spec["key"])
        for key in sorted(normalized):
            if key.startswith(prefix):
                return _apply(normalized[key], spec.get("transform"))
    return None


def metric_value(metric, record, tier):
    source = metric["source"]
    if source == "aa_eval":
        aa = record["aa"].get(tier) or {}
        return lookup(aa.get("evaluations"), metric["aliases"])
    if source == "aa":
        aa = record["aa"].get(tier) or {}
        return lookup(aa, metric["aliases"])
    if source == "livebench":
        lb = (record.get("livebench") or {}).get(tier) or {}
        return lookup(lb, metric["aliases"])
    if source in ("vectara", "epoch", "orbench"):  # flat: same value at both tiers
        return lookup(record.get(source), metric["aliases"])
    return lookup(record, metric["aliases"])


def normalize(values, inverse=False, floor=None):
    """{model: value} -> {model: 0..1}, relative to the best value present.

    floor: for metrics that cluster near a ceiling (uptime 97-100%), measure
    the distance above the floor instead, so 99% vs 100% isn't 4.95 vs 5.0.
    """
    if floor is not None:
        above = {k: max(0.0, v - floor) for k, v in values.items() if v is not None}
        best = max(above.values(), default=0)
        if best <= 0 or len(set(above.values())) == 1:
            return {}  # no spread: the metric can't tell models apart, so drop it
        return {k: v / best for k, v in above.items()}
    present = {k: v for k, v in values.items() if v is not None and v > 0}
    if not present:
        return {}
    if inverse:
        best = min(present.values())
        return {k: best / v for k, v in present.items()}
    best = max(present.values())
    return {k: v / best for k, v in present.items()}


def score_roster(records, categories=CATEGORIES, min_coverage=MIN_METRIC_COVERAGE):
    """records: [{"id", "aa": {tier: aa_entry}, <openrouter/external fields>}].

    Returns (scores, coverage):
      scores[model_id][tier][category] = {"stars": float|None, "partial": bool,
                                          "missing_metrics": [labels]  (only when partial)}
      coverage[category] = {"used": [labels], "missing": [labels],
                            "sparse": {label: models_with_data}}
    A metric fewer than `min_coverage` of the roster reports is dropped from
    the category (listed in "missing", and in "sparse" if anyone had it); a
    metric some models lack marks those models partial.
    """
    min_count = max(1, math.ceil(min_coverage * len(records)))
    scores = {r["id"]: {t: {} for t in TIERS} for r in records}
    coverage = {c: {"used": set(), "missing": set(), "sparse": {}} for c in categories}

    for tier in TIERS:
        for cat_key, cat in categories.items():
            normalized = []  # [(label, {model: 0..1})]
            for metric in cat["metrics"]:
                raw = {r["id"]: metric_value(metric, r, tier) for r in records}
                norm = normalize(raw, metric.get("inverse", False), metric.get("floor"))
                if norm and len(norm) >= min_count:
                    normalized.append((metric["label"], norm))
                    coverage[cat_key]["used"].add(metric["label"])
                elif norm:
                    sparse = coverage[cat_key]["sparse"]
                    sparse[metric["label"]] = max(sparse.get(metric["label"], 0), len(norm))
            averages, missing = {}, {}
            for r in records:
                vals = [n[r["id"]] for _, n in normalized if r["id"] in n]
                missing[r["id"]] = [label for label, n in normalized if r["id"] not in n]
                if vals:
                    averages[r["id"]] = sum(vals) / len(vals)
            leader = max(averages.values(), default=0)
            for r in records:
                avg = averages.get(r["id"])
                stars = round(5.0 * avg / leader, 1) if avg is not None and leader > 0 else None
                cell = {"stars": stars, "partial": bool(missing[r["id"]])}
                if missing[r["id"]]:
                    cell["missing_metrics"] = missing[r["id"]]
                scores[r["id"]][tier][cat_key] = cell

    for cat_key, cat in categories.items():
        labels = [m["label"] for m in cat["metrics"]]
        used = coverage[cat_key]["used"]
        coverage[cat_key] = {"used": [l for l in labels if l in used],
                             "missing": [l for l in labels if l not in used],
                             "sparse": {l: n for l, n in coverage[cat_key]["sparse"].items() if l not in used}}
    return scores, coverage
