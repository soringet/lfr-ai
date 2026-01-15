"use client";
import { useState } from "react";
import { apiBase } from "@/lib/apiBase";

type Citation = {
  id: string;
  score?: number;
  source?: string;
  uri?: string;
  text: string;
  span?: { start: number; end: number };
};

type RagResponse = {
  answer: string;
  citations: Citation[];
  debug?: any;
};

function toRagResponse(payload: any): RagResponse {
  if (!payload) return { answer: "", citations: [] };
  if (payload.answer || payload.citations) {
    return {
      answer: payload.answer || "",
      citations: Array.isArray(payload.citations) ? payload.citations : [],
      debug: payload.debug,
    };
  }
  if (Array.isArray(payload.hits)) {
    return {
      answer: payload.summary || "",
      citations: payload.hits.map((h: any, idx: number) => ({
        id: h.id ? String(h.id) : (h.source ? `${h.source}-${idx}` : `hit-${idx}`),
        score: h.rerank_score ?? h.score,
        source: h.source,
        uri: h.uri || (h.source ? `${apiBase()}/files/get?key=${encodeURIComponent(h.source)}` : undefined),
        text: h.quote || h.text || "",
      })),
      debug: { hits: payload.hits.length },
    };
  }
  return {
    answer: "",
    citations: [],
    debug: payload,
  };
}

