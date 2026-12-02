# ASTRA test report

> **Newest results:** section 16 and the Release 2 section of `FINAL_STATUS_REPORT.md`. Older sections are kept as history.

**Date:** 1 December 2026
**Tested:** ASTRA with Part 1 added, running in Docker (Python 3.12, SciPy 1.18.1, PyBullet 3.2.7)
**Raw results and scripts:** `docs/reports/part1_2026-12-01/`

## 1. Summary

| Area | Status |
|---|---|
| **Part 1** | **All 5 features are in the app.** Planet sunlight settings are missing, and the phone layout doesn't fit. Some pages haven't been fully checked. |
| **Phase 1 (lying-sensor fix)** | **NOT READY, kept off.** It passed the laser targets but failed a required no-laser target: 4/10 landed, compared with 6/10 for the old rules. See section 10. |
| **Latest status** | **See section 13 and `FINAL_STATUS_REPORT.md`.** 269 tests pass. The new sensor rules failed again and are off. |
| **Part 2** | **Not started.** None of its main features are in the code. |
| **Full test suite (before the radar and Phase 1 code)** | **130 passed, 0 failed, 0 skipped** (9 min 22 s), with 3 deprecation warnings. This includes the database tests skipped in earlier runs. |
| **Most important problem** | When Vikram's velocimeter drifted, ASTRA also isolated a **working radar altimeter in all 3 runs**. One landing had only 0.7 kg of fuel left. |

**About the names:** **Part 1** and **Part 2** are groups of features. In `implementation_phases.md`, **Phase 2** means presets using the right settings, and Part 1 covers most of that work. The camera, real rover sizes, Moon rover terrain, CAD and ESP32 are in **Part 2**.

**What "accuracy" means here:** these results show how ASTRA performs **in its own simulation**. They don't show how closely it matches a real spacecraft. Each test has only a few runs, so there's no single accuracy score.

## 2. Part 1: expected and actual results

| Feature | Expected | Result |
|---|---|---|
| **Vehicle presets** | Choose a vehicle and keep its settings | ✅ The API loaded all 4 vehicles on their correct planets. Vikram's settings stayed after a reset. In the browser, Vikram stayed on the Moon from the old link and a Mars link. Pragyan also stayed selected. |
| **Preset checks** | Reject the wrong planet and mistakes | ✅ The API rejected Vikram on Mars and the misspelled setting `lander.max_trust`. Tests cover more bad values. |
| **Start height and speed** | Change them and show the result | ✅ The fields and result appear. API checks worked. Editing each field, confirming a crash demo and the new backend error message haven't been tested in the browser. |
| **Crash warning** | Never call a possible landing impossible | ✅ No wrong "impossible" results in these tests (section 4) |
| **Planet physics** | Use the correct Moon or Mars settings | 🟡 Gravity is correct for landers and rovers. Moon landers have no air or wind. **Rovers use planet gravity only.** There are no separate sunlight settings. |
| **Laser altimeter** | Show and compare it | ✅ A saved live run showed radar `ISOLATED`, laser `OK` and the comparison between them |
| **Cautious guidance** | Show the changes | ✅ It showed all the before and after values. For example, the descent factor changed from 0.080 to 0.048, and the slope limit from 12° to 10°. |
| **Fault schedule** | Add faults before a run and reject overlaps | ✅ A fault added through the API ran and appeared in the app. The API rejected an overlapping fault. Adding one using the form wasn't tested. |
| **Vikram with LiDAR** | Land reliably with few site changes | ✅ 5/5 no-fault landings, but this is a small test |
| **Phone layout** | Fit a 375 px screen | ❌ The page became about 831 px wide |

**Live app check:** one Vikram run (seed 306) had radar drift scheduled for 20 s. ASTRA isolated only the radar, turned on cautious guidance, landed with a **0.36 m** error and saved the run.

**Frontend:** the type check and production build passed.

## 3. Mission results

All Vikram runs use PID. **LiDAR replaces Vikram's real camera**, except in the camera test. Landing error is the distance from the final landing site. The seeds were chosen before the runs, and all results are included.

