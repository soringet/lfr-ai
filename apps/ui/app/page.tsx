"use client";
import { useState } from "react";
import { apiPost } from "../lib/api";

export default function Home() {
  const [q, setQ] = useState("");
  const [refObj, setRefObj] = useState("tables/lfr_parameters.csv");
  const [synObj, setSynObj] = useState("");
  const [resp, setResp] = useState<any>(null);

  const call = async (path: string, body: any) => {
    const r = await apiPost<{ enqueued: boolean; job_id: string }>(path, body);
    setResp(r);
  };

  return (
    <main style={{ maxWidth: 900, margin: "24px auto", padding: "0 16px" }}>
      <h1>LFR-AI Console</h1>
      <p>Type a URL to ingest or a question to query RAG. Use the quick actions below.</p>

      <h3>Quick Input</h3>
      <input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="url or question"
        style={{ width: "100%", padding: 10, border: "1px solid #ddd", borderRadius: 8 }}
      />

      <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
        <button onClick={() => call("/ingest/start", { source: "generic", url: q })}>Ingest URL</button>
        <button onClick={() => call("/rag/query", { query: q, top_k: 6 })}>RAG Query</button>

        {/* RAG Answer page */}
        <a href="/rag">
          <button>RAG Answer</button>
        </a>

        {/* Serving (model inference UI) */}
        <a href="/serve">
          <button>Serving</button>
        </a>

        {/* Metrics (OpenMC metrics viewer) */}
        <a href="/metrics">
          <button>Metrics</button>
        </a>

        <button
          onClick={() =>
            call("/normalization/start", { config_path: "/app/configs/normalization/schema_map.yaml" })
          }
        >
          Normalization
        </button>
        <button onClick={() => call("/curation/start", { config_path: "/app/configs/curation/curation.yaml" })}>
          Curation
        </button>
        <button
          onClick={() =>
            call("/synthdata/start", { config_path: "/app/configs/synthdata/gaussian_copula.yaml" })
          }
        >
          SynthData
        </button>
        <button
          onClick={() =>
            call("/simulation/submit", { config_path: "/app/configs/simulation/openmc_campaign.yaml" })
          }
        >
          Simulation
        </button>
        <button onClick={() => call("/training/start", { config_path: "/app/configs/training/training.yaml" })}>
          Start Training
        </button>
        <button onClick={() => call("/eval/start", { config_path: "/app/configs/eval/eval.yaml" })}>
          Eval RAG & QA
        </button>
      </div>

      {/* Quick access to Job Monitor */}
      <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>
        <a href="/jobs">
          <button>Job Monitor</button>
        </a>
      </div>

      <h3 style={{ marginTop: 16 }}>Data Quality</h3>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <input
          value={refObj}
          onChange={(e) => setRefObj(e.target.value)}
          placeholder="reference (processed) object"
          style={{ flex: 1, minWidth: 260, padding: 10, border: "1px solid #ddd", borderRadius: 8 }}
        />
        <input
          value={synObj}
          onChange={(e) => setSynObj(e.target.value)}
          placeholder="synthetic object path"
          style={{ flex: 1, minWidth: 260, padding: 10, border: "1px solid #ddd", borderRadius: 8 }}
        />
        <button onClick={() => call("/dq/start", { reference_object: refObj, synthetic_object: synObj })}>
          Run DQ
        </button>
      </div>

      {resp && (
        <pre style={{ background: "#fafafa", padding: 12, borderRadius: 8, marginTop: 16 }}>
          {JSON.stringify(resp, null, 2)}
        </pre>
      )}
    </main>
  );
}