export default function RagPage() {
  const [q, setQ] = useState("");
  const [topK, setTopK] = useState(6);
  const [useReranker, setUseReranker] = useState(true);
  const [wfQuery, setWfQuery] = useState("");
  const [wfNum, setWfNum] = useState(2);
  const [wfSource, setWfSource] = useState<"arxiv" | "osti">("arxiv");
  const [wfIngest, setWfIngest] = useState(true);
  const [wfJob, setWfJob] = useState<string | null>(null);
  const [wfErr, setWfErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [resp, setResp] = useState<RagResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  const pollStatus = async (id: string) => {
    const started = Date.now();
    while (Date.now() - started < 60000) {
      const statusRes = await fetch(`${apiBase()}/jobs/${id}/status`);
      if (!statusRes.ok) throw new Error(`Status HTTP ${statusRes.status}`);
      const status = await statusRes.json();
      if (status.status === "done" && status.result) {
        return status.result;
      }
      if (status.status === "error") {
        throw new Error(status.error || "Job failed");
      }
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
    throw new Error("Job timeout (60s limit) - te rog încearcă din nou");
  };

  const ask = async () => {
    setLoading(true);
    setErr(null);
    setResp(null);
    setJobId(null);
    try {
      const r = await fetch(`${apiBase()}/rag/query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: q, top_k: topK, reranker: useReranker }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      if (data.answer || data.citations) {
        setResp(toRagResponse(data));
        return;
      }
      if (data.job_id) {
        setJobId(data.job_id);
        const result = await pollStatus(data.job_id);
        setResp(toRagResponse(result));
        return;
      }
      throw new Error("Răspuns necunoscut de la API");
    } catch (e: any) {
      setErr(e?.message || "Request failed");
    } finally {
      setLoading(false);
    }
  };

  const fetchWeb = async () => {
    setWfErr(null);
    setWfJob(null);
    try {
      const r = await fetch(`${apiBase()}/web/fetch`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: wfQuery,
          num_results: wfNum,
          source: wfSource,
          ingest: wfIngest,
        }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      if (data.job_id) setWfJob(data.job_id);
    } catch (e: any) {
      setWfErr(e?.message || "Request failed");
    }
  };

  return (
    <main style={{ maxWidth: 960, margin: "24px auto", padding: "0 16px" }}>
      <h1>RAG Answer</h1>
      <p>Pune o întrebare. Răspunsul va include citări exacte.</p>

      <div style={{ display: "grid", gap: 8, gridTemplateColumns: "1fr auto auto auto" }}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Întrebare despre LFR / ALFRED / materiale / parametri..."
          style={{ padding: 10, border: "1px solid #ddd", borderRadius: 8 }}
        />
        <input
          type="number"
          min={1}
          value={topK}
          onChange={(e) => setTopK(Number(e.target.value))}
          title="Top-K initial"
          style={{ width: 80, padding: 10, border: "1px solid #ddd", borderRadius: 8 }}
        />
        <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <input type="checkbox" checked={useReranker} onChange={(e) => setUseReranker(e.target.checked)} />
          Reranker
        </label>
        <button onClick={ask} disabled={loading} style={{ padding: "10px 14px" }}>
          {loading ? "..." : "Ask"}
        </button>
      </div>

      <section style={{ marginTop: 18, padding: 12, border: "1px solid #eee", borderRadius: 8 }}>
        <h3 style={{ margin: "0 0 8px 0" }}>Fetch surse științifice (arXiv/OSTI)</h3>
        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "1.6fr 0.6fr 0.6fr auto" }}>
          <input
            value={wfQuery}
            onChange={(e) => setWfQuery(e.target.value)}
            placeholder="Căutare ex: lead fast reactor safety"
            style={{ padding: 10, border: "1px solid #ddd", borderRadius: 8 }}
          />
          <input
            type="number"
            min={1}
            max={10}
            value={wfNum}
            onChange={(e) => setWfNum(Number(e.target.value))}
            title="Număr rezultate"
            style={{ padding: 10, border: "1px solid #ddd", borderRadius: 8 }}
          />
          <select
            value={wfSource}
            onChange={(e) => setWfSource(e.target.value as "arxiv" | "osti")}
            style={{ padding: 10, border: "1px solid #ddd", borderRadius: 8 }}
          >
            <option value="arxiv">arXiv</option>
            <option value="osti">OSTI</option>
          </select>
          <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={wfIngest} onChange={(e) => setWfIngest(e.target.checked)} />
            Ingest to RAG
          </label>
        </div>
        <div style={{ marginTop: 8, display: "flex", gap: 8 }}>
          <button onClick={fetchWeb} style={{ padding: "8px 12px" }}>
            Trimite job webfetch
          </button>
          {wfJob && <span style={{ color: "#555" }}>Job: {wfJob}</span>}
          {wfErr && <span style={{ color: "#b00" }}>{wfErr}</span>}
        </div>
      </section>

      {err && (
        <div style={{ marginTop: 12, color: "#b00", border: "1px solid #f3c2c2", padding: 12, borderRadius: 8 }}>
          {err}
        </div>
      )}
      {jobId && !resp && !err && (
        <div style={{ marginTop: 12, color: "#555", border: "1px solid #d0d0d0", padding: 12, borderRadius: 8 }}>
          Job în curs: {jobId}
        </div>
      )}

      {resp && (
        <section style={{ marginTop: 20 }}>
          <h3>Answer</h3>
          <div
            style={{
              whiteSpace: "pre-wrap",
              background: "#fafafa",
              border: "1px solid #eee",
              borderRadius: 8,
              padding: 12,
            }}
          >
            {resp.answer}
          </div>

          <h3 style={{ marginTop: 16 }}>Citations</h3>
          {resp.citations.length === 0 ? (
            <p>Nicio citare găsită.</p>
          ) : (
            <ul style={{ display: "grid", gap: 10, paddingLeft: 18 }}>
              {resp.citations.map((c) => (
                <li key={c.id} style={{ background: "#f8fbff", border: "1px solid #e1e9f8", borderRadius: 8, padding: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
                    <div>
                      <strong>{c.source || c.uri || c.id}</strong>{" "}
                      {typeof c.score === "number" && <span style={{ opacity: 0.7 }}> (score: {c.score.toFixed(3)})</span>}
                    </div>
                    {c.uri && (
                      <a href={c.uri} target="_blank" rel="noreferrer">
                        Open
                      </a>
                    )}
                  </div>
                  <blockquote style={{ margin: "8px 0 0 0", paddingLeft: 8, borderLeft: "3px solid #cfe2ff" }}>
                    {c.text}
                  </blockquote>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </main>
  );
}