### No faults
| Vehicle | Seeds | Landed | ABORT | Site changes | Landing error | Fuel left |
|---|---|---:|---:|---:|---|---|
| **Vikram, LiDAR** | 101-105 | **5/5** | 0 | 0 in four runs, 1 in one | 0.08-0.82 m (average 0.49 m) | 67.2-70.6 kg |
| **InSight** | 301-305 | **5/5** | 0 | 0 | 0.29-1.32 m (average 0.77 m) | **15.5-16.0 kg** |
| **Vikram, camera** | 301-303 | 3/3 | **3/3** | **81-82** | 0.22-0.61 m | **10.9-17.7 kg** |

- **InSight** landed every time, but always had less than our 25 kg fuel target.
- **Vikram's camera isn't reliable.** Every landing needed an ABORT. A safe final landing alone doesn't mean the run was good.
- We didn't record sensor isolations in these runs, so **they don't show the false-alarm rate**.

### Vikram with one drifting sensor
LiDAR, seeds 301-303. Drift starts at 20 s.

| Drifting sensor | Right sensor isolated | **Only** the right sensor isolated | Landed | Time to isolate | Fuel left |
|---|---:|---:|---:|---|---|
| **Radar** (1.0 m/s) | 3/3 | **3/3** | 3/3 | 4.4 s average | 42.1-43.0 kg |
| **Laser** (1.0 m/s) | 3/3 | **3/3** | 3/3 | 4.4 s average | 42.1-43.1 kg |
| **TRN position** (0.6 m/s) | 3/3 | **3/3** | 3/3 | 18.3 s average (16.1-21.1) | 41.3-43.6 kg |
| **Velocimeter** (0.05 m/s²) | 3/3 | **0/3** | 3/3 | 21.9 s average (15.1-26.1) | **0.7, 17.0 and 28.9 kg** |
| **Total** | **12/12** | **9/12** | **12/12** | | |

There were no ABORTs. Landing errors were 0.13-1.96 m.

**Velocimeter drift with the same seeds:**

| Monitor | Landed | Final navigation error | Vertical impact speed |
|---|---:|---|---|
| **On** | **3/3** | 1.2-2.9 m | 0.68-0.69 m/s |
| **Off** | **0/3** | 205-214 m | 8.6-10.0 m/s |

Turning off the monitor also turns off the cautious guidance it triggers. This compares **both features together**, not just the monitor. It's separate from the older 60-run study, so **don't combine their results**.

### Late hazards: Vikram with LiDAR
We added a small hazard at the landing site at about 120 m and 60 m, using seeds 301 and 302.

| Runs | Landed | ABORT | Changed site | Reaction time | Landing error | Fuel left |
|---:|---:|---:|---:|---|---|---|
| 4 | **4/4** | 0 | 1 time in each run | **0.10-0.98 s** | 0.41-1.23 m | 62.4-66.5 kg |

This doesn't cover every type of hazard, lower heights or the camera.

### Rovers
Development terrain 1, seeds 301-302. These are normal benchmark runs, not ground operations.

| Rover | Reached goal | Collisions | Result |
|---|---:|---:|---|
| **Pragyan (simplified)** | **2/2** | 0 | Stopped 0.74 m and 0.93 m from the goal |
| **Perseverance (simplified)** | **0/2** | 0 | Stopped safely, more than 20 m from the goal |

Both use the standard rover's size and wheels. Pragyan has Moon gravity, but drives on **Mars-style terrain**. These results **don't prove either rover is realistic**.

## 4. Crash-warning results

### Compared with real physics
In all **19** cases (Vikram, InSight and the default lander, plus low-fuel cases), the check's best possible impact was **never worse** than ASTRA's lander physics at full throttle. Another 15-case comparison with smaller time steps and more engine start times differed by no more than **0.03 m/s**. Each normal check took **14-101 ms**. The vertical physics test keeps the lander level, so it doesn't cover every way to steer.

### Full PID missions
We tested three vehicles, each at 0.5, 0.8, 0.95, 1.02 and 1.1 times the check's speed limit. Each test used one start height, seed 101 and no starting sideways speed.

| Warning | Missions | Landed | Crashed |
|---|---:|---:|---:|
| **No problem found** | 3 | 3 | 0 |
| **Risky** | 6 | 3 | 3 |
| **Impossible** | 6 | **0** | **6** |

