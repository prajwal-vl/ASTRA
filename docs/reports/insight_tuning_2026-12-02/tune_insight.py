import json, pathlib, time
from experiments.runners import tune_lander as T
from simulation import presets as P

if __name__ == "__main__":
    folder = pathlib.Path("/nav/tune_insight")
    folder.mkdir(exist_ok=True)
    _, config = P.build_config_dict("insight", {"controller": "pid"})
    P.check_config("touchdown", config)
    job = {"id": "insight0dev1", "preset": "insight", "name": "InSight", "unchecked": False, "created": time.time(), "config": config}
    (folder / "job.json").write_text(json.dumps(job))
    r = T.run(folder, workers=11)
    print(json.dumps({k: r.get(k) for k in ("status", "error", "accepted", "reasons", "start", "proposal", "search", "check")}, indent=1))
    for row in r.get("rows", []):
        print(row["number"], row["case"], row["seed"], row.get("outcome"), "fuel", round(row.get("fuel_kg", -1), 1), "miss", round(row.get("error_m", -1), 2), "limit use", round(row.get("use", -1), 2), "ABORT" if row["abort"] else "", row.get("error", ""))
