export type Lang = "fr" | "ar";
export type ReviewFocus = "lot_scope" | "guarantee_limit" | "blocking" | "budget_limit" | "guarantee_document" |
  "guarantee_profile" | "qualifications" | "technical_proof" | "quantities" | "checklist" | "prepare" | "costing";
export type Verdict = "go" | "study" | "nogo";
export type Status = "study" | "prep" | "submitted" | "lost";

export type CompanyProfile = {
  name: string;
  email?: string | null;
  phone?: string | null;
  channel_email?: boolean;
  channel_whatsapp?: boolean;
  sectors: string[];
  regions: string[];
  keywords: string[];
  size: string;
  max_guarantee: number | null;
  budget_min: number | null;
  budget_max: number | null;
  certifications: string[];
  qualification: string | null;
  experience_years: number | null;
  ice?: string | null;
  rc?: string | null;
  if_fiscal?: string | null;
  cnss_number?: string | null;
};

export type CompanyDocumentType = "cnss" | "fiscal" | "rc" | "ice" | "qualification" |
  "certification" | "reference" | "authority" | "financial" | "insurance" | "other";

export type CompanyDocumentDetails = {
  document_type: CompanyDocumentType;
  issued_on: string | null;
  expires_on: string | null;
};

export type CompanyDocument = CompanyDocumentDetails & {
  sha256: string;
  filename: string;
  uploaded_at: string;
};

export type Breakdown = {
  secteur: number;
  keywords: number;
  region: number;
  size: number;
  history: number;
  caution?: number;
  delai?: number;
};

export type Citation = {
  constat?: string;
  reference?: string;
  article?: string;
  pages?: string;
};

export type OpportunityLot = {
  number: number;
  title?: string | null;
  estimate_mad?: number | null;
  guarantee_mad?: number | null;
  execution?: { days: number | null; label: string; starts_from?: string | null } | null;
  match_score?: number | null;
  sector_status?: "relevant" | "outside_sector" | "unknown";
  verdict?: Verdict;
  decision_reason?: string;
  documented_risks?: { field: string; text: string }[];
  qualification_source?: { filename: string; article?: string; pages?: string | number } | null;
  evidence_gaps?: Array<"quantities" | "checklist">;
  confidence?: string | null;
  factors?: Record<string, number | string | object>;
  budget_status?: string;
  guarantee_status?: string;
  conflicts?: string[];
  sources?: Record<string, Array<{ document?: string; page?: number; article?: string }>>;
};

export type Opportunity = {
  official_title?: string;
  review?: {
    focus: ReviewFocus;
    budget_min: number | null;
    budget_max: number | null;
    guarantee_limit: number | null;
    historical: boolean;
    calculated_at?: string | null;
    budget_status?: string | null;
    guarantee_status?: string | null;
    qualification_status?: string | null;
  };
  id: string;
  source_ref: string;
  title: Record<Lang, string>;
  card_title?: string;
  buyer: Record<Lang, string>;
  city: string;
  sector: string;
  opportunity_type: "appel_offres" | "bon_commande" | "consultation";
  deadline: string;
  deadline_time?: string | null;
  publication_time?: string | null;
  publication_date?: string | null;
  amount: number | null;
  guarantee: number | null;
  guarantee_status?: string | null;
  match_score: number | null;
  multi_lot?: boolean;
  lots?: OpportunityLot[];
  best_lot?: number | null;
  budget_status?: string | null;
  decision_reason?: string;
  evidence_gaps?: OpportunityLot["evidence_gaps"];
  verdict: Verdict;
  risks: string[];
  reasons: string[];
  recommendations?: string[];
  advice?: string;
  breakdown: Breakdown;
  confidence: "faible" | "moyen" | "eleve";
  source_preuve: string;
  citation: Citation | null;
  saved: boolean;
  status: Status;
  note: string;
  url: string | null;
  is_new: boolean;
};

export type OpportunityAction = {
  status: "published" | "document" | "verify" | "decision" | "risk" | "recommendation";
  category?: string;
  lot?: number | null;
  title: string;
  action: string;
  excerpt?: string;
  article_count?: number | null;
  reference_requirement?: {
    minimum_count: number;
    estimate_percent: number;
    public_issuer: boolean;
    details_required: boolean;
  };
  technical_delivery?: {
    office: boolean;
    at_opening: boolean;
    sealed: boolean;
    per_article: boolean;
    marking_details: boolean;
    office_receipt: boolean;
    prior_working_day: boolean;
  } | null;
  delivery_notice?: { office_address?: string; planning_date?: string };
  electronic_submission?: { signature: boolean; receipt: boolean };
  penalty?: {
    daily_rate: number | null;
    daily_unit: "‰" | "%" | null;
    cap_percent: number | null;
    calendar_days: boolean;
    contract_amount: boolean;
    global_delay_only: boolean;
    termination_at_cap: boolean;
  };
  source: {
    reference: string;
    url?: string | null;
    filename?: string | null;
    article?: string | null;
    pages?: string | number | null;
  };
};

export type OpportunityDetail = {
  company: { company_id: string; nom: string };
  date: string;
  opportunity: Opportunity;
  analysis: {
    priority_source?: { filename?: string | null; article?: string | null; pages?: string | number | null } | null;
    summary: string;
    recommendations: string[];
    advice: string;
    points_to_verify: string[];
    evidence: Citation[];
    actions?: OpportunityAction[];
    score_note?: string | null;
  };
  documents: Array<{
    filename: string;
    doc_type: string;
    statut: string;
    char_count: number;
    sections: number;
    excerpt: string;
  }>;
  sections: Array<{
    numero: string;
    titre: string;
    texte: string;
    pages: string;
    filename: string;
  }>;
};

export type DigestLine = {
  reference: string;
  objet: string;
  organisme?: string;
  match: number;
  remise?: string;
  verdict: string;
  confiance?: string;
  risques?: string[];
  citation?: Citation;
};

export type DashboardResponse = {
  date: string;
  init_status: "ready" | "running" | "error";
  company: {
    company_id: string;
    nom: string;
    secteur: string;
    region: string;
    email: string;
    canaux_optin?: Record<string, boolean>;
  };
  profile: { name: string; sector: string; region: string; missing?: Record<"qualifications" | "budget" | "guarantee", boolean> };
  stats: {
    total: number;
    go: number;
    a_etudier: number;
    no_go: number;
    dossiers_suivis: number;
  };
  opportunities: Opportunity[];
  digest: {
    titre?: string;
    top_matchs?: DigestLine[];
    resume?: string;
    [key: string]: unknown;
  };
  digest_status: string | null;
};

export type ChatResponse = {
  texte: string;
  citation: Citation | null;
  citations?: { reference: string; filename: string; article?: string | null; pages: string | number; excerpt?: string }[];
  hitl: boolean;
  donnees: Record<string, unknown> & {
    reference?: string;
    lot?: number;
    opportunities?: { reference: string; label: string; lot?: number | null }[];
  };
};