These small tests found no false "impossible" warnings. **Risky is a warning, not a prediction**, so some risky starts should land and others should crash. These results don't prove that every warning will be correct.

**Problem found and fixed:** before the fix, the best case was slightly worse than real physics in one low-fuel case (81.26 vs 81.23 m/s). It's now 79.30 m/s, and a low-fuel test was added. The comparisons above use the fixed version.

## 5. Problems to fix

| Priority | Problem | Evidence | Next step |
|---|---|---|---|
| **1. High** | A working radar is isolated after velocimeter drift | 3/3 velocimeter runs. With seed 301, ASTRA isolated the velocimeter at 35.1 s, then the radar at 41.7 s. It used the "opposite pull on the independent twin sensor" rule. | Check how the radar recovers after the velocimeter is isolated, and whether a matching laser should stop radar isolation. **Don't just raise the limits**: first test that real radar faults are still found. |
| **2. High** | Very little fuel after both sensors are isolated | 0.7 kg left with seed 301. Cautious guidance changed twice, and the mission took 341 s, compared with 205-207 s in the no-fault LiDAR runs. | Fix problem 1, then add fuel limits for extra hover time and a slower descent |
| **3. High** | Vikram's camera keeps changing site | 3/3 ABORTs, with 81-82 site changes each | Use camera noise, combine scans and add SAFE / UNSAFE / UNCERTAIN decisions |
| **4. Medium** | Perseverance uses the wrong battery | It uses the standard **20 Wh** battery. Seed 301 stopped when the battery fell below the 15% safety limit. The reason wasn't checked for seed 302. | Add a documented battery and power model with the real rover size. **Don't remove the safety limit.** |
| **5. Medium** | InSight lands with little fuel | 5/5 landings had 15.5-16.0 kg left | Check the assumed fuel, hover and descent settings before changing anything |
| **6. Medium** | The page is too wide on phones | About 831 px wide on a 375 px screen | Find and fix the part that makes it too wide |
| **7. Low** | Planet profiles don't include sunlight | The camera still uses the vehicle's sunlight settings | Add sunlight settings without hiding the camera's assumptions |

**Update:** Part 1 didn't cause problem 1. The older code gave the same isolation times, fuel and mission times in all 3 runs. Two simple fixes were tested in memory. Both worked when only the velocimeter drifted, but **crashed in some second-fault tests**. Without a laser altimeter, 2/3 velocimeter runs crashed with the current code. See `RADAR_FIX_PLAN.md`.

## 6. Part 2 status

A code check found none of the main Part 2 features, so there are no accuracy results for them. Part 2 has **5 feature groups**:

| Group | Status | Current code |
|---|---|---|
| **1. Real rover sizes and Moon terrain** | ❌ Not started | All rovers use the standard size. The rover terrain file doesn't mention the Moon. |
| **2. Reliable Vikram camera** | ❌ Not started | The map still uses LiDAR noise for the camera. Scan combining and evidence checks don't exist. |
| **3. Vehicle editor, CAD and tuning** | ❌ Not started | There are no editor, CAD or tuning files. Custom presets can use the existing **JSON API**. |
| **4. ESP32/Wokwi panel** | ❌ Panel not started | There is no firmware. The older backend connection exists but hasn't been tested with a device. Sending the same drift again still restarts it. |
| **5. Smaller fixes** | ❌ Planned fixes not started | SQLite can still show the wrong status, and the phone layout still has problems. The value calculator API and PC timings were already built. |

## 7. Still not tested

- Custom setup, Mission Control and Scenario Builder in the browser
- Page refresh during a run, adding faults with the form, start-field changes, crash confirmation and error messages
- Vikram and InSight with MPC, wind changes, extra noise or several faults together
- Several sensors drifting at once, and false alarms in the new no-fault runs
- More seeds. Even 5/5 successes only give a 95% Wilson lower limit of about **57%**. For 3/3, it's about **44%**, and for 12/12, about **76%**.
- PPO (no trained model), flight hardware, an ESP32, or a Docker start after restarting the computer
- Comparison with real mission data. **These tests don't show that ASTRA is ready for flight.**

