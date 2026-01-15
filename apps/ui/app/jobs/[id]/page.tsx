"use client";
import { useEffect, useState } from "react";
import { apiBase } from "@/lib/apiBase";

export default function JobDetail({ params }: any) {
  const jobId = decodeURIComponent(params.id);
  const [status, setStatus] = useState<any>(null);
  const [logs, setLogs] = useState<any[]>([]);

  async function load() {
    try {
      const base = apiBase();
      const s = await fetch(`${base}/jobs/${jobId}/status`).then(r=>r.json());
      const l = await fetch(`${base}/jobs/${jobId}/log`).then(r=>r.json());
      setStatus(s); setLogs(l);
    } catch(e) {}
  }

  useEffect(()=>{
    load();
    const t = setInterval(load, 2000);
    return ()=>clearInterval(t);
  },[jobId]);

  return (
    <main style={{maxWidth:900, margin:"24px auto", padding:"0 16px"}}>
      <h1>Job {jobId}</h1>
      <pre style={{background:"#fafafa", padding:12, borderRadius:8}}>
        {status ? JSON.stringify(status, null, 2) : "loading..."}
      </pre>
      <h3>Logs</h3>
      <div style={{background:"#111", color:"#eee", padding:12, borderRadius:8, fontFamily:"monospace", whiteSpace:"pre-wrap"}}>
        {logs.map((l,i)=>(
          <div key={i}>[{l.ts}] {l.msg}</div>
        ))}
      </div>
    </main>
  );
}
