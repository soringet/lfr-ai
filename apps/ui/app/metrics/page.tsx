"use client";
import { useEffect, useMemo, useState } from "react";
import { apiBase } from "@/lib/apiBase";
const METRICS_PREFIX = "openmc/campaign_v1/metrics/";
const RUNS_PREFIX = "openmc/campaign_v1/runs/";

type Obj = { key: string; size?: number; last_modified?: string };

function parseCSV(text: string) {
  const lines = text.trim().split(/\r?\n/);
  if (!lines.length) return { header: [], rows: [] };
  const header = lines[0].split(",");
  const rows = lines.slice(1).map(line => {
    const cols = line.split(",");
    const obj: any = {};
    header.forEach((h, idx) => obj[h] = cols[idx]);
    return obj;
  });
  return { header, rows };
}

function minmax(vals: number[]) {
  let mn = Infinity, mx = -Infinity;
  for (const v of vals) if (Number.isFinite(v)) { if (v < mn) mn = v; if (v > mx) mx = v; }
  if (!isFinite(mn) || !isFinite(mx)) return { mn: 0, mx: 1 };
  if (mx === mn) return { mn, mx: mn + 1e-9 };
  return { mn, mx };
}

// Simple colormaps (0..1)
function cmapGray(t: number) { const c = Math.round(255 * (1 - t)); return `rgb(${c},${c},${c})`; }
function cmapInferno(t: number) {
  // tiny 6-stop approximation
  const stops = [
    [0, 0, 0],
    [31, 12, 72],
    [85, 15, 109],
    [187, 55, 84],
    [249, 142, 7],
    [252, 255, 164]
  ];
  const x = Math.max(0, Math.min(1, t)) * (stops.length - 1);
  const i = Math.floor(x), j = Math.min(stops.length - 1, i + 1), w = x - i;
  const c = [0, 1, 2].map(k => Math.round(stops[i][k] * (1 - w) + stops[j][k] * w));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
function cmapViridis(t: number) {
  const stops = [
    [68, 1, 84],
    [59, 82, 139],
    [33, 145, 140],
    [94, 201, 98],
    [253, 231, 37]
  ];
  const x = Math.max(0, Math.min(1, t)) * (stops.length - 1);
  const i = Math.floor(x), j = Math.min(stops.length - 1, i + 1), w = x - i;
  const c = [0, 1, 2].map(k => Math.round(stops[i][k] * (1 - w) + stops[j][k] * w));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

export default function MetricsPage() {
  const [objs, setObjs] = useState<Obj[]>([]);
  const [filterRich, setFilterRich] = useState<boolean>(true);
  const [selected, setSelected] = useState<string>("");
  const [fileText, setFileText] = useState<string>("");
  const [loadingList, setLoadingList] = useState(false);
  const [loadingFile, setLoadingFile] = useState(false);

  // 3D slice
  const [metaJSON, setMetaJSON] = useState<any>(null);
  const [sliceK, setSliceK] = useState<number>(0);
  const [cmap, setCmap] = useState<string>("inferno");

  // Campaigns and join summaries
  const [campaigns, setCampaigns] = useState<Obj[]>([]);
  const [campaignKey, setCampaignKey] = useState<string>("");
  const [campaignText, setCampaignText] = useState<string>("");

  const [summaries, setSummaries] = useState<Obj[]>([]);
  const [summaryKey, setSummaryKey] = useState<string>("");
  const [summaryText, setSummaryText] = useState<string>("");

  async function loadList() {
    setLoadingList(true);
    const r = await fetch(`${apiBase()}/metrics/list?prefix=${encodeURIComponent(METRICS_PREFIX)}`).then(r => r.json());
    setObjs(r.items || []);
    setLoadingList(false);
  }
  async function loadCampaigns() {
    const r = await fetch(`${apiBase()}/campaign/list`).then(r => r.json());
    setCampaigns(r.items || []);
    if ((r.items || []).length) setCampaignKey(r.items[0].key);
  }
  async function loadSummaries() {
    const r = await fetch(`${apiBase()}/metrics/summary/list`).then(r => r.json());
    setSummaries(r.items || []);
    if ((r.items || []).length) setSummaryKey(r.items[0].key);
  }

  async function loadFile(key: string) {
    setLoadingFile(true);
    setMetaJSON(null);
    setSliceK(0);
    const t = await fetch(`${apiBase()}/metrics/get?key=${encodeURIComponent(key)}`).then(r => r.text());
    setFileText(t);
    setLoadingFile(false);

    // meta (rich)
    if (key.includes("/rich/") && key.endsWith(".csv")) {
      const metaKey = key.replace(/\.csv$/, ".meta.json");
      try {
        const meta = await fetch(`${apiBase()}/metrics/get?key=${encodeURIComponent(metaKey)}`).then(r => r.json());
        setMetaJSON(meta || null);
      } catch { setMetaJSON(null); }
    }
  }
  async function loadCampaignCSV() {
    if (!campaignKey) return;
    const t = await fetch(`${apiBase()}/campaign/get?key=${encodeURIComponent(campaignKey)}`).then(r => r.text());
    setCampaignText(t);
  }
  async function loadSummaryCSV() {
    if (!summaryKey) return;
    const t = await fetch(`${apiBase()}/metrics/summary/get?key=${encodeURIComponent(summaryKey)}`).then(r => r.text());
    setSummaryText(t);
  }

  useEffect(() => { loadList(); loadCampaigns(); loadSummaries(); }, []);

  const filtered = useMemo(() => objs.filter(o => filterRich ? o.key.includes("/rich/") : !o.key.includes("/rich/")), [objs, filterRich]);
  const isCSV = selected.endsWith(".csv");
  const parsed = useMemo(() => isCSV && fileText ? parseCSV(fileText) : null, [fileText, isCSV]);

  // percentiles from rich CSV
  const percentiles = useMemo(() => {
    if (!parsed?.header.includes("mean")) return null;
    const arr = parsed.rows.map((r: any) => parseFloat(r.mean)).filter((x: number) => Number.isFinite(x)).sort((a, b) => a - b);
    if (!arr.length) return null;
    const q = (p: number) => { const idx = (arr.length - 1) * p, lo = Math.floor(idx), hi = Math.ceil(idx), w = idx - lo; return lo === hi ? arr[lo] : arr[lo] * (1 - w) + arr[hi] * w; };
    const mean = arr.reduce((a, b) => a + b, 0) / arr.length;
    const stdev = Math.sqrt(arr.reduce((a, b) => a + (b - mean) * (b - mean), 0) / arr.length);
    return { n: arr.length, mean, stdev, min: arr[0], p10: q(0.1), p50: q(0.5), p90: q(0.9), max: arr[arr.length - 1] };
  }, [parsed]);

  // heatmap for slice K
  const heat = useMemo(() => {
    if (!parsed || !metaJSON) return null;
    const { header, rows } = parsed;
    if (!(header.includes("i") && header.includes("j") && header.includes("k") && header.includes("mean"))) return null;
    const dim = metaJSON?.dimension || [0, 0, 0];
    const nx = dim[0] || 0, ny = dim[1] || 0, nz = dim[2] || 1;
    const kk = Math.max(0, Math.min(sliceK, Math.max(0, nz - 1)));
    const grid: number[][] = Array.from({ length: ny }, () => Array.from({ length: nx }, () => NaN));
    for (const r of rows) {
      const i = parseInt(r.i), j = parseInt(r.j), k = parseInt(r.k);
      if (k !== kk) continue;
      const v = parseFloat(r.mean);
      if (!Number.isNaN(i) && !Number.isNaN(j) && Number.isFinite(v) && i >= 0 && i < nx && j >= 0 && j < ny) grid[j][i] = v;
    }
    const vals: number[] = []; for (let j = 0; j < ny; j++)for (let i = 0; i < nx; i++)if (Number.isFinite(grid[j][i])) vals.push(grid[j][i]);
    const { mn, mx } = minmax(vals);
    return { nx, ny, nz, k: kk, grid, mn, mx };
  }, [parsed, metaJSON, sliceK]);

  // Join: daca fisierul rich apartine unui run_<id>, extrage param row din summary
  const summaryParsed = useMemo(() => summaryText ? parseCSV(summaryText) : null, [summaryText]);
  const autoRunInfo = useMemo(() => {
    if (!selected || !summaryParsed) return null;
    // cautam run_<id> in path
    const m = selected.match(/\/runs\/run_(\d+)\//);
    if (!m) return null;
    const runId = m[1];
    const idxRun = summaryParsed.header.indexOf("run_id");
    if (idxRun === -1) return null;
    const rows = summaryParsed.rows.filter((r: any) => String(r["run_id"]) === String(runId));
    return { runId, rows, header: summaryParsed.header };
  }, [selected, summaryParsed]);

  function pickColor(t: number) {
    if (cmap === "gray") return cmapGray(t);
    if (cmap === "viridis") return cmapViridis(t);
    return cmapInferno(t);
  }

  return (
    <main style={{ maxWidth: 1250, margin: "24px auto", padding: "0 16px" }}>
      <h1>OpenMC Metrics</h1>

      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "center" }}>
        <label><input type="checkbox" checked={filterRich} onChange={e => setFilterRich(e.target.checked)} /> show rich only</label>
        <button onClick={loadList} disabled={loadingList}>{loadingList ? "Loading..." : "Refresh metrics"}</button>

        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span>Campaign:</span>
          <select value={campaignKey} onChange={e => setCampaignKey(e.target.value)} style={{ padding: 6 }}>
            {campaigns.map(c => <option key={c.key} value={c.key}>{c.key.replace("openmc/campaign_v1/", "")}</option>)}
          </select>
          <button onClick={loadCampaignCSV}>Load campaign</button>
        </div>

        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span>Summary:</span>
          <select value={summaryKey} onChange={e => setSummaryKey(e.target.value)} style={{ padding: 6 }}>
            {summaries.map(s => <option key={s.key} value={s.key}>{s.key.replace(METRICS_PREFIX, "")}</option>)}
          </select>
          <button onClick={loadSummaryCSV}>Load summary</button>
        </div>

        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <span>Colormap:</span>
          <select value={cmap} onChange={e => setCmap(e.target.value)} style={{ padding: 6 }}>
            <option value="inferno">inferno</option>
            <option value="viridis">viridis</option>
            <option value="gray">gray</option>
          </select>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 2fr", gap: 16, marginTop: 16 }}>
        {/* Files list */}
        <div style={{ border: "1px solid #eee", borderRadius: 12, padding: 12, maxHeight: 560, overflow: "auto" }}>
          <h3>Metric files</h3>
          {filtered.map(o => (
            <div key={o.key} style={{ display: "flex", justifyContent: "space-between", gap: 8, padding: "6px 0", borderBottom: "1px dashed #eee" }}>
              <div style={{ flex: 1, wordBreak: "break-all" }}>{o.key.replace(METRICS_PREFIX, "")}</div>
              <button onClick={() => { setSelected(o.key); setFileText(""); loadFile(o.key); }}>
                View
              </button>
            </div>
          ))}
          {filtered.length === 0 && <p>No files.</p>}
        </div>

        {/* Preview + slice + join */}
        <div style={{ border: "1px solid #eee", borderRadius: 12, padding: 12 }}>
          <h3>Preview</h3>
          {!selected && <p>Select a file from the left.</p>}

          {selected && (
            <>
              <p><strong>File:</strong> {selected}</p>

              {/* Auto-join param row, daca path-ul are run_<id> si avem summary loaded */}
              {autoRunInfo && autoRunInfo.rows?.length > 0 && (
                <div style={{ border: "1px solid #f0f0f0", borderRadius: 8, padding: 8, marginBottom: 12 }}>
                  <strong>Run #{autoRunInfo.runId} parameters (from summary):</strong>
                  <div style={{ maxHeight: 140, overflow: "auto" }}>
                    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                      <thead><tr>{autoRunInfo.header.map((h: string) => <th key={h} style={{ textAlign: "left", borderBottom: "1px solid #ddd", padding: "4px 6px" }}>{h}</th>)}</tr></thead>
                      <tbody>
                        {autoRunInfo.rows.slice(0, 1).map((r: any, idx: number) => (
                          <tr key={idx}>
                            {autoRunInfo.header.map((h: string) => <td key={h} style={{ borderBottom: "1px solid #f5f5f5", padding: "4px 6px" }}>{r[h]}</td>)}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Percentiles */}
              {parsed?.header.includes("mean") && (
                <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 8 }}>
                  {percentiles ? (
                    <>
                      <div>n={percentiles.n}</div>
                      <div>mean={percentiles.mean.toExponential?.(3)}</div>
                      <div>stdev={percentiles.stdev.toExponential?.(3)}</div>
                      <div>min={percentiles.min.toExponential?.(3)}</div>
                      <div>p10={percentiles.p10.toExponential?.(3)}</div>
                      <div>median={percentiles.p50.toExponential?.(3)}</div>
                      <div>p90={percentiles.p90.toExponential?.(3)}</div>
                      <div>max={percentiles.max.toExponential?.(3)}</div>
                    </>
                  ) : <div>no percentile data</div>}
                </div>
              )}

              {/* Data table (first 200 rows) */}
              {parsed && (
                <div style={{ maxHeight: 180, overflow: "auto", border: "1px solid #f0f0f0", borderRadius: 8 }}>
                  <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                    <thead>
                      <tr>{parsed.header.map((h: string) => <th key={h} style={{ textAlign: "left", borderBottom: "1px solid #ddd", padding: "4px 6px" }}>{h}</th>)}</tr>
                    </thead>
                    <tbody>
                      {parsed.rows.slice(0, 200).map((r: any, idx: number) => (
                        <tr key={idx}>{parsed.header.map((h: string) => <td key={h} style={{ borderBottom: "1px solid #f5f5f5", padding: "4px 6px" }}>{r[h]}</td>)}</tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {/* 3D slice viewer (heatmap) */}
              {metaJSON && parsed && (
                <div style={{ marginTop: 12 }}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <strong>Slice k:</strong>
                    <input type="range" min={0} max={(metaJSON?.dimension?.[2] || 1) - 1} value={sliceK}
                      onChange={(e) => setSliceK(parseInt(e.target.value) || 0)} />
                    <span>{sliceK} / {(metaJSON?.dimension?.[2] || 1) - 1}</span>
                  </div>
                  {/* heat */}
                  {(() => {
                    const heat = (() => {
                      const header = parsed.header, rows = parsed.rows;
                      const has = (h: string) => header.includes(h);
                      if (!(has("i") && has("j") && has("k") && has("mean"))) return null;
                      const dim = metaJSON?.dimension || [0, 0, 0];
                      const nx = dim[0] || 0, ny = dim[1] || 0, nz = dim[2] || 1;
                      const kk = Math.max(0, Math.min(sliceK, Math.max(0, nz - 1)));
                      const grid: number[][] = Array.from({ length: ny }, () => Array.from({ length: nx }, () => NaN));
                      for (const r of rows) {
                        const i = parseInt(r.i), j = parseInt(r.j), k = parseInt(r.k);
                        if (k !== kk) continue;
                        const v = parseFloat(r.mean);
                        if (!Number.isNaN(i) && !Number.isNaN(j) && Number.isFinite(v) && i >= 0 && i < nx && j >= 0 && j < ny) grid[j][i] = v;
                      }
                      const vals: number[] = []; for (let j = 0; j < ny; j++)for (let i = 0; i < nx; i++)if (Number.isFinite(grid[j][i])) vals.push(grid[j][i]);
                      const { mn, mx } = minmax(vals);
                      return { nx, ny, grid, mn, mx };
                    })();
                    if (!heat) return <p>Heatmap unavailable for this file.</p>;
                    return (
                      <>
                        <div style={{ display: "grid", gridTemplateColumns: `repeat(${heat.nx}, 12px)`, gap: 1, background: "#ddd", width: "fit-content", marginTop: 8 }}>
                          {heat.grid.map((row: number[], j: number) => row.map((v: number, i: number) => {
                            const ratio = (v - heat.mn) / (heat.mx - heat.mn);
                            const t = Number.isFinite(ratio) ? Math.max(0, Math.min(1, ratio)) : 0;
                            return <div key={`${i}-${j}`} title={`i=${i}, j=${j}, mean=${v}`} style={{ width: 12, height: 12, background: pickColor(t) }} />;
                          }))}
                        </div>
                        <div style={{ fontSize: 12, color: "#666", marginTop: 6 }}>
                          colormap: {cmap} • min={heat.mn.toExponential?.(3)} max={heat.mx.toExponential?.(3)}
                        </div>
                      </>
                    );
                  })()}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Campaign + Summary tables */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, marginTop: 16 }}>
        <div style={{ border: "1px solid #eee", borderRadius: 12, padding: 12 }}>
          <h3>Campaign parameters</h3>
          {campaignText ? (() => {
            const pc = parseCSV(campaignText);
            return (
              <div style={{ maxHeight: 280, overflow: "auto", border: "1px solid #f0f0f0", borderRadius: 8 }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                  <thead><tr>{pc.header.map((h: string) => <th key={h} style={{ textAlign: "left", borderBottom: "1px solid #ddd", padding: "4px 6px" }}>{h}</th>)}</tr></thead>
                  <tbody>
                    {pc.rows.slice(0, 400).map((r: any, idx: number) => (
                      <tr key={idx}>{pc.header.map((h: string) => <td key={h} style={{ borderBottom: "1px solid #f5f5f5", padding: "4px 6px" }}>{r[h]}</td>)}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })() : <p>Load a campaign CSV above.</p>}
        </div>

        <div style={{ border: "1px solid #eee", borderRadius: 12, padding: 12 }}>
          <h3>Summary join (params + metrics per run)</h3>
          {summaryText ? (() => {
            const ps = parseCSV(summaryText);
            return (
              <div style={{ maxHeight: 280, overflow: "auto", border: "1px solid #f0f0f0", borderRadius: 8 }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                  <thead><tr>{ps.header.map((h: string) => <th key={h} style={{ textAlign: "left", borderBottom: "1px solid #ddd", padding: "4px 6px" }}>{h}</th>)}</tr></thead>
                  <tbody>
                    {ps.rows.slice(0, 400).map((r: any, idx: number) => (
                      <tr key={idx}>{ps.header.map((h: string) => <td key={h} style={{ borderBottom: "1px solid #f5f5f5", padding: "4px 6px" }}>{r[h]}</td>)}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })() : <p>Load a summary join CSV above.</p>}
        </div>
      </div>
    </main>
  );
}