## 8. What you can say

**You can say:**
> "In our simulation, Vikram using LiDAR landed in 5 out of 5 no-fault runs. It also landed safely in 4 out of 4 late-hazard tests, reacting in under 1 second each time. Our crash check didn't wrongly mark any tested landing as impossible. All 130 automated tests passed."

**If you mention sensor faults, include the problem:**
> "All 12 single-sensor drift runs landed, and ASTRA found the faulty sensor every time. It isolated only that sensor in 9 of them. In the 3 velocimeter runs, it also isolated a working radar, so that's our next fix."

**Don't say:**
- "Part 2 is complete" or "CAD works".
- "100% accurate", "always lands" or "ready for flight".
- "Vikram's real camera is reliable". These Vikram results use LiDAR.
- "Pragyan and Perseverance are realistic".
- "Every sensor fault is handled perfectly".

## 9. Recommended order

1. **Fix the wrong radar isolation and low fuel**, then test single faults, clean runs and combinations using new seeds.
2. **Fix Vikram's camera** and check it with separate tuning and final-test seeds.
3. **Add real rover models**, starting with Pragyan. Include Perseverance's battery.
4. **Build the vehicle editor**, then the CAD preview. Finish tuning and checks before allowing uploaded vehicles to fly as "checked".
5. Add the ESP32 panel and remaining small fixes if there's time.

Keep every result, including failures. Don't use these report seeds again and call them unseen.

## 10. Phase 1 result: NOT READY, kept off (1 Dec 2026)

**One required development target failed.** With no laser, and the velocimeter then the radar drifting, the new rules landed **4/10** matched runs. The old rules landed **6/10**. The target said the new rules couldn't land fewer. As the plan requires, nothing was tuned, the final test wasn't run, **seeds 501-510 are still unused**, and no preset uses the new rules.

**Run:** 112/112 small and related tests passed first time, so the one allowed fix round wasn't used. The frontend type check and build passed. Then 76 new-rule development missions and one repeat were run, plus 21 missing old-rule matches. The old-rule matches cover every missing run in the three groups below, not just the crashes. The stop rules for them were set before they ran. The **full test suite hasn't been run** with this code, and the new display hasn't been checked in the app.

| Check (PID unless shown) | New rules | Old rules, same runs |
|---|---|---|
| Wrong isolations | **0/73 runs** | Not compared as one total |
| Last fresh height sensor isolated | Never (76 runs, including MPC) | - |
| Laser, no fault or one fault | 28/28 landed, no ABORT, at least 38.4 kg of fuel | 28/28 landed; lowest fuel 0.7 kg (earlier runs) |
| Average time to isolate radar / laser / TRN (one fault) | 4.4 / 4.4 / 17.6 s (slowest 4.7 / 4.5 / 19.1 s) | 4.4 / 4.4 / 18.2 s (earlier runs) |
| Laser, velocimeter + radar or laser | 20/20 landed | 1/6 landed where a match exists; new rules 6/6 |
| No laser, velocimeter only | 5/5 landed | No matching runs |
| Laser, velocimeter + TRN at 45 / 80 s | 0/5 and 3/5 landed, no ABORTs | 0/5 and 0/5 landed |
| **No laser, velocimeter + radar at 45 s** | **0/5 landed, 4 ABORTs** | **4/5 landed, no ABORTs** |
| No laser, velocimeter + radar at 80 s | 4/5 landed, no ABORTs | 2/5 landed, 3 ABORTs |
| MPC: no fault / radar / velocimeter (one run each) | Landed / landed / **crashed** | Landed / landed / **crashed** |

There were no run errors, and the repeated mission matched. The new rules didn't land 14 of the 76 runs: 7 velocimeter + TRN, 6 velocimeter + radar without the laser, and 1 MPC.

