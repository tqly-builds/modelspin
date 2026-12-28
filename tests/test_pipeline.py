import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from external_sources import attach_external_scores, parse_livebench, parse_vectara_readme  # noqa: E402
from fetch_data import aa_variant, flatten_aa, base_key, filter_openrouter, match_models, select_roster  # noqa: E402
from run_pipeline import active_categories, blended, validate  # noqa: E402
from score_models import lookup, normalize, score_roster  # noqa: E402


def or_model(mid, created=0, outputs=("text",)):
    return {"id": mid, "created": created, "architecture": {"output_modalities": list(outputs)}}


class FilterTests(unittest.TestCase):
    def test_drops_excluded_and_foreign(self):
        models = [or_model("openai/gpt-x"), or_model("openai/gpt-x:free"), or_model("openai/chatgpt-latest"),
                  or_model("google/img", outputs=("image", "text")), or_model("mistralai/large"),
                  or_model("openai/text-embed-3")]
        self.assertEqual([m["id"] for m in filter_openrouter(models)], ["openai/gpt-x"])

    def test_keeps_meta_and_meta_llama_prefixes(self):
        models = [or_model("meta/muse-glimmer-1.5"), or_model("meta-llama/llama-4-maverick")]
        self.assertEqual([m["id"] for m in filter_openrouter(models)],
                         ["meta/muse-glimmer-1.5", "meta-llama/llama-4-maverick"])


