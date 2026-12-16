# AI Model Radar

A static site that rates the newest frontier models from OpenAI, Anthropic, Google, Meta,
Amazon, DeepSeek, Z.ai and Moonshot AI on a 0–5 star scale across Coding, Agentic & IF,
Orchestration, Research & Truth, Domain & Faithfulness, and Frontend / Multimodal, at Medium and
High reasoning effort. Categories without enough data are hidden. Data refreshes monthly from
OpenRouter (models, pricing, uptime and OpenRouter Benchmarks), Artificial Analysis, Epoch AI
(CC BY 4.0), LiveBench (CC BY 4.0), and Vectara HHEM.

## How it works

```
scripts/run_pipeline.py
  fetch_data.py        OpenRouter /models + Artificial Analysis -> filter -> match -> top 5 per provider (last 12 months)
  external_sources.py  LiveBench, Vectara HHEM, Epoch AI (ECI + per-benchmark CSVs) and OpenRouter
                       Benchmarks (own runs only) -> attach by base model or OpenRouter permaslug
  score_models.py      normalize each metric to the roster's best, average per category, scale leader to 5.0
  generate_notes.py    one batched call (Claude Haiku 5.5 via OpenRouter) for 1–2 sentence takeaways
  -> validation gate -> public/data/latest.json
```

The React app (Vite) reads `public/data/latest.json` at runtime.

**Scoring.** For each tier and category, every metric is divided by the best value in the
roster (lower-is-better metrics are inverted: best / value; uptime counts only the margin above
95%, Vectara factual consistency the margin above 85%, and Epoch's ECI the margin above 100). Time-to-first-token is shown but
not scored, since it includes thinking time. A model's category score is the mean of the
metrics it has, scaled so the category leader gets 5.0, then rounded to one decimal.

- A metric no model reports this month is dropped from the category and listed under
  `metrics_unavailable`.
- A metric counts only when at least half the roster has it (`MIN_METRIC_COVERAGE`), so a
  source that has tested few current models can't boost those few. Each run logs such metrics as
  `too few models to score`.
- A metric some models lack marks those cells `"partial": true` with `missing_metrics`.
- External sources soft-fail: an outage or format change logs a warning and the run continues.
  Epoch's CSV column names are matched loosely and logged each run. OpenRouter Benchmarks also
  relays Artificial Analysis and Design Arena rows; only OpenRouter's own runs are used.
- A model with a single Artificial Analysis variant uses the same AA entry at both effort
  levels and gets `"single_tier": true` (the UI shows a "Default tier" tag). Its stars can still
  differ between tiers because tier-specific sources (e.g. LiveBench) and per-tier normalization
  can differ.
- Price sorts by a 3:1 input:output blend (`pricing.blended_per_m`).

**Roster.** Per provider, the 5 models with the highest Intelligence Index among those
released within 12 months of the newest model in the feed, so flagships aren't pushed out by
newer small models. When a provider has more than 5 candidates, older versions of a family give way to
the newest (Claude Fable 5.1 to Fable 5.2); with spare slots they stay. Each run logs the roster per provider, models left out and why, and
recent models that matched no Artificial Analysis entry with the nearest AA names.

**Validation gate.** The pipeline exits non-zero without touching `latest.json` if there are
fewer than `MIN_MODELS` (10) models, any non-finite number, or a model with no scores for a
tier. If takeaway generation fails, last month's takeaways are kept.

## Tuning

| What | Where |
| --- | --- |
| Providers, exclusion patterns, models per provider, minimum roster size | `scripts/config.py` |
| Category → benchmark mapping (AA, LiveBench, Vectara, OpenRouter) | `scripts/config.py` `CATEGORIES` |
| OpenRouter id → AA slug overrides for names the matcher misses | `scripts/aliases.json` |
| Takeaway model | `NOTES_MODEL` repo variable (default `anthropic/claude-haiku-5.5`) |

Artificial Analysis's free tier allows 100 requests per 24 hours; one pipeline run uses about
5 (a refused attempt at the paid endpoint, then 4 pages of models). Speed and latency come from
`performance_v3`; the older `performance` fields have returned no data since 2026-12-10.
Each run records the Intelligence Index version and external source metadata in `latest.json`,
since scores are only comparable within one major version.

Every run logs the OpenRouter models it could not match to Artificial Analysis, external source
match counts, and any benchmark that resolved for no model, so naming changes show up in the
Actions log.

## Local development

```bash
npm install
```

```bash
python3 scripts/run_pipeline.py --fixtures scripts/fixtures --skip-notes
```

```bash
npm run dev
```

```bash
python3 -m unittest discover -s tests
```

Fixture runs write `"sample": true`, which shows a "Sample data" banner on the site. The
first real workflow run replaces it.

## Deploy

1. **Secrets.** In GitHub, Settings → Secrets and variables → Actions, add
   `OPENROUTER_API_KEY` and `ARTIFICIAL_ANALYSIS_API_KEY`.
2. **First run.** Actions → Update rankings → Run workflow. The pipeline runs monthly after
   that (06:00 UTC on the 1st) and commits `public/data/latest.json` when it changes.
3. **Cloudflare Pages.** Workers & Pages → Create → Pages → connect this repo. Build command
   `npm run build`, output directory `dist`. Each commit from the workflow triggers a rebuild.
4. **Domain.** Under the Pages project's Custom domains, add your subdomain; Cloudflare
   creates the CNAME and SSL certificate.