**What the failure shows:**
- **At 45 s:** the old rules isolated the drifting radar in all 5 runs and landed 4, but with only 3.5-9.9 kg of fuel left. The new rules reported "can't identify" in all 5, kept using both sensors with less trust, and crashed. Their final position errors were 110-129 m.
- **At 80 s:** the old rules wrongly isolated TRN in 3 runs, all of which crashed, and isolated the radar before its fault started in another. So the old rules aren't reliable here either.
- **Likely cause, not tested separately:** with two disagreeing height sensors and no velocimeter, the new rules don't choose one. The EKF keeps using the drifting radar, so its height estimate can become badly wrong. Doubling its uncertainty isn't enough protection. This doesn't prove that going back to a guess would be safe.

**MPC:** the velocimeter run crashed with both rule sets. Tilt was 34.1 degrees with the new rules and 29.9 degrees with the old ones. Sideways speed was 1.48 and 1.51 m/s (limit 0.5). The new rules didn't create this problem, but vertical speed was higher (1.60 vs 0.70 m/s). One run of each isn't enough to compare them. **Don't demo MPC with a velocimeter fault.**

**Velocimeter + TRN:** all 7 new-rule crashes were over the sideways speed limit. Every old-rule run also crashed. ASTRA had no direct sideways position or speed sensor left, so a safe landing can't be promised.

**Important limit, found later (section 11):** when the second fault started **10 s** after the velocimeter fault, without the laser, these rules isolated a working sensor in **10/10** missions. The 0/73 result above doesn't cover faults that close together. They haven't been tested with the laser. Include this limit with the claim below.

**What can be claimed:** "In development tests on Vikram with its laser altimeter, the new rules made no wrong isolations. They landed all 28 PID missions with no fault or one fault, and all 20 with velocimeter + radar or laser faults. They are off because they failed a required no-laser test." **Don't say Phase 1 passed, the fix is on, or these are final results on unseen seeds.**

**Before another attempt:** it needs a new approved plan for the no-laser, two-fault case. The development seeds have now influenced the design, so they can't be used as unseen evidence.

**Raw results:** `docs/reports/phase1_2026-12-01/` (start with `README.md`).

## 11. Motion-sensor height check: FAILED its offline test (1 Dec 2026)

**Idea (from the team):** carry a saved height forward using measured vertical speed, so there are three heights to compare when only radar and TRN are left. This was replayed on recorded sensor data. It never affected a landing, and no ASTRA code changed.

**Run:** 50 recorded missions, flown with the Phase 1 rules (PID, LiDAR, no laser, seeds 401-405). The pass rules and code were frozen before recording. The first replay stopped on a printing error after 10 rows. Only that print line was changed, as checked against the original fingerprint. The same recordings were replayed, and the failed output was kept. Seeds 501-510 are unused.

**V** uses the velocimeter and IMU, and an IMU-only estimate must agree. **I** goes back to before the velocimeter was in doubt, then uses only the IMU from the start point.

| Rule set before the test | Result |
|---|---|
| 1. No wrong decisions | **FAIL: 2/50 wrong**, both V with a velocimeter fault ASTRA hadn't noticed |
| 2. Accuracy of V (no faults) | PASS: 100% within 2.5 sigma. After 60 s, the median error was 0.2 m and 95% were under 1.2 m. |
| 2. Accuracy of I | **FAIL:** 88-93% within 2.5 sigma at 30-60 s (target 95%). After 60 s with velocimeter drift, the median error was 7.2 m and 95% were under 48.9 m. Its error estimates were too small. |
| 3. V is useful | PASS: 9/10 correct within 40 s. The other was correct after 40.6 s. |
| 4. I is useful (failed Phase 1 case) | **FAIL: 2/10** (45 s: 0/5; 80 s: 2/5). The other 8 had no decision. |

**Both V and I fail.** V is very accurate when the velocimeter works, and was correct in 10/10 missions with only a radar or TRN fault. But it isn't safe when the velocimeter is drifting unnoticed. In both wrong decisions, its height was 15-20 m off. The IMU-only check blocked some V answers, but missed these two. The other 20 two-fault missions had no wrong decisions: 2 were correct and 18 had no decision. Coverage samples from the same mission aren't independent. The cause of the large IMU errors wasn't tested.

### More important: new problem in the Phase 1 rules

These are the **real flight decisions** from the same recordings, not decisions made by the idea:

| No laser; velocimeter drifts at 20 s | Phase 1 rules |
|---|---|
| Radar drifts at 30 s | **5/5 isolated the working TRN, and 5/5 crashed** |
| TRN drifts at 30 s | **5/5 isolated the working radar, and 5/5 crashed** |