class MatchTests(unittest.TestCase):
    def test_slug_order_and_punctuation_insensitive(self):
        self.assertEqual(base_key("claude-sonnet-4.5"), base_key("claude-4-5-sonnet-thinking"))
        self.assertEqual(base_key("gpt5"), base_key("gpt-5-high"))
        self.assertNotEqual(base_key("gpt-5"), base_key("gpt-5-mini"))
        # Repeated version digits must survive: Opus 5.5 is not Opus 5.
        self.assertNotEqual(base_key("claude-opus-5.5"), base_key("claude-opus-5"))
        self.assertEqual(base_key("claude-opus-5.5"), base_key("claude-5-5-opus"))

    def test_variant_classification(self):
        self.assertEqual(aa_variant({"slug": "gpt-5-medium"}), "medium")
        self.assertEqual(aa_variant({"slug": "gpt-5", "name": "GPT-5 (high)"}), "high")
        self.assertEqual(aa_variant({"slug": "claude-x-thinking"}), "high")
        self.assertEqual(aa_variant({"slug": "kimi-non-reasoning"}), "base")
        self.assertIsNone(aa_variant({"slug": "gpt-5-low"}))

    def test_unscored_aa_entries_do_not_match(self):
        aa = [{"slug": "gpt-9", "evaluations": {"artificial_analysis_intelligence_index": None}}]
        self.assertEqual(match_models([or_model("openai/gpt-9")], aa), [])

    def test_tier_fallback_and_xhigh(self):
        aa = [{"slug": s, "evaluations": {"x": 1}} for s in ("gpt-9-xhigh", "gpt-9-high", "claude-z")]
        m = match_models([or_model("openai/gpt-9"), or_model("anthropic/claude-z")], aa)
        self.assertEqual(m[0]["aa"]["high"]["slug"], "gpt-9-high")
        self.assertEqual(m[0]["tier_sources"]["medium"], "high")
        self.assertEqual(m[1]["tier_sources"], {"high": "base", "medium": "base"})

    def test_alias_override(self):
        m = match_models([or_model("openai/odd-name")], [{"slug": "gpt-q", "evaluations": {"x": 1}}],
                         {"openai/odd-name": "gpt-q"})
        self.assertEqual(m[0]["aa"]["medium"]["slug"], "gpt-q")

    def test_flatten_reads_performance_v3_and_ignores_deprecated_performance(self):
        rec = flatten_aa({"slug": "x",
                          "performance": {"median_time_to_first_token_seconds": 99.0},
                          "performance_v3": {"mean_output_tokens_per_second": 173,
                                             "mean_time_to_first_token_seconds": 9.68,
                                             "mean_time_to_first_answer_token_seconds": 12.0}})
        self.assertEqual(rec["median_output_tokens_per_second"], 173)
        self.assertEqual(rec["median_time_to_first_token_seconds"], 9.68)

    def test_flatten_reads_performance_v3_when_performance_is_empty(self):
        rec = flatten_aa({"performance": {"median_output_tokens_per_second": None},
                          "performance_v3": {"providers": [
                              {"median_output_tokens_per_second": 50, "median_time_to_first_token_seconds": 2.0,
                               "median_time_to_first_answer_token_seconds": 9.0},
                              {"median_output_tokens_per_second": 90}]}})
        self.assertEqual(rec["median_output_tokens_per_second"], 90)
        self.assertEqual(rec["median_time_to_first_token_seconds"], 2.0)

    def test_variant_routes_are_excluded(self):
        ids = ["openai/gpt-x:batch", "openai/gpt-x:tee", "openai/gpt-x"]
        self.assertEqual([m["id"] for m in filter_openrouter([or_model(i) for i in ids])], ["openai/gpt-x"])

    def item(self, mid, created, intel=None, group=None):
        evals = {"artificial_analysis_intelligence_index": intel} if intel is not None else {}
        return {"or": or_model(mid, created=created), "group": group or mid,
                "aa": {"high": {"evaluations": evals}}, "tier_sources": {}}

    def test_roster_ranks_by_intelligence_not_recency(self):
        day = 86400
        items = [self.item("anthropic/opus", 100 * day, intel=70),     # flagship, older
                 self.item("anthropic/haiku", 300 * day, intel=40),
                 self.item("anthropic/sonnet", 290 * day, intel=55),
                 self.item("anthropic/unscored", 299 * day)]
        roster, skipped = select_roster(items, per_provider=3, window_days=365)
        self.assertEqual([r["or"]["id"] for r in roster], ["anthropic/opus", "anthropic/sonnet", "anthropic/haiku"])
        self.assertEqual(skipped, {"anthropic/unscored": "below top 3 for Anthropic"})

    def test_superseded_versions_drop_only_when_provider_is_over_cap(self):
        day = 86400
        items = [self.item("anthropic/claude-fable-5.2", 300 * day, intel=65),
                 self.item("anthropic/claude-opus-5.5", 250 * day, intel=60),
                 self.item("anthropic/claude-fable-5.1", 200 * day, intel=58),
                 self.item("anthropic/claude-opus-5", 150 * day, intel=55),
                 self.item("anthropic/claude-sonnet-5.5", 260 * day, intel=50),
                 self.item("anthropic/claude-haiku-5.5", 270 * day, intel=40)]
        roster, skipped = select_roster(items, per_provider=5, window_days=365)
        self.assertEqual([r["or"]["id"] for r in roster],
                         ["anthropic/claude-fable-5.2", "anthropic/claude-opus-5.5",
                          "anthropic/claude-sonnet-5.5", "anthropic/claude-haiku-5.5"])
        self.assertEqual(skipped, {"anthropic/claude-fable-5.1": "superseded by anthropic/claude-fable-5.2",
                                   "anthropic/claude-opus-5": "superseded by anthropic/claude-opus-5.5"})

        glm = [self.item("z-ai/glm-5.4", 300 * day, intel=50), self.item("z-ai/glm-5.3", 250 * day, intel=45),
               self.item("z-ai/glm-5.3-flash", 260 * day, intel=40), self.item("z-ai/glm-5.2", 200 * day, intel=42)]
        roster, skipped = select_roster(glm, per_provider=5, window_days=365)
        self.assertEqual(len(roster), 4)  # under the cap: older GLM versions stay
        self.assertEqual(skipped, {})

    def test_family_key_ignores_version_only(self):
        from fetch_data import family_key
        self.assertEqual(family_key("anthropic/claude-opus-5.5"), family_key("anthropic/claude-opus-5"))
        self.assertNotEqual(family_key("z-ai/glm-5.3-flash"), family_key("z-ai/glm-5.4"))
        self.assertNotEqual(family_key("google/gemini-4-neon"), family_key("google/gemini-4-carbon"))

    def test_roster_window_and_duplicates(self):
        day = 86400
        items = [self.item("openai/new", 1000 * day, intel=50, group="g"),
                 self.item("openai/new-snapshot", 990 * day, intel=50, group="g"),
                 self.item("openai/ancient", 500 * day, intel=90)]
        roster, skipped = select_roster(items, per_provider=5, window_days=365)
        self.assertEqual([r["or"]["id"] for r in roster], ["openai/new"])
        self.assertEqual(skipped, {"openai/new-snapshot": "duplicate of a listed model",
                                   "openai/ancient": "older than window"})


