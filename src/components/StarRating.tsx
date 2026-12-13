import type { CategoryScore } from "../types";

export default function StarRating({ score }: { score: CategoryScore | undefined }) {
  if (!score || score.stars === null) {
    return <span className="stars-empty" aria-label="No data">—</span>;
  }
  const pct = Math.max(0, Math.min(100, (score.stars / 5) * 100));
  return (
    <span className="rating">
      <span className="stars" role="img" aria-label={`${score.stars.toFixed(1)} out of 5 stars`}>
        <span className="stars-track" aria-hidden="true">★★★★★</span>
        <span className="stars-fill" aria-hidden="true" style={{ width: `${pct}%` }}>★★★★★</span>
      </span>
      <span className="rating-value">{score.stars.toFixed(1)}</span>
      {score.partial && (
        <span className="badge" tabIndex={0}
          title={`Missing: ${(score.missing_metrics ?? []).join(", ") || "some metrics"}. The score averages the metrics available.`}>
          Partial data
        </span>
      )}
    </span>
  );
}
