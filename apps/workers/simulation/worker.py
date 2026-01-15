import os, time, json, io, yaml, uuid, shutil, subprocess, tempfile, glob
import redis
import pandas as pd
import numpy as np
from typing import Dict, Any, List
from shared.minio_utils import get_minio, ensure_bucket
from shared.job_status import mark_running, mark_done, mark_error
from shared.job_log import append as log
from shared.config import REDIS_URL, MINIO_BUCKET_SIMS as BUCKET_SIMS

rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)
CFG_DEFAULT = "/app/configs/simulation/openmc_campaign.yaml"

def load_yaml(p: str):
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def param_grid(cfg: dict) -> List[Dict[str, Any]]:
    params = cfg.get("parameters", {})
    keys = list(params.keys())
    values = [params[k] for k in keys]
    grids = []
    def rec(prefix, idx):
        if idx == len(keys):
            grids.append(dict(prefix))
            return
        for v in values[idx]:
            prefix[keys[idx]] = v
            rec(prefix, idx + 1)
    rec({}, 0)
    reps = int(cfg.get("runs",{}).get("repeats",1))
    out = []
    rid = 0
    for g in grids:
        for r in range(reps):
            rid += 1
            out.append({**g, "repeat": r, "run_id": rid})
    return out

# ---------- OpenMC input (prefer API) ----------
def try_openmc_api_build(tmpdir: str, cfg: dict) -> bool:
    try:
        import openmc
    except Exception:
        return False

    mats_cfg = cfg.get("materials", {})
    geom_cfg = cfg.get("openmc_input", {}).get("geometry", {})
    sett_cfg = cfg.get("openmc_input", {}).get("settings", {})
    tally_cfg = cfg.get("openmc_input", {}).get("tally", {})

    # Materials
    mats = openmc.Materials()

    m_lead = openmc.Material(name="Lead Coolant")
    m_lead.set_density("g/cm3", float(mats_cfg.get("lead",{}).get("density_g_cm3", 10.0)))
    m_lead.add_nuclide("Pb208", 1.0)
    mats.append(m_lead)

    m_fuel = openmc.Material(name="MOX Fuel")
    m_fuel.set_density("g/cm3", 10.4)
    enr = float(mats_cfg.get("fuel",{}).get("enrichment_pct",[10.0])[0])
    u235 = enr/100.0; u238 = 1.0 - u235
    m_fuel.add_nuclide("U235", u235)
    m_fuel.add_nuclide("U238", u238)
    m_fuel.add_nuclide("O16", 2.0)
    mats.append(m_fuel)

    mats.export_to_xml(path=os.path.join(tmpdir, "materials.xml"))

    # Geometry
    pitch = float(geom_cfg.get("pitch_cm", 1.2))
    rfuel = float(geom_cfg.get("fuel_radius_cm", 0.35))
    height = float(geom_cfg.get("height_cm", 50.0))

    surf_fuel = openmc.ZCylinder(r=rfuel)
    zmin = openmc.ZPlane(z0=-height/2)
    zmax = openmc.ZPlane(z0= height/2)
    box = openmc.model.rectangular_prism(pitch, pitch, boundary_type="reflective")

    fuel_region = -surf_fuel & +zmin & -zmax
    cool_region = +surf_fuel & box & +zmin & -zmax

    cell_fuel = openmc.Cell(region=fuel_region, fill=m_fuel)
    cell_cool = openmc.Cell(region=cool_region, fill=m_lead)

    root_universe = openmc.Universe(cells=[cell_fuel, cell_cool])
    geom = openmc.Geometry(root_universe)
    geom.export_to_xml(path=os.path.join(tmpdir, "geometry.xml"))

    # Settings
    settings = openmc.Settings()
    settings.batches   = int(sett_cfg.get("batches", 50))
    settings.inactive  = int(sett_cfg.get("inactive", 10))
    settings.particles = int(sett_cfg.get("particles", 10000))
    settings.run_mode  = sett_cfg.get("run_mode","eigenvalue")
    settings.source = openmc.Source(space=openmc.stats.Point((0.0, 0.0, 0.0)))
    settings.export_to_xml(path=os.path.join(tmpdir, "settings.xml"))

    # Tallies (mesh flux)
    try:
        from openmc import Mesh, MeshFilter, Tallies, Tally
        nx, ny = map(int, (cfg.get("openmc_input", {}).get("tally", {}).get("mesh_xy", [50,50])))
        sx, sy = map(float, (cfg.get("openmc_input", {}).get("tally", {}).get("mesh_size_cm", [60.0,60.0])))
        mesh = Mesh()
        mesh.dimension = (nx, ny, 1)
        mesh.lower_left = (-sx/2, -sy/2, -height/2)
        mesh.upper_right = ( sx/2,  sy/2,  height/2)
        mesh_filter = MeshFilter(mesh)
        tally = Tally(name="flux-mesh")
        tally.filters = [mesh_filter]
        tally.scores = ["flux"]
        tallies = Tallies([tally])
        tallies.export_to_xml(path=os.path.join(tmpdir, "tallies.xml"))
    except Exception:
        pass

    return True

