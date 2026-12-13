# AI Model Radar

A static site that rates the newest frontier models from OpenAI, Anthropic, Google, Meta,
Amazon, DeepSeek, Z.ai and Moonshot AI on a 0–5 star scale across Coding, Agentic & IF,
Orchestration, Research & Truth (or Domain & Faithfulness on the free AA tier), and Frontend /
Multimodal (shown when benchmark data is available), at Medium and High reasoning effort. Data
refreshes monthly from OpenRouter, Artificial Analysis, LiveBench (CC BY 4.0), and Vectara HHEM.

## How it works

```
scripts/run_pipeline.py
  fetch_data.py        OpenRouter /models + Artificial Analysis -> filter -> match -> top 5 per provider (last 12 months)
  external_sources.py  LiveBench (CSV + categories JSON) + Vectara HHEM (README table) -> attach by base model
  score_models.py      normalize each metric to the roster's best, average per category, scale leader to 5.0
  generate_notes.py    one batched call (Claude Haiku 5.5 via OpenRouter) for 1–2 sentence takeaways
  -> validation gate -> public/data/latest.json
```

The React app (Vite) reads `public/data/latest.json` at runtime.

**Scoring.** For each tier and category, every metric is divided by the best value in the
roster (lower-is-better metrics are inverted: best / value; uptime counts only the margin above
95%; Vectara factual consistency counts the margin above 85%). Time-to-first-token is shown but
not scored, since it includes thinking time. A model's category score is the mean of the
metrics it has, scaled so the category leader gets 5.0, then rounded to one decimal.

- A metric no model reports this month is dropped from the category and listed under
  `metrics_unavailable`.
- A metric some models lack marks those cells `"partial": true` with `missing_metrics`.
- A model with a single benchmark variant gets the same scores in both tiers and
  `"single_tier": true` (the UI shows a "Default tier" tag).
- Price sorts by a 3:1 input:output blend (`pricing.blended_per_m`).
- LiveBench and Vectara soft-fail on network errors so a third-party outage never blocks a run.

**Roster.** Per provider, the 5 models with the highest Intelligence Index among those
released within 12 months of the newest model in the feed, so flagships aren't pushed out by
newer small models. Each run logs the roster per provider, models left out and why, and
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
