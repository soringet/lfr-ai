function candidateBases(): string[] {
  const seen = new Set<string>();
  const push = (val?: string) => {
    if (!val) return;
    if (!seen.has(val)) seen.add(val);
  };
  if (typeof window !== "undefined" && window.location?.origin) {
    push(window.location.origin);
    push(window.location.origin.replace(/:\d+$/, ":8080"));
  }
  const env = process.env.NEXT_PUBLIC_API_URL;
  push(env);
  push("http://localhost:8080");
  push("http://api:8080");
  return Array.from(seen);
}

export async function apiPost<T>(path: string, body: any): Promise<T> {
  let lastErr: unknown = null;
  for (const base of candidateBases()) {
    try {
      const res = await fetch(`${base}${path}`, {
        method: "POST",
        headers: {"Content-Type":"application/json"},
        body: JSON.stringify(body)
      });
      if (!res.ok) throw new Error(`API error: ${res.status}`);
      return res.json() as Promise<T>;
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr instanceof Error ? lastErr : new Error("API request failed");
}