class ExternalSourceTests(unittest.TestCase):
    def test_parse_livebench_groups_variants_and_averages_categories(self):
        csv_text = (
            "model,t1,t2,t3\n"
            "gpt-9-high,80,90,70\n"
            "gpt-9-medium,60,70,50\n"
            "gpt-9-low,40,40,40\n"
            "claude-z,85,95,\n"
        )
        cats = {"IF": ["t1", "t2"], "Agentic Coding": ["t3"]}
        parsed = parse_livebench(csv_text, cats)
        k_gpt = base_key("gpt-9")
        self.assertEqual(parsed[k_gpt]["high"], {"if": 85.0, "agentic_coding": 70.0})
        self.assertEqual(parsed[k_gpt]["medium"], {"if": 65.0, "agentic_coding": 50.0})
        self.assertNotIn("low", parsed[k_gpt])
        self.assertEqual(parsed[base_key("claude-z")]["base"], {"if": 90.0})

    def test_parse_vectara_readme_extracts_consistency_and_strips_provider(self):
        md = (
            "Intro text\n\n"
            "| Model | Hallucination Rate | Factual Consistency Rate | Answer Rate |\n"
            "| --- | --- | --- | --- |\n"
            "| openai/gpt-9-2026-03-17 | 3.1 % | 96.9 % | 100.0 % |\n"
            "| [google/gemini-z](https://example.com) | 4.0 % | | 98.5 % |\n"
        )
        parsed = parse_vectara_readme(md)
        self.assertEqual(parsed[base_key("gpt-9")]["factual_consistency_rate"], 96.9)
        self.assertEqual(parsed[base_key("gemini-z")]["factual_consistency_rate"], 96.0)

    def test_attach_and_score_external_metrics(self):
        records = [
            {"id": "openai/gpt-9", "aa": {"medium": {}, "high": {}}},
            {"id": "anthropic/claude-z", "aa": {"medium": {}, "high": {}}},
        ]
        lb = {
            base_key("gpt-9"): {"high": {"if": 90.0}, "medium": {"if": 70.0}},
            base_key("claude-z"): {"base": {"if": 80.0}},
        }
        vec = {
            base_key("gpt-9"): {"factual_consistency_rate": 97.0},
            base_key("claude-z"): {"factual_consistency_rate": 91.0},
        }
        hits = attach_external_scores(records, {"livebench": lb, "vectara": vec})
        self.assertEqual(hits, {"livebench": 2, "vectara": 2})
        cats = {
            "agentic": {"label": "Agentic & IF", "answers": "", "metrics": [
                {"label": "LiveBench IF", "source": "livebench", "aliases": ["if"]},
            ]},
            "domain": {"label": "Domain & Faithfulness", "answers": "", "metrics": [
                {"label": "Vectara Factual Consistency", "source": "vectara",
                 "aliases": ["factual_consistency_rate"], "floor": 85},
            ]},
        }
        scores, _ = score_roster(records, cats)
        self.assertEqual(scores["openai/gpt-9"]["high"]["agentic"]["stars"], 5.0)
        self.assertEqual(scores["anthropic/claude-z"]["medium"]["agentic"]["stars"], 5.0)
        self.assertEqual(scores["openai/gpt-9"]["high"]["domain"]["stars"], 5.0)
        self.assertEqual(scores["anthropic/claude-z"]["high"]["domain"]["stars"], 2.5)


class EpochAndOpenRouterBenchmarkTests(unittest.TestCase):
    def test_epoch_eci_finds_columns_loosely(self):
        from external_sources import parse_epoch_eci
        csv_text = ("Model version,ECI Score,ECI CI low,ECI CI high\n"
                    "Claude Fable 5.2,172.35,169.23,175.91\n"
                    "DeepSeek V4.1 Flash 1017,150.0,147.0,153.0\n")
        parsed = parse_epoch_eci(csv_text)
        self.assertEqual(parsed[base_key("claude-fable-5.2")], {"eci": 172.35})
        self.assertIn(base_key("deepseek-v4.1-flash"), parsed)  # trailing snapshot stripped

    def test_epoch_benchmarks_keep_best_run(self):
        from external_sources import parse_epoch_benchmarks
        csv_text = ("Model version,Benchmark,Performance\n"
                    "GLM-5.4,Terminal Bench,0.40\nGLM-5.4,Terminal Bench,0.45\nGLM-5.4,Cybench,0.2\n")
        self.assertEqual(parse_epoch_benchmarks(csv_text)[base_key("glm-5.4")],
                         {"terminal_bench": 0.45, "cybench": 0.2})

    def test_unparseable_epoch_csv_is_empty_not_an_error(self):
        from external_sources import parse_epoch_eci
        self.assertEqual(parse_epoch_eci("foo,bar\n1,2\n"), {})

    def test_openrouter_benchmarks_own_runs_latest_only(self):
        from external_sources import parse_openrouter_benchmarks
        body = {"data": [
            {"source": "openrouter", "model_permaslug": "a/m-20260101", "benchmark_type": "gpqa_diamond",
             "accuracy": 0.5, "last_run_timestamp": "2026-01-01"},
            {"source": "openrouter", "model_permaslug": "a/m-20260101", "benchmark_type": "gpqa_diamond",
             "accuracy": 0.8, "last_run_timestamp": "2026-02-01"},
            {"source": "artificial-analysis", "model_permaslug": "a/other-20260101",
             "benchmark_type": "gpqa_diamond", "accuracy": 0.99},
        ]}
        self.assertEqual(parse_openrouter_benchmarks(body), {"a/m-20260101": {"gpqa_diamond": 0.8}})

    def test_permaslug_matching_prefers_canonical_then_newest_dated(self):
        from external_sources import match_permaslug
        by_slug = {"d/v4-pro-20260423": {"x": 1}, "d/v4-pro-20260813": {"x": 2}}
        self.assertEqual(match_permaslug({"id": "d/v4-pro"}, by_slug), {"x": 2})
        self.assertEqual(match_permaslug({"id": "d/v4-pro", "canonical_slug": "d/v4-pro-20260423"}, by_slug),
                         {"x": 1})
        self.assertIsNone(match_permaslug({"id": "d/v4-flash"}, by_slug))


