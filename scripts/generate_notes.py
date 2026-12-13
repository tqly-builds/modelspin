"""One batched LLM call that writes a 1-2 sentence takeaway per model."""
import json
import re
import sys

from config import OPENROUTER_BASE
from net import request_json

PROMPT = """You write one-line takeaways for an AI model comparison table.

For EACH model in the JSON below, write 1-2 sentences (max 220 characters) using ONLY
the numbers provided: star ratings per category (0-5, relative to the best model in
this roster, for "medium" and "high" reasoning effort), pricing in USD per million
tokens, throughput, time-to-first-token and context length. Call out standout
categories, notable weaknesses or trade-offs, and price-to-performance. Do not use
outside knowledge, do not invent benchmarks, and do not mention "partial" flags.

Reply with a single JSON object mapping each model id to its takeaway string, and
nothing else.

MODELS:
{models}"""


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


def generate_notes(models, api_key, model_name):
    """Return {model_id: takeaway}. Raises on transport or parse failure."""
    payload = json.dumps([_summary(m) for m in models], indent=1)
    body = {
        "model": model_name,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "max_tokens": 4000,
        "messages": [{"role": "user", "content": PROMPT.replace("{models}", payload)}],
    }
    reply = request_json(f"{OPENROUTER_BASE}/chat/completions",
                         {"Authorization": f"Bearer {api_key}"}, body, timeout=180)
    text = reply["choices"][0]["message"]["content"]
    notes = parse_reply(text)
    missing = [m["id"] for m in models if m["id"] not in notes]
    if missing:
        print(f"  notes missing for: {', '.join(missing)}", file=sys.stderr)
    return notes
