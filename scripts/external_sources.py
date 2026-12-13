"""Optional free structured benchmark adapters (LiveBench + Vectara HHEM).

Both sources soft-fail to empty dicts on network/parse errors so a third-party
outage never blocks the monthly OpenRouter + Artificial Analysis pipeline.
"""
import csv
import io
import re
import sys

from config import LIVEBENCH_CONTENTS_URL, LIVEBENCH_RAW_BASE, VECTARA_README_URL
from fetch_data import aa_variant, base_key, resolve_tiers, tokenize
from net import request_json, request_text

_ISO_DATE_RE = re.compile(r"(?:^|[-_\s])20\d{2}[-_]\d{2}[-_]\d{2}(?=$|[-_\s])")


def _snake(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


# Run-config noise in leaderboard names: "-high-effort", "-thinking-auto",
# "-64k" thinking budgets, and a trailing MMDD snapshot like "-1017".
_NOISE_RE = re.compile(r"(?:^|[-_\s])(?:effort|auto|\d+k)(?=$|[-_\s])|[-_]\d{4}$")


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

def attach_external_scores(records, livebench=None, vectara=None):
    """Attach LiveBench (tiered) and Vectara (flat) metrics onto roster records."""
    livebench = livebench or {}
    vectara = vectara or {}
    lb_hits, vec_hits = 0, 0

    for record in records:
        key = _model_key(record["id"])
        lb_variants = livebench.get(key)
        if lb_variants:
            resolved, _ = resolve_tiers(lb_variants)
            record["livebench"] = resolved
            lb_hits += 1
        else:
            record["livebench"] = {}

        vec_entry = vectara.get(key)
        if vec_entry:
            record["vectara"] = vec_entry
            vec_hits += 1
        else:
            record["vectara"] = {}

    return lb_hits, vec_hits
