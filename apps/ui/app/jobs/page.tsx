"use client";
import { useEffect, useState } from "react";

type Job = {
  job_id: string;
  status: "enqueued" | "running" | "done" | "error" | "unknown";
  ts_enqueued?: number;
  ts_started?: number;
  ts_done?: number;
  ts_error?: number;
  result?: any;
  error?: string;
  payload?: any;
};

function jobsApiBases() {
  const seen = new Set<string>();
  const push = (value?: string) => {
    if (!value || seen.has(value)) return;
    seen.add(value);
  };
  const env = process.env.NEXT_PUBLIC_API_URL;
  if (typeof window === "undefined") {
    push(env || "http://api:8080");
  } else {
    if (env && !/https?:\/\/api(?::|$)/.test(env)) {
      push(env);
    }
    if (window.location?.origin) {
      push(window.location.origin);
      push(window.location.origin.replace(/:\d+$/, ":8080"));
    }
    push("http://localhost:8080");
  }
  push("http://api:8080");
  return Array.from(seen);
}

export default function JobsPage() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    let lastError: unknown = null;
    for (const base of jobsApiBases()) {
      try {
        const res = await fetch(`${base}/jobs/recent`, { cache: "no-store" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        setJobs(data);
        setLoading(false);
        return;
      } catch (err) {
        lastError = err;
      }
    }
    setError(lastError instanceof Error ? lastError.message : "Job API unavailable");
    setLoading(false);
  }

  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  return (
    <main style={{ maxWidth: 1000, margin: "24px auto", padding: "0 16px" }}>
      <h1>Job Monitor</h1>
      <p>Auto-refresh every 3s {loading ? "… loading..." : ""}</p>
      {error && (
        <div
          style={{
            marginBottom: 12,
            padding: 10,
            border: "1px solid #f5c2c7",
            background: "#fdecef",
            borderRadius: 8,
            color: "#a4001c",
          }}
        >
          Failed to load jobs: {error}
        </div>
      )}
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            <th style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>Job ID</th>
            <th style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>Status</th>
            <th style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>Payload</th>
            <th style={{ textAlign: "left", borderBottom: "1px solid #ddd" }}>Result/Error</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((j) => (
            <tr key={j.job_id}>
              <td style={{ padding: "8px 4px" }}>
                <a href={`/jobs/${encodeURIComponent(j.job_id)}`} style={{ color: "#0070f3", textDecoration: "underline" }}>
                  {j.job_id}
                </a>
              </td>
              <td style={{ padding: "8px 4px" }}>
                <span
                  style={{
                    padding: "2px 8px",
                    borderRadius: 12,
                    background:
                      j.status === "done"
                        ? "#e7f8ec"
                        : j.status === "running"
                        ? "#eaf2ff"
                        : j.status === "error"
                        ? "#fdeaea"
                        : "#f7f7f7",
                    border: "1px solid #ddd",
                  }}
                >
                  {j.status}
                </span>
              </td>
              <td style={{ padding: "8px 4px" }}>
                <code style={{ fontSize: 12 }}>{JSON.stringify(j.payload)}</code>
              </td>
              <td style={{ padding: "8px 4px" }}>
                {j.status === "error" ? (
                  <code style={{ color: "#b00", fontSize: 12 }}>{j.error}</code>
                ) : (
                  <code style={{ fontSize: 12 }}>{JSON.stringify(j.result)}</code>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
