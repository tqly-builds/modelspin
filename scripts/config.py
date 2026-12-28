"""Static configuration for the ranking pipeline.

Metric mapping lives here so a benchmark rename on Artificial Analysis or an
external source is a one-line change. Each metric lists aliases tried in order:
an exact match on the normalized key wins, otherwise the first key that starts
with an alias.
"""

# Provider prefixes and display names. Both meta/ and meta-llama/ map to Meta; z-ai/ and thudm/ map to Z.ai.
PROVIDERS = {
    "openai/": "OpenAI",
    "anthropic/": "Anthropic",
    "google/": "Google",
    "meta/": "Meta",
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

# Roster: per provider, the MAX_PER_PROVIDER highest Intelligence Index models
# released within ROSTER_WINDOW_DAYS of the newest release in the feed.
MAX_PER_PROVIDER = 5
ROSTER_WINDOW_DAYS = 365
# Validation gate: refuse to write latest.json with fewer models than this.
MIN_MODELS = 10
# A metric counts toward stars only when at least this share of the roster has
# it. Ratio-to-best scoring on a metric only 1-2 models report hands those
# models an outsized boost and marks everyone else partial; third-party
# leaderboards often lag new releases.
MIN_METRIC_COVERAGE = 0.5
TIERS = ("medium", "high")

# AA no longer publishes a Coding Index or Agentic Index (always null), so
# they are not mapped.
# source: "aa_eval"    -> AA evaluations dict,
#         "aa"         -> AA top-level field,
#         "livebench"  -> LiveBench per-tier category averages,
#         "vectara"    -> Vectara Hallucination Leaderboard metrics,
#         "epoch"      -> Epoch AI: "eci" (general capabilities index) and per-benchmark results,
#         "orbench"    -> OpenRouter Benchmarks, OpenRouter's own runs only,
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
            {"label": "LiveBench Coding", "source": "livebench", "aliases": ["coding"]},
            # Epoch has no Terminal-Bench results for current models; these coding
            # benchmarks cover 11-14 of a 21-model roster (Dec 2026).
            {"label": "MirrorCode (Epoch AI)", "source": "epoch", "aliases": ["mirrorcode"]},
            {"label": "FrontierSWE (Epoch AI)", "source": "epoch", "aliases": ["frontierswe"]},
            {"label": "FrontierCode (Epoch AI)", "source": "epoch", "aliases": ["frontiercode"]},
            {"label": "LiveBench Agentic Coding", "source": "livebench", "aliases": ["agentic_coding"]},
        ],
    },
    "agentic": {
        "label": "Agentic & IF",
        "answers": "Can it follow complex instructions and run tools reliably without looping?",
        "metrics": [
            {"label": "AutomationBench-AA", "source": "aa_eval", "aliases": ["automationbench", "automation_bench"]},
            {"label": "LiveBench Instruction Following", "source": "livebench",
             "aliases": ["if", "instruction_following"]},
            {"label": "LiveBench Agentic Coding", "source": "livebench", "aliases": ["agentic_coding"]},
            {"label": "APEX-Agents (Epoch AI)", "source": "epoch", "aliases": ["apex_agents"]},
            {"label": "τ-bench (OpenRouter)", "source": "orbench", "aliases": ["tau_bench", "tau2_bench"]},
            {"label": "BrowseComp (OpenRouter)", "source": "orbench", "aliases": ["search_browsecomp", "browsecomp"]},
            {"label": "Uptime", "source": "openrouter", "aliases": ["uptime"], "floor": 95},
        ],
    },
    # TTFT is deliberately not scored: AA's TTFT includes thinking time, so
    # inverse scoring let fast non-reasoning models top Orchestration. It is
    # still shown (and sortable) in the table's TTFT column.
    "orchestration": {
        "label": "Orchestration",
        "answers": "Can it plan multi-step work, hold long state, and reason cleanly?",
        "metrics": [
            {"label": "Intelligence Index", "source": "aa_eval", "aliases": ["artificial_analysis_intelligence_index"]},
            {"label": "Strategy & Ops Index", "source": "aa_eval",
             "aliases": ["artificial_analysis_strategy_and_ops_index", "artificial_analysis_strategy_ops_index",
                         "strategy_and_ops_index", "strategy_ops_index"]},
            {"label": "LiveBench Reasoning", "source": "livebench", "aliases": ["reasoning"]},
            # ECI is an offset scale (frontier models sit around 120-175), so
            # score the distance above 100 rather than the raw ratio.
            {"label": "Epoch Capabilities Index", "source": "epoch", "aliases": ["eci"], "floor": 100},
            {"label": "ARC-AGI-2 (Epoch AI)", "source": "epoch", "aliases": ["arc_agi_2"]},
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
            # Epoch's GPQA Diamond covers more of the roster than OpenRouter's own
            # run (20 vs 15 of 23), so it is used instead; listing both would
            # count the same test twice.
            {"label": "GPQA Diamond (Epoch AI)", "source": "epoch", "aliases": ["gpqa_diamond"]},
            {"label": "SimpleQA Verified (Epoch AI)", "source": "epoch", "aliases": ["simpleqa_verified"]},
            {"label": "CritPt (Epoch AI)", "source": "epoch", "aliases": ["critpt_v2", "critpt"]},
            {"label": "FrontierMath Tiers 1-3 (Epoch AI)", "source": "epoch",
             "aliases": ["frontiermath_tiers_1_3_v2", "frontiermath_tiers_1_3"]},
            {"label": "HLE with search (OpenRouter)", "source": "orbench", "aliases": ["search_hle"]},
        ],
    },
    # AA's free domain indices plus Vectara's grounded summarization score.
    # Shown alongside Research & Truth (not instead of it) now that OpenRouter
    # Benchmarks can supply research data on the free AA tier.
    "domain": {
        "label": "Domain & Faithfulness",
        "answers": "How well does it handle expert domains (economics, finance, medicine, law) and grounded summarization?",
        "metrics": [
            {"label": "Economics Index", "source": "aa_eval", "aliases": ["artificial_analysis_economics_index"]},
            {"label": "Finance & Accounting Index", "source": "aa_eval",
             "aliases": ["artificial_analysis_finance_and_accounting_index"]},
            {"label": "Healthcare & Medical Index", "source": "aa_eval",
             "aliases": ["artificial_analysis_healthcare_and_medical_index"]},
            {"label": "Legal Index", "source": "aa_eval", "aliases": ["artificial_analysis_legal_index"]},
            {"label": "Vectara Factual Consistency", "source": "vectara",
             "aliases": ["factual_consistency_rate"], "floor": 85},
        ],
    },
    # Kept for paid AA tiers; automatically hidden in the UI when empty on free AA.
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
# LiveBench publishes table_/categories_ files under public/, not the repo root.
LIVEBENCH_CONTENTS_URL = "https://api.github.com/repos/LiveBench/livebench.github.io/contents/public"
LIVEBENCH_RAW_BASE = "https://raw.githubusercontent.com/LiveBench/livebench.github.io/main/public"
# Epoch AI data downloads (CC BY 4.0). Only Epoch-published figures are used.
EPOCH_ECI_URL = "https://epoch.ai/data/eci_scores.csv"
EPOCH_BENCHMARKS_URL = "https://epoch.ai/data/processed_data_for_eci.csv"
VECTARA_README_URL = "https://raw.githubusercontent.com/vectara/hallucination-leaderboard/main/README.md"
NOTES_MODEL_DEFAULT = "anthropic/claude-haiku-5.5"
