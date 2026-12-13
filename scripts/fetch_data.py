"""Fetch OpenRouter + Artificial Analysis data and build the active roster."""
import re
import sys
import urllib.error
import urllib.parse

from config import (AA_MODELS_URLS, EXCLUDE_PATTERNS, MAX_PER_PROVIDER, OPENROUTER_BASE,
                    PROVIDERS, ROSTER_WINDOW_DAYS)
from net import request_json

# Tokens that describe a reasoning-effort variant rather than the model itself.
VARIANT_TOKENS = {"high", "xhigh", "medium", "low", "minimal", "thinking", "reasoning", "non"}


# ---------------------------------------------------------------- fetching

def fetch_openrouter_models(api_key=None):
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    return request_json(f"{OPENROUTER_BASE}/models", headers)["data"]


SPEED_FIELDS = {
    # top-level field: substring identifying it inside performance_v3
    "median_output_tokens_per_second": "output_tokens_per_second",
    "median_time_to_first_token_seconds": "time_to_first_token",
}


def _collect(node, needle, found):
    """Numbers under keys containing `needle` (skipping 'answer' token variants)."""
    if isinstance(node, dict):
        for k, v in node.items():
            if needle in k and "answer" not in k and isinstance(v, (int, float)) and not isinstance(v, bool):
                found.append(v)
            else:
                _collect(v, needle, found)
    elif isinstance(node, list):
        for v in node:
            _collect(v, needle, found)
    return found


