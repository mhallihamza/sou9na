import { getAuth } from "../app/lib";

const base = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");

async function send(path: string, method = "GET", body?: unknown, idempotency?: string, ticket?: string) {
  const auth = getAuth();
  const response = await fetch(`${base}/api/preparation${path}`, {
    method, cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...(auth ? { Authorization: `Bearer ${auth.token}` } : {}),
      ...(idempotency ? { "Idempotency-Key": idempotency } : {}),
      ...(ticket ? { "X-Vault-Ticket": ticket } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : `Données indisponibles (${response.status}).`);
  }
  return response;
}

export async function preparation<T>(path: string, method = "GET", body?: unknown, idempotent = false): Promise<T> {
  const response = await send(path, method, body, idempotent ? window.crypto.randomUUID() : undefined);
  return response.status === 204 ? undefined as T : await response.json() as T;
}

async function preparationFile(path: string, exporting = false) {
  const vault = path.startsWith("/vault/versions/");
  const grant = vault ? await preparation<{url:string}>(path+"-link","POST") : undefined;
  const ticket = grant?.url.split("#")[1];
  return send(path, exporting ? "POST" : "GET", undefined, exporting ? window.crypto.randomUUID() : undefined,ticket);
}

export async function preparationPdfPreview(version: string) {
  const response = await preparationFile(`/vault/versions/${encodeURIComponent(version)}/download`);
  const blob = await response.blob();
  if (blob.type !== "application/pdf") throw new Error("Aperçu PDF indisponible.");
  return URL.createObjectURL(blob);
}

export async function preparationDownload(path: string, name: string, exporting = false) {
  const response = await preparationFile(path, exporting);
  const url = URL.createObjectURL(await response.blob());
  const link = window.document.createElement("a");
  link.href = url;
  link.download = name;
  window.document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
