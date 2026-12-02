# Phase 1 results: NOT READY, kept off

**Final decision: a required target failed.** `dev_check.txt` says every automatic check passed because it ran before the matching old-rule runs existed. It marked the no-laser, velocimeter + radar comparison **N/A**. The missing runs in `dev_old_rows.txt` then showed **new 4/10, old 6/10**, so that target failed. The final stage wasn't run, and seeds 501-510 are unused.

| File | Contents |
|---|---|
| `small_tests.txt` | 112 small and related tests |
| `frozen.json`, `docker_image.txt` | Code, runner and target fingerprints, and the Docker image ID, saved before the missions |
| `phase1_runs.py` | Mission runner and fixed checks |
| `dev_rows.txt`, `dev_check.txt` | 76 new-rule missions and one repeat, with the automatic checks and all crashes |
| `dev_old_matches.py`, `dev_old_rows.txt` | 21 missing old-rule missions and the comparison. Every missing run in the three groups was used, not just crashes. |

Earlier old-rule runs are in `../radar_fix_steps1-2_2026-12-01/`. The full summary is in `TEST_REPORT.md`, section 10.
