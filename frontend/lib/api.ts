import type {
  ChatResponse,
  CompanyDocument,
  CompanyDocumentDetails,
  CompanyProfile,
  DashboardResponse,
  OpportunityDetail,
  Status,
} from "./types";
import { clearAuth, getAuth } from "../app/lib";
import { loginHref } from "./session-destination";
import type { AnalysisResult, AnalysisReview } from "./tender-analysis";

// Vide = même origine (le rewrite Next /api/* -> FastAPI). En local on peut
// aussi viser directement http://127.0.0.1:8000 via .env.local.
const BASE_URL = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");

export const COMPANY_ID =
  process.env.NEXT_PUBLIC_COMPANY_ID || "EXPLEO-IT-001";

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authorization(),
      ...(init?.headers || {}),
    },
  });
  if (!response.ok) {
    if (response.status === 401) handleUnauthorized();
    let detail = `Erreur ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // réseau / HTML
    }
    throw new Error(detail);
  }
  return response.status === 204 ? undefined as T : (await response.json()) as T;
}

function authorization(): Record<string, string> {
  const auth = getAuth();
  return auth ? { Authorization: `Bearer ${auth.token}` } : {};
}

function handleUnauthorized() {
  clearAuth();
  if (typeof window !== "undefined" && window.location.pathname !== "/login") {
    window.location.replace(loginHref(window.location.pathname, window.location.search));
  }
}

function params(values: Record<string, string | number | boolean | undefined | null>) {
  const query = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      query.set(key, String(value));
    }
  });
  const encoded = query.toString();
  return encoded ? `?${encoded}` : "";
}

async function download(path: string, name: string, method = "GET") {
  const blob = await fetchFile(path, method);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function fetchFile(path: string, method: string, signal?: AbortSignal) {
  const response = await fetch(`${BASE_URL}${path}`, { method, headers: authorization(), signal });
  if (!response.ok) {
    if (response.status === 401) handleUnauthorized();
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `Téléchargement indisponible (${response.status}).`);
  }
  return response.blob();
}

export const api = {
  tenderAnalysis(reference: string, lot: number, signal?: AbortSignal) {
    return request<AnalysisResult>(`/api/tender-analysis${params({reference,lot})}`, {cache:"no-store",signal});
  },
  runTenderAnalysis(reference: string, lot: number, use_ai: boolean, language: "fr"|"ar") {
    return request<AnalysisResult>("/api/tender-analysis/run", {method:"POST",body:JSON.stringify({reference,lot,use_ai,language})});
  },
  reviewTenderRequirement(reference: string, lot: number, source_revision: string, requirement_key: string, review: AnalysisReview) {
    return request<AnalysisResult>("/api/tender-analysis/review", {method:"PUT",body:JSON.stringify({reference,lot,source_revision,requirement_key,...review})});
  },
  sourceFile(reference: string, filename: string, signal?: AbortSignal) {
    return fetchFile(`/api/opportunity-archive${params({ reference, filename })}`, "POST", signal);
  },
  profile() {
    return request<CompanyProfile>("/api/profile", { cache: "no-store" });
  },
  accountCredentials(input: {current_password:string; phone?:string; new_password?:string}) {
    return request<{sign_in_required:boolean}>("/api/account/credentials", {method:"PATCH",body:JSON.stringify(input)});
  },
  requestAccountEmail(input: {email:string;current_password:string;language:"fr"|"ar"}) {
    return request<{email:string}>("/api/account/email/request", {method:"POST",body:JSON.stringify(input)});
  },
  confirmAccountEmail(code:string) {
    return request<{sign_in_required:boolean}>("/api/account/email/confirm", {method:"POST",body:JSON.stringify({code})});
  },
  updateDigestChannels(channels:{channel_email:boolean;channel_whatsapp:boolean}) {
    return request<typeof channels>("/api/account/digest-channels", {method:"PUT",body:JSON.stringify(channels)});
  },

  sectors() {
    return request<{ code: string; label_fr: string; label_ar: string }[]>("/api/sectors");
  },

  updateProfile(profile: Partial<CompanyProfile>) {
    return request<CompanyProfile>("/api/profile", { method: "PATCH", body: JSON.stringify(profile) });
  },

  profileDocuments() {
    return request<CompanyDocument[]>("/api/profile/documents", { cache: "no-store" });
  },

  uploadProfileDocument(document: CompanyDocumentDetails & { filename: string; content_base64: string }) {
    return request<CompanyDocument>("/api/profile/documents", { method: "POST", body: JSON.stringify(document) });
  },

  updateProfileDocument(digest: string, details: CompanyDocumentDetails) {
    return request<CompanyDocument>(`/api/profile/documents/${encodeURIComponent(digest)}`, {
      method: "PATCH", body: JSON.stringify(details),
    });
  },

  downloadProfileDocument(document: CompanyDocument) {
    return download(`/api/profile/documents/${encodeURIComponent(document.sha256)}`, document.filename);
  },

  deleteProfileDocument(digest: string) {
    return request<void>(`/api/profile/documents/${encodeURIComponent(digest)}`, { method: "DELETE" });
  },

  opportunityDocument(reference: string) {
    return request<{ url: string }>(`/api/opportunity-document${params({ reference })}`);
  },

  opportunityDetail(reference: string, signal = AbortSignal.timeout(25_000)) {
    return request<OpportunityDetail>(`/api/opportunity-detail${params({ reference })}`, { signal });
  },

  downloadArchive(reference: string) {
    const name = reference.replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 100);
    return download(`/api/opportunity-archive${params({ reference })}`, `dce-${name}.zip`, "POST");
  },

  async downloadReport(reference: string): Promise<void> {
    const name = reference.replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 60);
    return download(`/api/opportunity-report${params({ reference })}`, `sou9na-rapport-${name}.pdf`);
  },

  dashboard(companyId?: string, date?: string) {
    return request<DashboardResponse>(
      `/api/dashboard${params({ company_id: companyId, date })}`,
      { signal: AbortSignal.timeout(25_000) },
    );
  },

  chat(message: string, companyId?: string, date?: string,
    context?: {reference?:string; lot?:number; language?:"fr"|"ar"}) {
    return request<ChatResponse>(
      `/api/chat${params({ message, company_id: companyId, date, ...context })}`,
      { method: "POST" },
    );
  },

  save(companyId: string, reference: string, saved: boolean) {
    return request<{ reference: string; saved: boolean }>(
      `/api/opportunity-save${params({
        reference,
        company_id: companyId,
        saved,
      })}`,
      { method: "POST" },
    );
  },

  update(
    companyId: string,
    reference: string,
    statut?: Status,
    note?: string,
  ) {
    return request<{ reference: string }>(
      `/api/opportunity-follow-up${params({ company_id: companyId, reference })}`,
      { method: "PATCH", body: JSON.stringify({ statut: statut ? statusToBackend(statut) : undefined, note }) },
    );
  },

  prospect(payload: Record<string, unknown>) {
    return request<{ succes: boolean }>("/api/prospects", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
};

function statusToBackend(status: Status): string {
  if (status === "prep") return "envoye";
  if (status === "submitted") return "gagne";
  if (status === "lost") return "perdu";
  return "a_etudier";
}
