import { useEffect, useMemo, useState } from "react";
import ModelTable from "./components/ModelTable";
import type { RankingData, Tier } from "./types";

export default function App() {
  const [data, setData] = useState<RankingData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tier, setTier] = useState<Tier>("high");
  const [providers, setProviders] = useState<Set<string>>(new Set());

  useEffect(() => {
    fetch("/data/latest.json")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setData)
      .catch((e: Error) => setError(e.message));
  }, []);

  const allProviders = useMemo(
    () => [...new Set(data?.models.map((m) => m.provider) ?? [])].sort(),
    [data],
  );
  const visible = useMemo(
    () => data?.models.filter((m) => providers.size === 0 || providers.has(m.provider)) ?? [],
    [data, providers],
  );

  const toggleProvider = (p: string) =>
    setProviders((prev) => {
      const next = new Set(prev);
      if (next.has(p)) next.delete(p); else next.add(p);
      return next;
    });

  return (
    <main className="page">
      <header className="masthead">
        <h1>AI Model Radar</h1>
        <p className="lede">
          The newest frontier models, rated 0–5 stars per job. Stars are relative: 5.0 is this
          month's leader in that category.
        </p>
        {data && (
          <p className="updated">
            Updated <time dateTime={data.updated_at}>
              {new Date(data.updated_at).toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" })}
            </time>
          </p>
        )}
      </header>

      {data?.sample && (
        <p className="sample-banner" role="note">
          Sample data. These numbers come from fixtures for layout testing, not real benchmarks.
        </p>
      )}

      {error && <p className="error" role="alert">Couldn't load rankings ({error}).</p>}
      {!data && !error && <p className="loading">Loading rankings…</p>}

      {data && (
        <>
          <div className="controls">
            <div className="segmented" role="radiogroup" aria-label="Reasoning effort">
              {(["medium", "high"] as Tier[]).map((t) => (
                <button key={t} type="button" role="radio" aria-checked={tier === t}
                  className={tier === t ? "active" : ""} onClick={() => setTier(t)}>
                  {t === "medium" ? "Medium effort" : "High effort"}
                </button>
              ))}
            </div>
            <div className="pills" role="group" aria-label="Filter by provider">
              <button type="button" className="pill" aria-pressed={providers.size === 0}
                onClick={() => setProviders(new Set())}>All</button>
              {allProviders.map((p) => (
                <button key={p} type="button" className="pill" aria-pressed={providers.has(p)}
                  onClick={() => toggleProvider(p)}>{p}</button>
              ))}
            </div>
          </div>

          <ModelTable models={visible} allModels={data.models} categories={data.categories} tier={tier} />

          <footer className="method">
            <h2>How scores work</h2>
            <p>
              Each metric is divided by the best value in the roster, the
              available metrics in a category are averaged, and the result is scaled so the
              category leader gets 5.0. <strong>Partial data</strong> means some metrics were
              missing for that model; hover the badge to see which. <strong>Default tier</strong>
              means Artificial Analysis has one variant of the model, used at both effort levels. Price
              sorts by a 3:1 input/output blend. Refreshed monthly. Data:{" "}
              <a href="https://openrouter.ai">OpenRouter</a>,{" "}
              <a href="https://artificialanalysis.ai">Artificial Analysis</a>,{" "}
              <a href="https://openrouter.ai/benchmarks">OpenRouter Benchmarks</a>,{" "}
              <a href="https://epoch.ai/data">Epoch AI</a> (CC BY 4.0),{" "}
              <a href="https://livebench.ai">LiveBench</a> (CC BY 4.0), and{" "}
              <a href="https://github.com/vectara/hallucination-leaderboard">Vectara HHEM</a>. Sources
              covering fewer than half the models in a month aren't scored that month.
            </p>
          </footer>
        </>
      )}
    </main>
  );
}
