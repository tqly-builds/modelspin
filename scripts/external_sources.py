"""Optional free benchmark adapters: LiveBench, Vectara HHEM, Epoch AI, OpenRouter Benchmarks.

Both sources soft-fail to empty dicts on network/parse errors so a third-party
outage never blocks the monthly OpenRouter + Artificial Analysis pipeline.
"""
import csv
import io
import re
import sys

from config import (EPOCH_BENCHMARKS_URL, EPOCH_ECI_URL, LIVEBENCH_CONTENTS_URL, LIVEBENCH_RAW_BASE,
                    OPENROUTER_BASE, VECTARA_README_URL)
from fetch_data import aa_variant, base_key, resolve_tiers, tokenize
from net import request_json, request_text

_ISO_DATE_RE = re.compile(r"(?:^|[-_\s])20\d{2}[-_]\d{2}[-_]\d{2}(?=$|[-_\s])")


def _snake(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


# Run-config noise in leaderboard names: "-high-effort", "-thinking-auto",
# "-64k" thinking budgets, and a trailing MMDD snapshot like "-1017".
_NOISE_RE = re.compile(r"(?:^|[-_\s])(?:effort|auto|\d+k)(?=$|[-_\s])|[-_\s]\d{4}$")


def _model_key(raw_name):
    """Normalize a model name to base_key, stripping provider prefix, dates and run-config noise."""
    name = raw_name.split("/", 1)[-1].split(":", 1)[0].lower()
    name = _ISO_DATE_RE.sub("", name)
    name = _NOISE_RE.sub("", name)
    return base_key(name)


def _parse_float(value):
    if value is None:
        return None
    cleaned = str(value).strip().rstrip("%").strip()
    if not cleaned or cleaned in ("-", "—", "N/A", "nan", "NaN"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


# ---------------------------------------------------------------- LiveBench

def parse_livebench(csv_text, categories_map):
    """Parse a LiveBench table CSV + categories JSON into {base_key: {variant: {cat: score}}}."""
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        return {}
    model_col = "model" if "model" in reader.fieldnames else reader.fieldnames[0]
    cat_tasks = {_snake(cat): tasks for cat, tasks in (categories_map or {}).items()
                 if isinstance(tasks, list) and tasks}

    groups = {}
    for row in reader:
        raw_name = (row.get(model_col) or "").strip()
        if not raw_name:
            continue
        variant = aa_variant({"slug": raw_name, "name": raw_name})
        if variant is None:
            continue

        scores = {}
        for cat_key, tasks in cat_tasks.items():
            vals = [_parse_float(row.get(t)) for t in tasks]
            vals = [v for v in vals if v is not None]
            if vals:
                scores[cat_key] = round(sum(vals) / len(vals), 4)
        if not scores:
            continue

        key = _model_key(raw_name)
        slot = groups.setdefault(key, {})
        is_xhigh = "xhigh" in tokenize(raw_name)
        if variant not in slot or (variant == "high" and slot[variant][1] and not is_xhigh):
            slot[variant] = (scores, is_xhigh)

    return {k: {v: sc for v, (sc, _) in slot.items()} for k, slot in groups.items()}


def fetch_livebench():
    """Fetch the latest LiveBench CSV + categories JSON from livebench.github.io."""
    try:
        entries = request_json(LIVEBENCH_CONTENTS_URL, retries=2, timeout=30)
        names = {item.get("name", "") for item in entries if isinstance(item, dict)}
        dates = sorted(
            m.group(1) for n in names
            if (m := re.fullmatch(r"table_(\d{4}_\d{2}_\d{2})\.csv", n))
            and f"categories_{m.group(1)}.json" in names
        )
        if not dates:
            print("  LiveBench: no matching table/categories release found", file=sys.stderr)
            return {}, {}
        latest = dates[-1]
        csv_text = request_text(f"{LIVEBENCH_RAW_BASE}/table_{latest}.csv", retries=2, timeout=45)
        categories_map = request_json(f"{LIVEBENCH_RAW_BASE}/categories_{latest}.json", retries=2, timeout=30)
        parsed = parse_livebench(csv_text, categories_map)
        print(f"LiveBench: {len(parsed)} models from release {latest}")
        return parsed, {"release": latest, "url": "https://livebench.ai"}
    except Exception as e:
        print(f"  LiveBench unavailable (continuing without it): {e}", file=sys.stderr)
        return {}, {}


# ---------------------------------------------------------------- Vectara HHEM

def parse_vectara_readme(md_text):
    """Parse Vectara's README markdown leaderboard table into {base_key: metrics}."""
    results = {}
    in_table = False
    headers = []

    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if not line.startswith("|") or not line.endswith("|"):
            if in_table:
                break
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not headers:
            lowered = [c.lower() for c in cells]
            if any("model" in c for c in lowered) and any("hallucination" in c for c in lowered):
                headers = [_snake(c) for c in cells]
                in_table = True
            continue
        # Skip markdown separator row (| --- | --- |)
        if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells if c):
            continue
        if len(cells) < 3:
            continue

        row = dict(zip(headers, cells))
        model_raw = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", row.get("model", "")).strip(" `*_")
        if not model_raw:
            continue

        hallucination = _parse_float(row.get("hallucination_rate"))
        consistency = _parse_float(row.get("factual_consistency_rate"))
        answer_rate = _parse_float(row.get("answer_rate"))
        if consistency is None and hallucination is not None:
            consistency = round(100.0 - hallucination, 4)
        if consistency is None:
            continue

        key = _model_key(model_raw)
        # Vectara sorts best-first; keep the highest-ranked match per base model.
        if key not in results:
            entry = {"factual_consistency_rate": consistency}
            if hallucination is not None:
                entry["hallucination_rate"] = hallucination
            if answer_rate is not None:
                entry["answer_rate"] = answer_rate
            results[key] = entry

    return results


def fetch_vectara():
    """Fetch Vectara's Hallucination Leaderboard README table."""
    try:
        md_text = request_text(VECTARA_README_URL, retries=2, timeout=30)
        parsed = parse_vectara_readme(md_text)
        print(f"Vectara HHEM: {len(parsed)} models parsed")
        return parsed, {"url": "https://github.com/vectara/hallucination-leaderboard"}
    except Exception as e:
        print(f"  Vectara HHEM unavailable (continuing without it): {e}", file=sys.stderr)
        return {}, {}


# ---------------------------------------------------------------- attachment

TIERED_SOURCES = {"livebench"}          # {key: {variant: scores}} resolved per tier
FLAT_SOURCES = {"vectara", "epoch"}       # {key: scores}, same at both tiers
SLUG_SOURCES = {"orbench"}                # {openrouter permaslug: scores}


def attach_external_scores(records, externals):
    """Attach each external source's scores onto roster records as record[name].

    externals: {name: data}. Returns {name: models matched}.
    """
    hits = {}
    for name, data in externals.items():
        data = data or {}
        hits[name] = 0
        for record in records:
            if name in SLUG_SOURCES:
                entry = match_permaslug(record, data)
            else:
                entry = data.get(_model_key(record["id"]))
                if entry and name in TIERED_SOURCES:
                    entry, _ = resolve_tiers(entry)
            record[name] = entry or {}
            hits[name] += bool(entry)
    return hits


# ---------------------------------------------------------------- Epoch AI

def _pick(headers, candidates, contains=None, exclude=()):
    """First header whose snake_case form is in `candidates`, else one containing `contains`."""
    snake = {_snake(h): h for h in headers}
    for c in candidates:
        if c in snake:
            return snake[c]
    if contains:
        for s, h in snake.items():
            if contains in s and not any(x in s for x in exclude):
                return h
    return None


# "model" first: Epoch's ECI file matched by its "Model" column, and the
# benchmark file has both "Model" and "model_version" (an API-style id).
_MODEL_COLS = ("model", "model_name", "display_name", "model_version", "name", "model_id")


def parse_epoch_eci(csv_text):
    """Epoch's eci_scores.csv -> {base_key: {"eci": score}}. Column names are matched loosely."""
    reader = csv.DictReader(io.StringIO(csv_text))
    headers = reader.fieldnames or []
    print(f"  Epoch ECI columns: {headers}")
    model_col = _pick(headers, _MODEL_COLS)
    eci_col = _pick(headers, ("eci", "eci_score", "general", "capabilities_index", "score"),
                    contains="eci", exclude=("low", "high", "lower", "upper", "_ci", "std", "date"))
    if not model_col or not eci_col:
        print("  Epoch ECI: could not find model/score columns", file=sys.stderr)
        return {}
    out = {}
    for row in reader:
        name, value = (row.get(model_col) or "").strip(), _parse_float(row.get(eci_col))
        if name and value is not None:
            out.setdefault(_model_key(name), {"eci": value})
    return out


def parse_epoch_benchmarks(csv_text):
    """Epoch's processed per-benchmark CSV (long format) -> {base_key: {benchmark: best score}}.

    Keeps the best score per model and benchmark, since the export can hold
    several runs or settings per pair.
    """
    reader = csv.DictReader(io.StringIO(csv_text))
    headers = reader.fieldnames or []
    print(f"  Epoch benchmark columns: {headers}")
    model_col = _pick(headers, _MODEL_COLS)
    bench_col = _pick(headers, ("benchmark", "benchmark_name", "task", "dataset"), contains="bench",
                      exclude=("score", "performance", "id"))
    score_col = _pick(headers, ("performance", "score", "accuracy", "value", "mean_score", "best_score"))
    if not (model_col and bench_col and score_col):
        print("  Epoch benchmarks: could not find model/benchmark/score columns", file=sys.stderr)
        return {}
    print(f"  Epoch benchmarks: model column {model_col!r}, benchmark column {bench_col!r}, score {score_col!r}")
    out = {}
    for row in reader:
        name, bench = (row.get(model_col) or "").strip(), _snake(row.get(bench_col) or "")
        value = _parse_float(row.get(score_col))
        if name and bench and value is not None:
            scores = out.setdefault(_model_key(name), {})
            scores[bench] = max(value, scores.get(bench, value))
    return out


def fetch_epoch():
    """Epoch's general ECI plus per-benchmark results (CC BY 4.0)."""
    try:
        eci = parse_epoch_eci(request_text(EPOCH_ECI_URL, retries=2, timeout=60))
    except Exception as e:
        print(f"  Epoch ECI unavailable (continuing without it): {e}", file=sys.stderr)
        eci = {}
    try:
        benches = parse_epoch_benchmarks(request_text(EPOCH_BENCHMARKS_URL, retries=2, timeout=90))
    except Exception as e:
        print(f"  Epoch benchmarks unavailable (continuing without them): {e}", file=sys.stderr)
        benches = {}
    names = sorted({b for v in benches.values() for b in v})
    print(f"  Epoch benchmark names: {', '.join(names[:60])}{' …' if len(names) > 60 else ''}")
    merged = {k: {**benches.get(k, {}), **eci.get(k, {})} for k in set(eci) | set(benches)}
    print(f"Epoch AI: {len(eci)} models with ECI, {len(benches)} with benchmark results")
    return merged, ({"url": "https://epoch.ai/data", "license": "CC BY 4.0"} if merged else {})


# ---------------------------------------------------------------- OpenRouter Benchmarks

_PERMASLUG_DATE_RE = re.compile(r"-\d{8}$")


def _rows(body):
    """The list of result rows, wherever the response wraps it."""
    if isinstance(body, list):
        return body
    for key in ("data", "rows", "results", "benchmarks"):
        value = body.get(key) if isinstance(body, dict) else None
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            nested = _rows(value)
            if nested:
                return nested
    return []


def parse_openrouter_benchmarks(body):
    """-> {model_permaslug: {benchmark_type: score}} from OpenRouter's OWN runs only.

    The endpoint also relays Artificial Analysis and Design Arena rows; those
    are skipped (their terms are their own). Keeps the latest run per pair.
    """
    out, stamps = {}, {}
    for row in _rows(body):
        if not isinstance(row, dict) or row.get("source", "openrouter") != "openrouter":
            continue
        slug, bench = row.get("model_permaslug") or row.get("model"), row.get("benchmark_type")
        score = next((row[k] for k in ("accuracy", "primary_score", "score")
                      if isinstance(row.get(k), (int, float))), None)
        if not slug or not bench or score is None:
            continue
        stamp = row.get("last_run_timestamp") or ""
        if stamp >= stamps.get((slug, bench), ""):
            stamps[(slug, bench)] = stamp
            out.setdefault(slug, {})[_snake(bench)] = score
    return out


def fetch_openrouter_benchmarks(api_key):
    """OpenRouter's own benchmark runs (GPQA Diamond, tau-bench, HLE/BrowseComp with search)."""
    try:
        body = request_json(f"{OPENROUTER_BASE}/benchmarks?source=openrouter",
                            {"Authorization": f"Bearer {api_key}"} if api_key else {}, retries=2)
        parsed = parse_openrouter_benchmarks(body)
        types = sorted({b for v in parsed.values() for b in v})
        print(f"OpenRouter Benchmarks: {len(parsed)} models; benchmarks: {', '.join(types) or '(none)'}")
        citation = ((body.get("meta") or {}).get("citation") if isinstance(body, dict) else None)
        meta = {"url": "https://openrouter.ai/benchmarks", "citation": citation or "OpenRouter Benchmarks"}
        return parsed, (meta if parsed else {})
    except Exception as e:
        print(f"  OpenRouter Benchmarks unavailable (continuing without it): {e}", file=sys.stderr)
        return {}, {}


def match_permaslug(record, by_slug):
    """OpenRouter's own results key on dated permaslugs (anthropic/claude-x-20260928)."""
    canonical = record.get("canonical_slug")
    if canonical and canonical in by_slug:
        return by_slug[canonical]
    dated = sorted(s for s in by_slug if _PERMASLUG_DATE_RE.sub("", s) == record["id"])
    return by_slug[dated[-1]] if dated else None