def try_run_openmc(tmpdir: str) -> str | None:
    exe = shutil.which("openmc")
    if not exe:
        return None
    try:
        p = subprocess.run([exe], cwd=tmpdir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1800)
        if p.returncode != 0:
            return None
        sps = sorted(glob.glob(os.path.join(tmpdir, "statepoint.*.h5")))
        return sps[-1] if sps else None
    except Exception:
        return None

# ---------- Metrics parsers ----------
def parse_statepoint_metrics(sp_path: str) -> pd.DataFrame | None:
    try:
        import openmc, numpy as np
    except Exception:
        return None
    try:
        sp = openmc.StatePoint(sp_path)
    except Exception:
        return None

    rows = []
    # eigenvalue
    try:
        keff = sp.k_combined
        rows.append({
            "group": "eigenvalue",
            "name": "k_eff",
            "mean": float(keff.n),
            "stdev": float(keff.s),
            "min": float(keff.n),
            "max": float(keff.n),
            "p10": float(keff.n),
            "p50": float(keff.n),
            "p90": float(keff.n)
        })
    except Exception:
        pass

    # tallies
    try:
        import numpy as np
        for tid, t in sp.tallies.items():
            name = getattr(t, "name", f"tally_{tid}")
            try:
                m = np.array(t.mean).flatten()
                s = np.array(t.std_dev).flatten()
                if m.size == 0:
                    continue
                rows.append({
                    "group": "tally_flux",
                    "name": name,
                    "mean": float(np.nanmean(m)),
                    "stdev": float(np.nanmean(s)),
                    "min": float(np.nanmin(m)),
                    "max": float(np.nanmax(m)),
                    "p10": float(np.nanpercentile(m, 10)),
                    "p50": float(np.nanpercentile(m, 50)),
                    "p90": float(np.nanpercentile(m, 90)),
                })
            except Exception:
                continue
    except Exception:
        pass

    if not rows:
        return None
    return pd.DataFrame(rows)