class CoverageAndNamingTests(unittest.TestCase):
    def test_sparse_metric_is_dropped_not_boosting_few_models(self):
        cats = {"c": {"label": "C", "answers": "", "metrics": [
            {"label": "Common", "source": "aa_eval", "aliases": ["x"]},
            {"label": "Rare", "source": "aa_eval", "aliases": ["y"]},
        ]}}
        recs = [{"id": f"m{i}", "aa": {"medium": {"evaluations": {"x": 50 + i, **({"y": 90} if i == 0 else {})}},
                                       "high": {}}} for i in range(4)]
        scores, cov = score_roster(recs, cats, min_coverage=0.5)
        self.assertEqual(cov["c"]["used"], ["Common"])
        self.assertEqual(cov["c"]["sparse"], {"Rare": 1})
        self.assertFalse(scores["m1"]["medium"]["c"]["partial"])  # no badge for a dropped metric
        self.assertEqual(scores["m3"]["medium"]["c"]["stars"], 5.0)

    def test_external_names_ignore_run_config_noise(self):
        from external_sources import _model_key
        self.assertEqual(_model_key("deepseek-ai/DeepSeek-V4.1-Flash"), _model_key("deepseek/deepseek-v4.1-flash-1017"))
        self.assertEqual(_model_key("claude-opus-4-5-20251101-thinking-64k-high-effort"),
                         _model_key("anthropic/claude-opus-4.5"))
        self.assertEqual(_model_key("amazon/nova-pro-v1:0"), _model_key("amazon/nova-pro-v1"))
        self.assertNotEqual(_model_key("openai/gpt-6-sol"), _model_key("openai/gpt-6.2-sol"))


class ScoreTests(unittest.TestCase):
    def test_lookup_exact_prefix_and_transform(self):
        d = {"terminalbench_4_1": 50, "hle": 10, "hallucination_rate": 0.25}
        self.assertEqual(lookup(d, ["terminal_bench"]), 50)
        self.assertEqual(lookup(d, ["hle_diamond", "hle"]), 10)
        self.assertEqual(lookup(d, [{"key": "hallucination_rate", "transform": "one_minus"}]), 0.75)

    def test_normalize_inverse(self):
        self.assertEqual(normalize({"a": 1.0, "b": 2.0}, inverse=True), {"a": 1.0, "b": 0.5})
        self.assertEqual(normalize({"a": None}), {})

    def test_normalize_floor_spreads_clustered_values(self):
        self.assertEqual(normalize({"a": 100.0, "b": 99.0, "c": 90.0}, floor=95), {"a": 1.0, "b": 0.8, "c": 0.0})
        self.assertEqual(normalize({"a": 99.0, "b": 99.0}, floor=95), {})

    def test_stars_relative_to_leader_and_partial(self):
        cats = {"c": {"label": "C", "answers": "", "metrics": [
            {"label": "X", "source": "aa_eval", "aliases": ["x"]},
            {"label": "Y", "source": "aa_eval", "aliases": ["y"]},
            {"label": "Z", "source": "aa_eval", "aliases": ["z"]},
        ]}}
        recs = [
            {"id": "a", "aa": {"medium": {"evaluations": {"x": 100, "y": 50}}, "high": {}}},
            {"id": "b", "aa": {"medium": {"evaluations": {"x": 50}}, "high": {}}},
        ]
        scores, cov = score_roster(recs, cats)
        # a: avg(1.0, 1.0)=1.0 -> 5.0 ; b: avg(0.5)=0.5 -> 2.5, partial (missing Y)
        self.assertEqual(scores["a"]["medium"]["c"], {"stars": 5.0, "partial": False})
        self.assertEqual(scores["b"]["medium"]["c"], {"stars": 2.5, "partial": True, "missing_metrics": ["Y"]})
        self.assertEqual(scores["a"]["high"]["c"], {"stars": None, "partial": False})
        self.assertEqual(cov["c"], {"used": ["X", "Y"], "missing": ["Z"], "sparse": {}})


