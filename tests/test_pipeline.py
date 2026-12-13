import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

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


class MatchTests(unittest.TestCase):
    def test_slug_order_and_punctuation_insensitive(self):
        self.assertEqual(base_key("claude-sonnet-4.5"), base_key("claude-4-5-sonnet-thinking"))
        self.assertEqual(base_key("gpt5"), base_key("gpt-5-high"))
        self.assertNotEqual(base_key("gpt-5"), base_key("gpt-5-mini"))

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

    def test_roster_newest_per_provider(self):
        items = [{"or": or_model(f"openai/m{i}", created=i), "group": i, "aa": {}, "tier_sources": {}}
                 for i in range(5)]
        self.assertEqual([r["or"]["id"] for r in select_roster(items, 2)], ["openai/m4", "openai/m3"])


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
        self.assertEqual(cov["c"], {"used": ["X", "Y"], "missing": ["Z"]})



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


if __name__ == "__main__":
    unittest.main()
