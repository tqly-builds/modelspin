import { useId } from "react";
import type { Category } from "../types";

export default function CategoryTooltip({ category }: { category: Category }) {
  const id = useId();
  return (
    <span className="tip">
      <button type="button" className="tip-trigger" aria-describedby={id} aria-label={`About ${category.label}`}
        onClick={(e) => e.stopPropagation()}>
        i
      </button>
      <span role="tooltip" id={id} className="tip-body">
        <span className="tip-heading">What it answers</span>
        <span className="tip-text">{category.answers}</span>
        <span className="tip-heading">Underlying metrics</span>
        <span className="tip-list">
          {category.metrics.map((m) => <span key={m}>{m}</span>)}
          {category.metrics_unavailable?.map((m) => (
            <span key={m} className="tip-unavailable">{m} (no data this month)</span>
          ))}
        </span>
      </span>
    </span>
  );
}