def parse_statepoint_rich(sp_path: str):
    try:
        import openmc, numpy as np, pandas as pd, io, pyarrow as pa, pyarrow.parquet as pq  # pyarrow optional
    except Exception:
        # fallback without parquet
        try:
            import openmc, numpy as np, pandas as pd, io
        except Exception:
            return []
        pq = None

    try:
        sp = openmc.StatePoint(sp_path)
    except Exception:
        return []

    out = []
    for tid, t in sp.tallies.items():
        name = getattr(t, "name", f"tally_{tid}")
        try:
            mean = np.array(t.mean)
            std  = np.array(t.std_dev)

            mesh = None
            if t.filters:
                for f in t.filters:
                    if f.type == "mesh":
                        mesh = f
                        break

            import pandas as pd
            if mesh is None:
                mflat = mean.flatten(); sflat = std.flatten()
                df = pd.DataFrame({
                    "bin_id": np.arange(len(mflat), dtype=int),
                    "i": np.nan, "j": np.nan, "k": np.nan,
                    "mean": mflat, "std": sflat
                })
                meta = {"tally": name, "type": "generic", "shape": list(mean.shape)}
            else:
                dim = tuple(mesh.mesh.dimension)
                if np.prod(dim) == mean.size:
                    mgrid = mean.reshape(dim); sgrid = std.reshape(dim)
                else:
                    mgrid = mean; sgrid = std
                    if mean.size != np.prod(dim):
                        mgrid = mean.flatten(); sgrid = std.flatten(); dim = (int(mean.size),1,1)
                nx, ny, nz = (dim + (1,1,1))[:3]
                rows = []
                ll = getattr(mesh.mesh, "lower_left", (None,None,None))
                ur = getattr(mesh.mesh, "upper_right", (None,None,None))
                meta = {"tally": name, "type":"mesh", "dimension":[nx,ny,nz],
                        "lower_left": list(ll) if ll else None,
                        "upper_right": list(ur) if ur else None}
                for k in range(nz):
                    for j in range(ny):
                        for i in range(nx):
                            try:
                                mval = float(mgrid[i,j,k]); sval = float(sgrid[i,j,k])
                            except Exception:
                                try:
                                    mval = float(mgrid[k,j,i]); sval = float(sgrid[k,j,i])
                                except Exception:
                                    idx = i + j*nx + k*nx*ny
                                    mval = float(np.ravel(mgrid)[idx]); sval = float(np.ravel(sgrid)[idx])
                            rows.append({"i":i,"j":j,"k":k,"bin_id":i+j*nx+k*nx*ny,"mean":mval,"std":sval})
                df = pd.DataFrame(rows)

            import io as _io
            csv_buf = _io.BytesIO(); df.to_csv(csv_buf, index=False); csv_buf.seek(0)
            if 'pq' in locals() and pq is not None:
                import pyarrow as pa, pyarrow.parquet as pq
                table = pa.Table.from_pandas(df)
                pq_buf = _io.BytesIO(); pq.write_table(table, pq_buf); pq_buf.seek(0)
            else:
                pq_buf = _io.BytesIO()

            out.append({"tally_name": name, "csv_bytes": csv_buf, "parquet_bytes": pq_buf, "meta": meta})
        except Exception:
            continue
    return out

# ---------- Fallback toy ----------
def simulate_result(row: dict, mats: dict):
    core_temp = float(row.get("core_temp_C",650))
    vel = float(row.get("flow_velocity_m_s",1.0))
    power = float(row.get("power_MW",100))
    o2 = float(mats.get("lead",{}).get("o2_ppm",[5])[0])
    flux = (power * 1e14) / max(vel, 0.1) / (1.0 + 0.001*(core_temp-650)**2) * (1.0 - 0.0005*o2)
    flux = max(flux, 0.0)
    return {"est_flux_n_cm2_s": flux + np.random.normal(0, flux*0.02 if flux>0 else 1e10)}