class AliasSuggestionTests(unittest.TestCase):
    def test_drops_invented_slugs_and_unknown_ids(self):
        import generate_notes
        original = generate_notes._ask
        generate_notes._ask = lambda *a, **k: {"openai/x": "gpt-x", "openai/y": "made-up", "openai/z": "gpt-x"}
        try:
            got = generate_notes.suggest_aliases(["openai/x", "openai/y"], [{"slug": "gpt-x"}], "k", "m")
        finally:
            generate_notes._ask = original
        self.assertEqual(got, {"openai/x": "gpt-x"})


class NotesTests(unittest.TestCase):
    def test_batches_and_drops_truncated(self):
        import generate_notes
        calls, original = [], generate_notes._ask

        def fake(prompt, *a, **k):
            ids = prompt.split("ONLY for these ids: ")[1].split("\n")[0].split(", ")
            calls.append(ids)
            return {i: ("Cut off mid" if i == "m6" else f"Note for {i}.") for i in ids + ["intruder"]}

        generate_notes._ask = fake
        try:
            models = [{"id": f"m{i}"} for i in range(7)]
            notes = generate_notes.generate_notes(models, "k", "m")
        finally:
            generate_notes._ask = original
        self.assertEqual(len(calls), 2)
        self.assertEqual(sorted(notes), [f"m{i}" for i in range(6)])


class GateTests(unittest.TestCase):
    def snapshot(self, n=2, stars=4.0):
        cell = {"stars": stars, "partial": False}
        model = {"id": "a/b", "provider": "P", "name": "B",
                 "tiers": {"medium": {"c": cell}, "high": {"c": cell}}}
        return {"categories": {"c": {}}, "models": [dict(model, id=f"a/{i}") for i in range(n)]}

    def test_accepts_good_snapshot(self):
        self.assertEqual(validate(self.snapshot(), min_models=2), [])

    def test_rejects_too_few_nan_and_empty(self):
        self.assertTrue(any("only 1" in p for p in validate(self.snapshot(1), 2)))
        self.assertTrue(any("non-finite" in p for p in validate(self.snapshot(stars=float("nan")), 2)))
        self.assertTrue(any("no scores" in p for p in validate(self.snapshot(stars=None), 2)))

    def test_stand_in_category_only_when_target_empty(self):
        cats = {"research": {}, "domain": {"only_if_empty": "research"}}
        empty = {"research": {"used": []}, "domain": {"used": ["Legal Index"]}}
        full = {"research": {"used": ["HLE-Diamond"]}, "domain": {"used": ["Legal Index"]}}
        self.assertEqual(active_categories(empty, cats), ["research", "domain"])
        self.assertEqual(active_categories(full, cats), ["research"])

    def test_blended_price(self):
        self.assertEqual(blended({"input_per_m": 2, "output_per_m": 10}), 4.0)
        self.assertEqual(blended({"input_per_m": 1, "output_per_m": 20}), 5.75)
        self.assertIsNone(blended({"input_per_m": None, "output_per_m": 1}))


class NetTests(unittest.TestCase):
    def test_retries_incomplete_read_and_decompresses_gzip(self):
        import gzip
        import http.client
        from unittest.mock import patch
        import net

        class FakeResp:
            headers = {"Content-Encoding": "gzip"}

            def __init__(self, payload):
                self.payload = payload

            def read(self):
                return gzip.compress(self.payload)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        calls = {"n": 0}

        def fake_urlopen(req, timeout=60):
            calls["n"] += 1
            if calls["n"] == 1:
                raise http.client.IncompleteRead(b"partial")
            return FakeResp(b'{"ok": true}')

        with patch("net.urllib.request.urlopen", side_effect=fake_urlopen), patch("net.time.sleep"):
            got = net.request_json("https://example.com/test", retries=2)
        self.assertEqual(got, {"ok": True})
        self.assertEqual(calls["n"], 2)


if __name__ == "__main__":
    unittest.main()
