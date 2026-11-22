const base = import.meta.env.VITE_API_URL || "";

function headers(): Headers {
  const value = new Headers({ "Content-Type": "application/json" });
  if (import.meta.env.VITE_API_KEY) value.set("X-API-Key", import.meta.env.VITE_API_KEY);
  return value;
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(base + path, { ...init, headers: headers() });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch {
      detail = await response.text();
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  const type = response.headers.get("content-type") || "";
  if (type.includes("application/json")) return response.json() as Promise<T>;
  return response.text() as Promise<T>;
}

export function latest() {
  return fetch(base + "/api/v1/analysis/latest", { headers: headers() }).then(async (response) => {
    if (response.status === 404) return null;
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  });
}
