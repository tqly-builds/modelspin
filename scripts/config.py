"""Static configuration for the ranking pipeline.

Metric mapping lives here so a benchmark rename on Artificial Analysis is a
one-line change. Each metric lists aliases tried in order: an exact match on
the normalized key wins, otherwise the first key that starts with an alias.
"""

# Provider prefixes and display names. Both z-ai/ and thudm/ map to Z.ai.
PROVIDERS = {
    "openai/": "OpenAI",
    "anthropic/": "Anthropic",
    "google/": "Google",
    "meta-llama/": "Meta",
    "amazon/": "Amazon",
    "deepseek/": "DeepSeek",
    "z-ai/": "Z.ai",
    "thudm/": "Z.ai",
    "moonshotai/": "Moonshot AI",
}

# Substrings (matched case-insensitively against the OpenRouter id) that drop a model.
# Any ":variant" route (:free, :batch, :tee, :thinking, ...) is also dropped; the
# base model id is what gets ranked.
EXCLUDE_PATTERNS = ["(batch)", ":", "safeguard", "realtime", "embed", "transcribe", "-latest"]

MAX_PER_PROVIDER = 3
# Validation gate: refuse to write latest.json with fewer models than this.
MIN_MODELS = 10
TIERS = ("medium", "high")

# source: "aa_eval" -> AA evaluations dict, "aa" -> AA top-level field,
#         "openrouter" -> field on the roster record built from OpenRouter.
# inverse: lower is better (normalized as min / value).
# floor: score the distance above this value (for metrics bunched near 100%).
# An alias may be {"key": ..., "transform": "one_minus"} to flip a rate.
CATEGORIES = {
    "coding": {
        "label": "Coding",
        "answers": "Can it write, debug, and ship real repo changes?",
        "metrics": [
            {"label": "Terminal-Bench 4.1", "source": "aa_eval", "aliases": ["terminalbench", "terminal_bench"]},
            {"label": "FrontierCode-AA 2.0", "source": "aa_eval", "aliases": ["frontiercode"]},
            {"label": "Engineering Index", "source": "aa_eval",
             "aliases": ["artificial_analysis_engineering_index", "engineering_index"]},
            {"label": "Coding Index", "source": "aa_eval", "aliases": ["artificial_analysis_coding_index"]},
        ],
    },
    "agentic": {
        "label": "Agentic Execution",
        "answers": "Can it run tools reliably without breaking JSON or looping?",
        "metrics": [
            {"label": "AutomationBench-AA", "source": "aa_eval", "aliases": ["automationbench", "automation_bench"]},
            {"label": "Agentic Index", "source": "aa_eval", "aliases": ["artificial_analysis_agentic_index"]},
            {"label": "Uptime", "source": "openrouter", "aliases": ["uptime"], "floor": 95},
        ],
    },
    # TTFT is deliberately not scored: AA's TTFT includes thinking time, so
    # inverse scoring let fast non-reasoning models top Orchestration. It is
    # still shown (and sortable) in the table's TTFT column.
    "orchestration": {
        "label": "Orchestration",
        "answers": "Can it plan multi-step work, hold long state, and route fast?",
        "metrics": [
            {"label": "Intelligence Index", "source": "aa_eval", "aliases": ["artificial_analysis_intelligence_index"]},
            {"label": "Strategy & Ops Index", "source": "aa_eval",
             "aliases": ["artificial_analysis_strategy_and_ops_index", "artificial_analysis_strategy_ops_index",
                         "strategy_and_ops_index", "strategy_ops_index"]},
            {"label": "Context Length", "source": "openrouter", "aliases": ["context_length"]},
        ],
    },
    "research": {
        "label": "Research & Truth",
        "answers": "Can I trust its answers on hard, niche questions?",
        "metrics": [
            {"label": "HLE-Diamond", "source": "aa_eval", "aliases": ["hle_diamond", "hle"]},
            {"label": "Omniscience Accuracy", "source": "aa_eval", "aliases": ["omniscience_accuracy"]},
            {"label": "Non-Hallucination Rate", "source": "aa_eval",
             "aliases": ["non_hallucination_rate",
                         {"key": "omniscience_hallucination_rate", "transform": "one_minus"},
                         {"key": "hallucination_rate", "transform": "one_minus"}]},
            {"label": "GDP.pdf", "source": "aa_eval", "aliases": ["gdp_pdf", "gdppdf"]},
        ],
    },
    # Stand-in for Research & Truth on the free AA tier, which has no research
    # benchmarks but does score these domain indices. Published only while
    # "research" has no data (see only_if_empty), so a paid key swaps it back.
    "domain": {
        "label": "Domain Expertise",
        "answers": "How well does it handle expert questions in economics, finance, medicine and law?",
        "only_if_empty": "research",
        "metrics": [
            {"label": "Economics Index", "source": "aa_eval", "aliases": ["artificial_analysis_economics_index"]},
            {"label": "Finance & Accounting Index", "source": "aa_eval",
             "aliases": ["artificial_analysis_finance_and_accounting_index"]},
            {"label": "Healthcare & Medical Index", "source": "aa_eval",
             "aliases": ["artificial_analysis_healthcare_and_medical_index"]},
            {"label": "Legal Index", "source": "aa_eval", "aliases": ["artificial_analysis_legal_index"]},
        ],
    },
    "multimodal": {
        "label": "Frontend / Multimodal",
        "answers": "Can it read screenshots, PDFs, and build UI?",
        "metrics": [
            {"label": "MMMU-Pro", "source": "aa_eval", "aliases": ["mmmu_pro"]},
            {"label": "SWE-bench Multimodal", "source": "aa_eval",
             "aliases": ["swe_bench_multimodal", "swebench_multimodal"]},
            {"label": "Design Arena Elo", "source": "aa_eval", "aliases": ["design_arena_elo", "design_arena"]},
        ],
    },
}

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
# /data/llms/models was retired (HTTP 410). The paid endpoint is tried first;
# a 401/403 falls back to the free tier, which has fewer evaluations.
AA_MODELS_URLS = [
    "https://artificialanalysis.ai/api/v2/language/models",
    "https://artificialanalysis.ai/api/v2/language/models/free",
]
NOTES_MODEL_DEFAULT = "anthropic/claude-haiku-5.5"