The velocimeter was never even marked SUSPECT in these 10 missions, so the rules still treated the EKF as trusted. **A sensor that hasn't been found faulty yet may still be wrong.** This happens before the velocimeter is isolated, so recovery can't help. When the velocimeter is trusted and there is no laser, the rules use the original radar-TRN decisions, so the old rules may have the same problem. **The old rules weren't run on these cases.**

**With the laser, faults this close together haven't been tested.** The three-sensor rule doesn't use the EKF, but `ekf_tiebreak` does and can decide sooner, so it needs testing. The current Phase 1B plan doesn't cover this and shouldn't be approved as written.

**Raw results:** `docs/reports/height_check_2026-12-01/` (start with `README.md`).

## 12. Demos, lander import and result card (1 Dec 2026)

**Built:** one-click Vikram demos, JSON lander import and a better result card. Only the frontend changed. The sensor rules, controls, physics and backend didn't. Plan: `BUILD_PLAN.md`. Backup: `ASTRA-backup-before-build-20261201-1917`.

**Outside the live app:** **125/125** import checks passed. The backend accepted the Moon and Mars examples. The type check and production build passed. Missions used the exact settings from the demo code, with the standard sensor rules:

| Mission (one run each) | Result |
|---|---|
| Normal landing, seed 101 | Landed, 0.51 m error, 70.0 kg of fuel |
| Radar fault, seed 401 | Only the radar was isolated, after 4.3 s. Landed with 1 site change and 38.4 kg of fuel. |
| Late hazard at 120 m / 60 m, seed 301 | Both landed with 1 site change; 62.4 / 63.5 kg of fuel |
| Impossible start, seed 101 | Marked impossible; crashed at **23.4 s** |
| Imported example lander | Landed, 0.57 m error, 69.1 kg of fuel. **It's copied from ASTRA's Vikram values, so it doesn't show that other landers will work.** |

None of the landings used ABORT. The demo text first said the impossible start crashed after about 4 s. That was the computer's run time, so the text now gives mission time.

**In the app:**
- **Demos:** all 4 loaded the correct settings without starting. The late-hazard button was off before the mission, and the impossible-start warning appeared.
- **Import:** the app rejected invalid JSON, a missing value, sensor-rule settings and used IDs. It also checked, saved, set up and deleted the example, and wouldn't delete it while it was loaded. The other vehicles didn't change. Confirmation pop-ups were accepted automatically.
- **Radar-fault mission and result card:** the app gave the same isolation time, landing time and landing error as the test outside it. The card showed the right details, and the JSON download button was available. This run was saved in the mission history.
- There were no console errors. One test step was in the wrong order; the remaining steps were rerun in the right order, and the app didn't need fixing.

**Not checked:** clicking the late-hazard button during a live mission, flying the normal, impossible-start or imported missions in the app, opening the downloaded JSON file, ABORT and wrong-isolation warnings on the result card, the phone layout, and the friend's converter files. The full backend suite wasn't run because the backend didn't change. **It still hasn't been run since the Phase 1 sensor code was added.**

**Raw results:** `docs/reports/build_2026-12-01/`. The Round 2 answers are in `docs/round2/ASTRA_Round2_Answers.pdf`.

## 13. Final build (1 Dec 2026, evening)

Groups A-E from `FINAL_BUILD_README.md` were added, along with later fixes. **Read `FINAL_STATUS_REPORT.md` for everything that works, doesn't work or still needs testing.**

