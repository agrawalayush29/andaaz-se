export type JobStatus =
  | "UPLOAD_PENDING" | "UPLOADED" | "QUEUED" | "TRANSCRIBING" | "EXTRACTING"
  | "VALIDATING" | "NEEDS_CLARIFICATION" | "COMPLETED" | "FAILED" | "CANCELLED";

export type Certainty = "explicit" | "inferred" | "visual" | "estimated" | "user_confirmed" | "unknown";
export type QuantityKind = "exact" | "range" | "vague" | "unknown";

export interface Quantity {
  text: string;
  kind: QuantityKind;
  value: string | null;
  value_max: string | null;
  unit: string | null;
  unit_ambiguous: boolean;
  vague_reason: string | null;
}

export interface Ingredient {
  ingredient_id: string;
  name_original: string;
  name_romanized: string | null;
  name_normalized: string;
  quantity: Quantity;
  certainty: Certainty;
  evidence_ids: string[];
  requires_confirmation: boolean;
}

export interface Step {
  step_id: string;
  sequence: number;
  instruction_original: string;
  instruction_romanized: string | null;
  instruction_normalized: string;
  cues: string[];
  duration_text: string | null;
  evidence_ids: string[];
  certainty: Certainty;
  requires_confirmation: boolean;
}

export interface Evidence {
  evidence_id: string;
  type: "transcript" | "image" | "user";
  segment_ids: string[];
  start_ms: number | null;
  end_ms: number | null;
  url?: string;
}

export interface Clarification {
  clarification_id: string;
  field_path: string;
  question: string;
  proposed_interpretation: string | null;
  user_answer: string | null;
  confirmed_at: string | null;
  previous_value: string | null;
}

export interface Recipe {
  recipe_id: string;
  job_id: string | null;
  title: string;
  description: string | null;
  source_language: string;
  servings: number | null;
  total_time_text: string | null;
  equipment: string[];
  ingredients: Ingredient[];
  steps: Step[];
  evidence: Evidence[];
  clarifications: Clarification[];
  processing: { model_id: string | null; prompt_version: string; source: string; processed_at: string } | null;
  version: number;
  created_at: string;
  updated_at: string;
  audio_url: string | null;
}

export interface Segment { segment_id: string; start_ms: number; end_ms: number; text: string; confidence: number | null }
export interface Transcript { language_code: string; segments: Segment[]; source: string }

export interface JobView {
  job_id: string;
  status: JobStatus;
  recipe_id: string | null;
  error_code: string | null;
}

export interface RecipeSummary { recipe_id: string; title: string; updated_at: string; version: number; open_clarifications: number }

export interface ScaledIngredient {
  ingredient_id: string;
  name: string;
  result: { original: Quantity; scaled_value: string | null; scaled_value_max: string | null; scaled: boolean; note: string | null };
}
