"use client";
import { useEffect, useState } from "react";
import { apiBase } from "@/lib/apiBase";

type Adapter = { bucket: string; object: string; last_modified?: string; size?: number };

export default function ServePage() {
  const [adapters, setAdapters] = useState<Adapter[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [prompt, setPrompt] = useState<string>("");
  const [out, setOut] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [loadingAdapters, setLoadingAdapters] = useState(false);

  async function loadAdapters() {
    setLoadingAdapters(true);
    try {
      const r = await fetch(`${apiBase()}/serve/adapters`).then(r=>r.json());
      setAdapters(r.items || []);
      if ((r.items || []).length > 0) {
        setSelected(`${r.items[0].bucket}:${r.items[0].object}`);
      }
    } catch (e) {}
    setLoadingAdapters(false);
  }

  async function loadAdapter() {
    if (!selected) return;
    const [bucket, ...rest] = selected.split(":");
    const object = rest.join(":");
    await fetch(`${apiBase()}/serve/adapter/load`, {
      method: "POST",
      headers: { "Content-Type":"application/json" },
      body: JSON.stringify({ bucket, object })
    }).then(r=>r.json());
  }

  async function generate() {
    setLoading(true);
    setOut("");
    const r = await fetch(`${apiBase()}/serve/generate`, {
      method: "POST",
      headers: { "Content-Type":"application/json" },
      body: JSON.stringify({ prompt, max_new_tokens: 256, temperature: 0.7, top_p: 0.9 })
    }).then(r=>r.json());
    setOut(r.text || "");
    setLoading(false);
  }

  useEffect(()=>{ loadAdapters(); },[]);

  return (
    <main style={{maxWidth:900, margin:"24px auto", padding:"0 16px"}}>
      <h1>Serving Console</h1>

      <section style={{marginTop:12}}>
        <h3>Adapter</h3>
        {loadingAdapters ? <p>Loading adapters...</p> : (
          <div style={{display:"flex", gap:8}}>
            <select value={selected} onChange={e=>setSelected(e.target.value)} style={{flex:1, padding:8}}>
              {adapters.map((a,i)=>(
                <option key={i} value={`${a.bucket}:${a.object}`}>
                  {a.object} {a.last_modified ? `(${a.last_modified})` : ""}
                </option>
              ))}
            </select>
            <button onClick={loadAdapter} disabled={!selected}>Load</button>
          </div>
        )}
      </section>

      <section style={{marginTop:16}}>
        <h3>Prompt</h3>
        <textarea value={prompt} onChange={e=>setPrompt(e.target.value)}
          rows={8} style={{width:"100%", padding:10, border:"1px solid #ddd", borderRadius:8}} placeholder="Write your instruction..."/>
        <div style={{marginTop:8}}>
          <button onClick={generate} disabled={loading || !prompt.trim()}>Generate</button>
        </div>
      </section>

      {out && (
        <section style={{marginTop:16}}>
          <h3>Output</h3>
          <pre style={{whiteSpace:"pre-wrap", background:"#fafafa", padding:12, borderRadius:8}}>{out}</pre>
        </section>
      )}
    </main>
  );
}
