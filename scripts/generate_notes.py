"""One batched LLM call that writes a 1-2 sentence takeaway per model."""
import json
import re
import sys

from config import OPENROUTER_BASE
from net import request_json

PROMPT = """You write one-line takeaways for an AI model comparison table.

For each requested model in the JSON below, write 1-2 sentences (max 220 characters) using ONLY
the numbers provided: star ratings per category (0-5, relative to the best model in
this roster, for "medium" and "high" reasoning effort), pricing in USD per million
tokens, throughput, time-to-first-token and context length. Call out standout
categories, notable weaknesses or trade-offs, and price-to-performance. Do not use
outside knowledge, do not invent benchmarks, and do not mention "partial" flags.

Write takeaways ONLY for these ids: {ids}
The full roster is included so comparisons ("cheapest", "fastest") are roster-wide.
Compare against the whole roster only; never refer to "these" few models or a subset.

Reply with a single JSON object mapping each of those ids to its takeaway string,
and nothing else.

MODELS:
{models}"""

BATCH_SIZE = 5  # 15 takeaways in one reply overran the output limit


def _summary(model):
    keep = ("id", "name", "provider", "context_length", "pricing", "speed", "tiers")
    return {k: model[k] for k in keep if k in model}


def parse_reply(text):
    # json_object mode is honoured by most OpenRouter providers; the regex is a
    # fallback for those that wrap the object in prose or code fences.
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("no JSON object in reply")
    data = json.loads(match.group(0))
    return {k: str(v).strip() for k, v in data.items() if isinstance(v, str) and v.strip()}


ALIAS_PROMPT = """Match OpenRouter model ids to Artificial Analysis (AA) model slugs.

For each OpenRouter id below, pick the AA slug for the SAME model (same family, size
and version; ignore date stamps and reasoning-effort suffixes like -high/-medium).
Only include a pair when you are confident. Omit ids with no clear match. Never
pair different versions (e.g. 4.5 vs 4.6) or sizes (e.g. flash vs pro).

Reply with a single JSON object mapping OpenRouter id -> AA slug, and nothing else.

OPENROUTER IDS:
{ids}

AA SLUGS (slug: name):
{slugs}"""


def _ask(prompt, api_key, model_name, max_tokens=4000):
    body = {
        "model": model_name,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    reply = request_json(f"{OPENROUTER_BASE}/chat/completions",
                         {"Authorization": f"Bearer {api_key}"}, body, timeout=180)
    return parse_reply(reply["choices"][0]["message"]["content"])


def suggest_aliases(unmatched_ids, aa_models, api_key, model_name):
    """Ask the model for {openrouter_id: aa_slug} candidates, keeping only real slugs.

    Output is for a human to review into scripts/aliases.json; it is never applied
    automatically, because a wrong pair silently attaches another model's scores.
    """
    slugs = {a["slug"]: a.get("name", "") for a in aa_models if a.get("slug")}
    prompt = (ALIAS_PROMPT.replace("{ids}", "\n".join(unmatched_ids))
              .replace("{slugs}", "\n".join(f"{s}: {n}" for s, n in sorted(slugs.items()))))
    pairs = _ask(prompt, api_key, model_name)
    return {k: v for k, v in pairs.items() if k in unmatched_ids and v in slugs}


def is_complete(text):
    """Reject takeaways cut off mid-sentence by an output limit."""
    return text.rstrip().endswith((".", "!", "?"))


def generate_notes(models, api_key, model_name):
    """Return {model_id: takeaway}. Raises if every batch fails."""
    payload = json.dumps([_summary(m) for m in models], indent=1)
    notes, errors = {}, []
    for i in range(0, len(models), BATCH_SIZE):
        ids = [m["id"] for m in models[i:i + BATCH_SIZE]]
        prompt = PROMPT.replace("{ids}", ", ".join(ids)).replace("{models}", payload)
        try:
            reply = _ask(prompt, api_key, model_name)
        except Exception as e:  # one bad batch shouldn't discard the others
            errors.append(e)
            continue
        notes.update({k: v for k, v in reply.items() if k in ids and is_complete(v)})
    if errors and not notes:
        raise errors[0]
    missing = [m["id"] for m in models if m["id"] not in notes]
    if missing:
        print(f"  notes missing for: {', '.join(missing)}", file=sys.stderr)
    return notes
