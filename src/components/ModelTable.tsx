import { Fragment, useMemo, useState, type ReactNode } from "react";
import type { Category, Model, Tier } from "../types";
import CategoryTooltip from "./CategoryTooltip";
import StarRating from "./StarRating";

type SortKey = string; // "name" | "price" | "speed" | "ttft" | "context" | category key
type Dir = "asc" | "desc";

interface Props {
  models: Model[];
  allModels: Model[];
  categories: Record<string, Category>;
  tier: Tier;
}

// Default direction when a column is first clicked: best first.
const ASCENDING_FIRST = new Set(["name", "price", "ttft"]);

function sortValue(m: Model, key: SortKey, tier: Tier): number | string | null {
  switch (key) {
    case "name": return `${m.name}`.toLowerCase();
    case "price": return m.pricing.blended_per_m ?? null;
    case "speed": return m.speed.tok_per_s;
    case "ttft": return m.speed.ttft_s;
    case "context": return m.context_length;
    default: return m.tiers[tier]?.[key]?.stars ?? null;
  }
}

const money = (v: number | null) =>
  v === null ? "—" : `$${Number.isInteger(v) ? v.toFixed(0) : v.toFixed(2)}`;

function formatContext(n: number | null) {
  if (!n) return "—";
  return n >= 1_000_000 ? `${+(n / 1_000_000).toFixed(2)}M` : `${Math.round(n / 1000)}K`;
}

export default function ModelTable({ models, allModels, categories, tier }: Props) {
  // Hide categories nobody has a score for this month (e.g. no benchmark data on the API plan).
  // Use the full roster, not the provider-filtered rows, so filtering doesn't hide columns.
  const categoryKeys = Object.keys(categories).filter((key) =>
    allModels.some((m) => m.tiers.medium?.[key]?.stars != null || m.tiers.high?.[key]?.stars != null));
  const [sort, setSort] = useState<{ key: SortKey; dir: Dir }>({ key: categoryKeys[0] ?? "name", dir: categoryKeys[0] ? "desc" : "asc" });

  const sorted = useMemo(() => {
    const factor = sort.dir === "asc" ? 1 : -1;
    return [...models].sort((a, b) => {
      const va = sortValue(a, sort.key, tier);
      const vb = sortValue(b, sort.key, tier);
      if (va === null && vb === null) return 0;
      if (va === null) return 1; // missing values always sink
      if (vb === null) return -1;
      return (va < vb ? -1 : va > vb ? 1 : 0) * factor;
    });
  }, [models, sort, tier]);

  const onSort = (key: SortKey) =>
    setSort((s) => s.key === key
      ? { key, dir: s.dir === "asc" ? "desc" : "asc" }
      : { key, dir: ASCENDING_FIRST.has(key) ? "asc" : "desc" });

  const header = (key: SortKey, label: ReactNode, extra?: ReactNode, className = "") => {
    const active = sort.key === key;
    return (
      <th scope="col" className={className}
        aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
        <span className="th-inner">
          <button type="button" className="sort-button" onClick={() => onSort(key)}>
            {label}
            <span className="sort-indicator" aria-hidden="true">{active ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}</span>
          </button>
          {extra}
        </span>
      </th>
    );
  };

  return (
    <div className="table-scroll">
      <table className="model-table">
        <thead>
          <tr>
            {header("name", "Model", null, "sticky-col")}
            {categoryKeys.map((key) => (
              <Fragment key={key}>{header(key, categories[key].label, <CategoryTooltip category={categories[key]} />)}</Fragment>
            ))}
            {header("price", <>Price <small>in / out per 1M</small></>)}
            {header("speed", "Speed")}
            {header("ttft", "TTFT")}
            {header("context", "Context")}
          </tr>
        </thead>
        <tbody>
          {sorted.map((m) => (
            <tr key={m.id}>
              <th scope="row" className="sticky-col model-cell">
                <span className="model-name">{m.name}</span>
                <span className="model-meta">
                  {m.provider}
                  {m.single_tier && (
                    <span className="tag" title="Artificial Analysis has only one variant of this model; the same AA entry is used at Medium and High effort.">
                      Default tier
                    </span>
                  )}
                </span>
                {m.takeaway && <span className="takeaway">{m.takeaway}</span>}
              </th>
              {categoryKeys.map((key) => (
                <td key={key}><StarRating score={m.tiers[tier]?.[key]} /></td>
              ))}
              <td className="num" title={m.pricing.blended_per_m != null ? `Blended (3:1): ${money(m.pricing.blended_per_m)}` : undefined}>
                {money(m.pricing.input_per_m)} / {money(m.pricing.output_per_m)}
              </td>
              <td className="num">{m.speed.tok_per_s != null ? `${Math.round(m.speed.tok_per_s)} tok/s` : "—"}</td>
              <td className="num">{m.speed.ttft_s != null ? `${m.speed.ttft_s.toFixed(2)}s` : "—"}</td>
              <td className="num">{formatContext(m.context_length)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
