export type RuleKind =
  | 'required_text'
  | 'forbidden_text'
  | 'min_words'
  | 'required_section'
  | 'pattern'
  | 'ai_review';
export interface Rule {
  id: string;
  name: string;
  description: string;
  kind: RuleKind;
  value: string;
  weight: number;
  critical: boolean;
  enabled: boolean;
}
export interface Policy {
  name: string;
  threshold: number;
  revision: number;
  rules: Rule[];
  updated_at: string;
  source_document?: PolicySource | null;
}
export interface PolicySource {
  id: string;
  title: string;
  filename: string | null;
  file_type: string;
  text: string;
  word_count: number;
  created_at: string;
}
export interface PolicyPreview {
  id: string;
  base_revision: number;
  name: string;
  threshold: number;
  rules: Rule[];
  source_document: PolicySource;
  warnings: string[];
  requires_ai: boolean;
  created_at: string;
}
export interface RuleResult {
  rule_id: string;
  name: string;
  kind: RuleKind;
  weight: number;
  critical: boolean;
  status: 'pass' | 'fail' | 'unverified';
  evidence: string;
  suggestion: string;
  matched_excerpt: string | null;
}
export interface Evaluation {
  id: string;
  document_revision: number;
  policy_revision: number;
  score: number | null;
  status?: 'complete' | 'incomplete';
  counts?: { passed: number; failed: number; unverified: number };
  threshold: number;
  passed: boolean;
  summary: string;
  results: RuleResult[];
  evaluated_at: string;
  engine: 'rules' | 'ai-assisted';
}
export interface DocumentRecord {
  id: string;
  title: string;
  filename: string | null;
  file_type: string;
  status: 'draft' | 'awaiting_review' | 'needs_changes' | 'ready' | 'ingested';
  score: number | null;
  text: string;
  word_count: number;
  created_at: string;
  updated_at: string;
  revision: number;
  policy_revision: number | null;
  evaluation: Evaluation | null;
  ingested_at: string | null;
  is_sample: boolean;
}
export interface Activity {
  id: string;
  action: string;
  document_id: string | null;
  title: string;
  detail: string;
  created_at: string;
}
export interface Suggestion {
  text: string;
  changes: string[];
  engine: 'rules' | 'ai';
  warnings: string[];
}
export interface SearchResult {
  id: string;
  document_id: string;
  title: string;
  excerpt: string;
  score: number;
  chunk_index: number;
}
export interface SearchResponse {
  results: SearchResult[];
  answer: string | null;
  engine: 'retrieval' | 'ai';
  message: string;
}
export interface Settings {
  ai_enabled: boolean;
  ai_model: string | null;
  ai_provider?: 'gemini' | 'openai-compatible';
  auth_required: boolean;
  manager_key_required: boolean;
  max_upload_mb: number;
  supported_formats: string[];
  storage: string;
  mode: 'development' | 'production';
}
export interface AIConnection {
  status: 'connected';
  model: string;
  message: string;
  provider?: 'gemini' | 'openai-compatible';
}
export interface Library {
  document_count: number;
  chunk_count: number;
  documents: DocumentRecord[];
}