def flatten_aa(record):
    """Lift speed fields from `performance_v3` to the top level, where scoring reads them.

    Since 2026-12-10 AA serves speed only in performance_v3; the old
    `performance` fields are always null and are ignored. Takes the median of
    matching values, in case performance_v3 nests per-provider figures.
    """
    flat = dict(record)
    for field, needle in SPEED_FIELDS.items():
        values = sorted(_collect(record.get("performance_v3") or {}, needle, []))
        flat[field] = values[len(values) // 2] if values else None
    return flat


def fetch_aa_pages(url, api_key, max_pages=20):
    """Return (models, meta). The free tier allows 100 requests a day; one run uses ~5."""
    models, meta = [], {}
    for page in range(1, max_pages + 1):
        body = request_json(f"{url}?page={page}", {"x-api-key": api_key})
        if page == 1:
            meta = {"tier": body.get("tier"),
                    "intelligence_index_version": body.get("intelligence_index_version")}
        models += body.get("data", [])
        if not (body.get("pagination") or {}).get("has_more"):
            break
    return models, meta


def fetch_aa_models(api_key):
    for url in AA_MODELS_URLS:
        try:
            models, meta = fetch_aa_pages(url, api_key)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and url != AA_MODELS_URLS[-1]:
                print(f"  {url} refused ({e.code}); trying the next AA endpoint", file=sys.stderr)
                continue
            raise
        print(f"Artificial Analysis: {len(models)} models from {url} "
              f"(tier {meta.get('tier')}, Intelligence Index v{meta.get('intelligence_index_version')})")
        return [flatten_aa(m) for m in models], meta
    return [], {}


def fetch_uptime(model_id, api_key=None):
    """Best uptime (0-100) across a model's OpenRouter endpoints, or None."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    url = f"{OPENROUTER_BASE}/models/{urllib.parse.quote(model_id)}/endpoints"
    try:
        endpoints = request_json(url, headers, retries=2)["data"].get("endpoints", [])
    except Exception as e:  # uptime is optional; a missing value marks the row partial
        print(f"  uptime unavailable for {model_id}: {e}", file=sys.stderr)
        return None
    values = [ep.get("uptime_last_30m") for ep in endpoints if ep.get("uptime_last_30m") is not None]
    if not values:
        return None
    best = max(values)
    return best * 100 if best <= 1 else best  # accept 0-1 fractions as well as percentages


# ---------------------------------------------------------------- filtering

def provider_for(model_id):
    for prefix, name in PROVIDERS.items():
        if model_id.startswith(prefix):
            return name
    return None


def is_text_model(model):
    outputs = (model.get("architecture") or {}).get("output_modalities") or ["text"]
    return outputs == ["text"]


def is_excluded(model_id):
    lowered = model_id.lower()
    return any(p in lowered for p in EXCLUDE_PATTERNS)


def filter_openrouter(models):
    return [m for m in models
            if provider_for(m["id"]) and is_text_model(m) and not is_excluded(m["id"])]


# ---------------------------------------------------------------- matching

def tokenize(text):
    """'claude-sonnet-4.5' and 'claude-4-5-sonnet' both -> {claude, sonnet, 4, 5}."""
    text = text.lower()
    text = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", text)
    tokens = re.split(r"[^a-z0-9]+", text)
    return [t for t in tokens if t and not (t.isdigit() and len(t) >= 6)]  # drop date stamps


def base_key(slug):
    """Order-insensitive model key that keeps repeated tokens.

    A sorted tuple, not a set: as a set, "claude-opus-5.5" and "claude-opus-5"
    both reduced to {claude, opus, 5} and collided.
    """
    return tuple(sorted(t for t in tokenize(slug) if t not in VARIANT_TOKENS))


def aa_variant(aa):
    """Classify an AA entry: 'high', 'medium', 'base', or None (skip low/minimal)."""
    tokens = set(tokenize(f"{aa.get('slug', '')} {aa.get('name', '')}"))
    if tokens & {"low", "minimal"}:
        return None
    if "medium" in tokens:
        return "medium"
    if "non" in tokens:
        return "base"
    if tokens & {"high", "xhigh", "thinking", "reasoning"}:
        return "high"
    return "base"


# Preferred AA variant per tier, best first.
TIER_PREFERENCE = {"high": ["high", "base", "medium"], "medium": ["medium", "base", "high"]}


def has_scores(aa):
    return any(isinstance(v, (int, float)) for v in (aa.get("evaluations") or {}).values())


def group_aa(aa_models):
    groups = {}
    for aa in aa_models:
        if not has_scores(aa):  # listed but not yet benchmarked: treat as unmatched
            continue
        variant = aa_variant(aa)
        if variant is None:
            continue
        slot = groups.setdefault(base_key(aa.get("slug") or aa.get("name", "")), {})
        # 'high' beats 'xhigh'; keep the first entry otherwise.
        is_xhigh = "xhigh" in tokenize(aa.get("slug", ""))
        if variant not in slot or (variant == "high" and slot[variant][1] and not is_xhigh):
            slot[variant] = (aa, is_xhigh)
    return {k: {v: e for v, (e, _) in slot.items()} for k, slot in groups.items()}


def resolve_tiers(variants):
    """Return ({tier: aa_entry}, {tier: variant_used})."""
    chosen, sources = {}, {}
    for tier, prefs in TIER_PREFERENCE.items():
        for v in prefs:
            if v in variants:
                chosen[tier], sources[tier] = variants[v], v
                break
    return chosen, sources


def match_models(or_models, aa_models, aliases=None):
    """Attach AA entries to OpenRouter models. aliases: {openrouter_id: aa_slug}."""
    aliases = aliases or {}
    groups = group_aa(aa_models)
    by_slug = {aa.get("slug"): aa for aa in aa_models}
    matched = []
    for m in or_models:
        if m["id"] in aliases:
            target = by_slug.get(aliases[m["id"]])
            key = base_key(target["slug"]) if target else None
        else:
            key = base_key(m["id"].split("/", 1)[1])
        variants = groups.get(key)
        if not variants:
            continue
        aa_by_tier, sources = resolve_tiers(variants)
        matched.append({"or": m, "group": key, "aa": aa_by_tier, "tier_sources": sources})
    return matched


def intelligence(item):
    """Intelligence Index of the model's best tier, or None."""
    values = [((aa or {}).get("evaluations") or {}).get("artificial_analysis_intelligence_index")
              for aa in item["aa"].values()]
    values = [v for v in values if isinstance(v, (int, float))]
    return max(values) if values else None


def family_key(model_id):
    """Model family without version numbers: claude-fable-5.2 and claude-fable-5.1 -> (claude, fable)."""
    return tuple(t for t in base_key(model_id.split("/", 1)[-1]) if not t.isdigit())


def select_roster(matched, per_provider=MAX_PER_PROVIDER, window_days=ROSTER_WINDOW_DAYS):
    """Top N per provider by Intelligence Index, among recent releases.

    Recent = released within `window_days` of the newest model in the feed
    (anchored to the data, not the clock, so fixtures stay stable). One entry
    per AA model: the newest OpenRouter id wins. When a provider has more
    candidates than slots, older versions of a family are dropped in favour
    of the newest (Fable 5.1 gives way to Fable 5.2); with spare slots they
    stay. Models without an Intelligence Index rank last; ties go to the
    newer release.
    Returns (roster, skipped) where skipped = {openrouter_id: reason}.
    """
    created = lambda i: i["or"].get("created") or 0  # noqa: E731
    newest = max((created(i) for i in matched), default=0)
    cutoff = newest - window_days * 86400
    ranked = sorted(matched, key=lambda i: (intelligence(i) is not None, intelligence(i) or 0, created(i)),
                    reverse=True)
    skipped, seen_groups, by_provider = {}, set(), {}
    for item in ranked:
        model_id = item["or"]["id"]
        if created(item) < cutoff:
            skipped[model_id] = "older than window"
        elif item["group"] in seen_groups:
            skipped[model_id] = "duplicate of a listed model"
        else:
            seen_groups.add(item["group"])
            by_provider.setdefault(provider_for(model_id), []).append(item)

    roster = []
    for provider, items in by_provider.items():
        if len(items) > per_provider:
            latest = {}
            for item in items:
                fam = family_key(item["or"]["id"])
                if fam not in latest or created(item) > created(latest[fam]):
                    latest[fam] = item
            kept = []
            for item in items:
                newer = latest[family_key(item["or"]["id"])]
                if newer is not item:
                    skipped[item["or"]["id"]] = f"superseded by {newer['or']['id']}"
                else:
                    kept.append(item)
            items = kept
        for rank, item in enumerate(items):  # already in score order
            if rank < per_provider:
                roster.append(item)
            else:
                skipped[item["or"]["id"]] = f"below top {per_provider} for {provider}"
    return sorted(roster, key=lambda i: (intelligence(i) is not None, intelligence(i) or 0, created(i)),
                  reverse=True), skipped


def closest_aa(model_id, aa_models, n=2):
    """AA slugs sharing the most name tokens with an OpenRouter id, for diagnosing misses."""
    tokens = set(base_key(model_id.split("/", 1)[-1]))
    scored = sorted(((len(tokens & set(base_key(a["slug"]))), a["slug"]) for a in aa_models
                     if a.get("slug") and has_scores(a)), reverse=True)
    return [slug for overlap, slug in scored[:n] if overlap >= 2]
