export type Tier = "medium" | "high";

export interface Category {
  label: string;
  answers: string;
  metrics: string[];
  metrics_unavailable?: string[];
}

export interface CategoryScore {
  stars: number | null;
  partial: boolean;
  missing_metrics?: string[];
}

export interface Model {
  id: string;
  provider: string;
  name: string;
  released_at?: string | null;
  context_length: number | null;
  pricing: { input_per_m: number | null; output_per_m: number | null; cache_read_per_m: number | null; blended_per_m?: number | null };
  speed: { tok_per_s: number | null; ttft_s: number | null };
  takeaway: string;
  single_tier?: boolean;
  tier_sources?: Partial<Record<Tier, string>>;
  tiers: Record<Tier, Record<string, CategoryScore>>;
}

export interface RankingData {
  updated_at: string;
  sample?: boolean;
  categories: Record<string, Category>;
  models: Model[];
}