def execute_campaign(cfg_path: str):
    cfg = load_yaml(cfg_path)
    mats = cfg.get("materials", {})
    grid = param_grid(cfg)  # include run_id
    m = get_minio(); ensure_bucket(m, BUCKET_SIMS)
    out_prefix = os.path.expandvars(cfg.get("runs",{}).get("output_prefix","openmc/campaign_v1/"))

    # vom scrie un summary join CSV: o linie per run
    join_rows = []
    rich_written = 0
    tmp_root = tempfile.mkdtemp()

    try:
        for row in grid:
            run_id = int(row["run_id"])
            tmp = tempfile.mkdtemp(dir=tmp_root)
            log("sim", f"run {run_id}: building inputs")
            use_api = try_openmc_api_build(tmp, cfg)
            sp_path = try_run_openmc(tmp)

            run_dir = f"{out_prefix}runs/run_{run_id}/"
            # Default summary columns (vor fi suprascrise daca avem statepoint)
            summary = {
                "run_id": run_id, **row,
                "k_eff_mean": None, "k_eff_stdev": None,
                "flux_mean": None, "flux_stdev": None,
                "flux_min": None, "flux_p10": None, "flux_p50": None, "flux_p90": None, "flux_max": None,
                "statepoint_key": None
            }

            if sp_path:
                with open(sp_path,"rb") as f: data = f.read()
                sp_key = f"{run_dir}statepoint.h5"
                m.put_object(BUCKET_SIMS, sp_key, io.BytesIO(data), length=len(data), content_type="application/octet-stream")
                summary["statepoint_key"] = sp_key

                # summary metrics
                metrics_df = parse_statepoint_metrics(sp_path)
                if metrics_df is not None and len(metrics_df):
                    # pivot to fields
                    # eigenvalue
                    ev = metrics_df[(metrics_df.group=="eigenvalue") & (metrics_df.name=="k_eff")]
                    if len(ev):
                        ev = ev.iloc[0]
                        summary["k_eff_mean"]  = float(ev["mean"])
                        summary["k_eff_stdev"] = float(ev["stdev"])
                    # first tally row (flux mesh)
                    tf = metrics_df[metrics_df.group=="tally_flux"]
                    if len(tf):
                        tf = tf.iloc[0]
                        summary.update({
                            "flux_mean": float(tf["mean"]),
                            "flux_stdev": float(tf["stdev"]),
                            "flux_min": float(tf["min"]),
                            "flux_p10": float(tf["p10"]),
                            "flux_p50": float(tf["p50"]),
                            "flux_p90": float(tf["p90"]),
                            "flux_max": float(tf["max"]),
                        })
                    # upload per-run summary csv
                    bufm = io.BytesIO(); metrics_df.to_csv(bufm, index=False); bufm.seek(0)
                    m.put_object(BUCKET_SIMS, f"{run_dir}metrics_summary.csv", bufm, length=len(bufm.getvalue()), content_type="text/csv")

                # rich tallies
                rich_list = parse_statepoint_rich(sp_path)
                for item in rich_list:
                    base = f"{run_dir}rich/{item['tally_name'].replace(' ','_')}"
                    csv_key = base + ".csv"
                    m.put_object(BUCKET_SIMS, csv_key, item["csv_bytes"], length=len(item["csv_bytes"].getvalue()), content_type="text/csv")
                    if item["parquet_bytes"].getbuffer().nbytes > 0:
                        pq_key = base + ".parquet"
                        m.put_object(BUCKET_SIMS, pq_key, item["parquet_bytes"], length=len(item["parquet_bytes"].getvalue()), content_type="application/octet-stream")
                    meta_key = base + ".meta.json"
                    meta_buf = io.BytesIO(json.dumps(item["meta"]).encode("utf-8"))
                    m.put_object(BUCKET_SIMS, meta_key, meta_buf, length=len(meta_buf.getvalue()), content_type="application/json")
                    rich_written += 1
            else:
                # fallback numeric (scriem doar o estimare flux)
                est = simulate_result(row, mats)
                summary.update({
                    "flux_mean": float(est["est_flux_n_cm2_s"]),
                    "flux_p50": float(est["est_flux_n_cm2_s"])
                })

            join_rows.append(summary)
            shutil.rmtree(tmp, ignore_errors=True)

        # scriem campaign CSV cu TOT gridul
        df_grid = pd.DataFrame(grid)
        buf_grid = io.BytesIO(); df_grid.to_csv(buf_grid, index=False); buf_grid.seek(0)
        grid_key = f"{out_prefix}campaign_{uuid.uuid4().hex}.csv"
        m.put_object(BUCKET_SIMS, grid_key, buf_grid, length=len(buf_grid.getvalue()), content_type="text/csv")

        # scriem summary join
        df_join = pd.DataFrame(join_rows)
        buf_join = io.BytesIO(); df_join.to_csv(buf_join, index=False); buf_join.seek(0)
        join_key = f"{out_prefix}metrics/summary_join_{uuid.uuid4().hex}.csv"
        m.put_object(BUCKET_SIMS, join_key, buf_join, length=len(buf_join.getvalue()), content_type="text/csv")

        return {"campaign_csv": grid_key, "summary_join": join_key, "runs": len(grid), "rich_written": rich_written}
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

def main():
    print("Simulation worker (run-per-param + join + rich) started.")
    while True:
        job = rq.brpop("jobs:simulation", timeout=5)
        if not job:
            time.sleep(1)
            continue
        _, body = job
        j = json.loads(body); job_id = j.get("job_id","?")
        try:
            mark_running(job_id)
            log(job_id, "simulation: starting campaign with per-run statepoints")
            res = execute_campaign(j["payload"].get("config_path", CFG_DEFAULT))
            log(job_id, f"simulation: done -> {res}")
            mark_done(job_id, res)
        except Exception as e:
            mark_error(job_id, str(e))
            print(f"[SIM ERR] {job_id}: {e}")

if __name__ == "__main__":
    main()
