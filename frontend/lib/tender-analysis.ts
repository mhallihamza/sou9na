export type AnalysisSource = {
  filename?: string | null;
  pages?: string | number | null;
  article?: string | null;
  excerpt?: string | null;
};

export type EvidenceVersion = {
  version_id: string;
  title: string;
  document_type: string;
  expiry_date?: string | null;
  validity?: string;
};

export type AnalysisReview = {
  correction?: string | null;
  verified_source: boolean;
  evidence_version?: string | null;
  checked_evidence: boolean;
  reference_proofs?: Array<{version_id: string; amount_mad: string; public_issuer: boolean}>;
};

export type RequirementState = "satisfied" | "not_satisfied" | "missing" | "verify" | "not_applicable";

export type TenderRequirement = {
  key: string;
  category: string;
  description: string;
  original: string;
  mandatory: boolean | null;
  lot: number | null;
  source: AnalysisSource;
  confidence: "high" | "limited";
  status?: RequirementState;
  review?: AnalysisReview;
  evidence?: EvidenceVersion[];
  document_type?: string | null;
  stage?: string;
  profile_signal?: boolean;
  matching_profile_codes?: string[];
  references_matched?: number | null;
  reference_minimum_mad?: string | null;
  reference_threshold?: { minimum_count: number; estimate_percent: number; public_issuer: boolean } | null;
};

export type TenderAssessment = {
  eligibility: "eligible" | "potentially_eligible" | "not_eligible";
  source_revision: string;
  fingerprint: string;
  created_at: string;
  lot: number;
  incomplete: boolean;
  tender: { title: string; buyer?: string; reference: string; opening?: string | null; opening_source?: AnalysisSource;
    deadline?: string | null; deadline_time?: string | null; documents: Array<{ filename: string; readable: boolean; has_pages: boolean }> };
  requirements: TenderRequirement[];
  informational: TenderRequirement[];
  risks: Array<{ code: string; severity: string; description?: string; source?: AnalysisSource; excerpt?: string;
    limit?: string; value?: string; date?: string; requirement_key?: string }>;
  ai: { status: string; findings: Array<{ locator: string; quote: string; action: string; source: AnalysisSource }> };
  vault_evidence: EvidenceVersion[];
};

export type AnalysisResult = { analysis: TenderAssessment | null; stale: boolean };