- **Full suite:** 269 passed, with none failed or skipped, on the final code. It used a temporary database. The type check and build also passed.
- **Phase 1 finish: FAILED, so it's off.** In 220 development missions (seeds 601-605), the new rules landed 73/110 and the old rules landed 60/110. A working sensor was isolated in 0/110 missions with the new rules and 56/110 with the old rules. With faults 10 s apart, the new rules landed 0/15 and missed the velocimeter every time. They also failed other landing and sensor-identification checks. With one velocimeter fault (seed 605), both rule sets used ABORT and crashed. **Seeds 501-510 are still unused.** Nothing was tuned after these results.
- **Cause of the seed 605 crash found:** after the velocimeter drifted, the EKF was too sure of a wrong height and rejected every correct radar, laser and TRN reading. A fix was tested but **not used**. With only a velocimeter fault (seeds 701-710), landings rose from 8/10 to 10/10. In two-fault missions, they fell from 9/30 to 8/30, so it failed its rules. With the fix, 5 two-fault missions crashed after running out of fuel. Next, test it with only one cautious slowdown, using new seeds.
- **Network that copies PID: PASSED.** On 50 new flights, it landed within 10 m 50/50 times with a 2.07 m average error. PID landed 50/50 times with a 2.79 m average error. It uses no reinforcement learning, works only with the default Mars lander, and isn't the default controller. On a separate start in the app, PID was more accurate (0.67 m vs 2.44 m), and the guard may have raised a false alarm. After a code problem froze the guard step, the same saved model was finished with the same test flights and rules.
- **Vikram report card:** 5/6. It failed the velocimeter check because the working radar was also isolated.

Raw results: `docs/reports/phase1_finish/` and `docs/reports/final_build_2026-12-01/`.

## 14. Combined crash-fix test: FAILED, not used (1 Dec 2026)

This combined the same crash fix with one cautious response and a fuel check, in a separate copy. **68 small and related tests passed.** 162 missions then ran without errors (81 setups, each with the current code and the fix). The new seeds were 911-920, and seed 605 was the known crash. The pass rules were set before the missions. The seeds were changed from 801-810 before any ran, because older tests had used at least one of those.

**3 of 6 rules failed.** Across all new-seed setups, landings rose from 41/80 to 51/80, and missions with a wrong isolation fell from 36 to 21. But seed 912 newly crashed in 4 fault cases because of sideways speed (0.57-0.59 m/s; limit 0.5). One two-fault mission ran out of fuel, and more two-fault missions used ABORT. The app's code wasn't changed, and the fix wasn't tuned. See `FINAL_STATUS_REPORT.md` and `docs/reports/combined_fix_test/`.

## 15. Final release (1 Dec 2026)

- **Full suite:** 288 passed, with none failed or skipped (8 min 1 s), using a temporary database. The type check and build passed.
- **5 automated demo rehearsals:** 25/25 steps passed, about 41 s each. This doesn't replace practising the speech and clicks.
- **Final version:** Docker runs the production frontend. All 43 Python packages match the locked versions. Starting from stopped took 20 s, and the saved data counts didn't change.
- **Safety:** before a mission, the backend blocks the neural network outside its training range unless PID can take over, and its guard can't be turned off. Other websites can't use the API from a browser. The app warns about velocimeter faults and faults in several sensors.
- **Failed sensor rules and fixes:** still off or not included.

Results: `docs/reports/final_build_2026-12-01/` (`final_check_release.txt` and `rehearsals.txt`). See `FINAL_STATUS_REPORT.md` for the limits.

## 16. Release 2 (2 December 2026, 04:51 (UTC+05:30))

- **Real app:** 6 demos gave the expected result, run once each through the API at 10x. The late-hazard check also landed safely. The check used a 22 m hazard, but the app's button adds a 6 m one, so **the exact button setup wasn't checked in the final app**. A custom mission with 2.0 m/s² gravity, no laser and a radar fault was saved and flown. It found only the radar, landed 0.22 m away and was then deleted.
- **Test app:** the full CAD to JSON to landing flow worked in the browser. It also caught wrong masses, wind without air, an unfinished hover, missing converter values and Vikram's weak engines on Mars. Opening the JSON again didn't replace the saved mission.
- **Custom missions:** 6/6 landed (one flight for each setup, development seed 1001).
- **Short tests:** 109 passed, with none skipped. The type check and build passed.
- **Full suite:** 384 passed, with none failed or skipped (7 min 41 s; finished by 2 December 2026, 05:04 (UTC+05:30)). It ran once, using a temporary database. The type check, build and running-app checks passed too.
- **Unseen final test:** not run.

Results and scripts: `docs/reports/release2_2026-12-02/`. Limits and earlier development results: `FINAL_STATUS_REPORT.md`.
