# ASTRA final status report

## Release 2 (2 December 2026, 04:51 (UTC+05:30))

**This section has the newest results. Everything after it describes Release 1 and is kept as history. If they disagree, use this section.**
Read `START_HERE.md` to run ASTRA. **Everything here is simulated. ASTRA isn't flight software.**

### What's new

| Feature | Status |
|---|---|
| **Fault-tolerant navigation** | ✅ Finds one or two drifting sensors and lands with the others. PPO still uses the old navigation. |
| **Custom missions** | ✅ Choose the spacecraft, environment, sensors, faults and landing on one screen, then save everything in one JSON file. |
| **CAD measurements** | ✅ Reads STEP, IGES, STL, OBJ, PLY and GLB. The full flow was tried with a box-shaped STL; STEP has automated tests only. |
| **Vikram's landing camera** | ✅ Labels sites SAFE, UNSAFE or UNCERTAIN, and is on by default |
| **Vehicle editor and automatic tuning** | ✅ Tuning offers only settings that pass on separate missions. Saving a tuned vehicle wasn't tried in the app. |
| **Real-size Pragyan and Perseverance** | ✅ Their main sizes are published; some other details are assumed. Pragyan uses simplified Moon ground. |
| **MPC fixes** | ⚠️ **Experimental.** The last fix has had only 9 targeted flights and 7 unit tests. |
| **ESP32 fault panel** | ⚠️ The code compiles and the simulated panel works. **No real board was tested.** |

### Checks on this version

| Check | Result |
|---|---|
| **Demos in the real app** (run once each, through the API at 10x) | ✅ **6/6 matched**, plus a late-hazard check with a **different hazard size**. The check used a 22 m hazard, but the app's button adds a 6 m one, so **the exact button setup wasn't checked in the final app**. The app has 8x and 16x, but not 10x. |
| **Custom mission in the real app** (gravity 2.0 m/s², no laser, radar fault) | ✅ It found only the radar and landed 0.22 m away. The test mission was then deleted. |
| **CAD to landing in the test app** | ✅ CAD, missing values, custom environment, sensors, fault, saving and flying all worked. It found the radar fault after 5.0 s and landed 0.35 m away. The exported JSON was read back exactly. |
| **Six custom setups** (one flight each) | ✅ **6/6 landed**, 0.28-0.87 m away. In both fault flights, it found only the faulty sensor. |
| **Short tests with the real code and packages** | ✅ **109 passed**, with none skipped |
| **Frontend** | ✅ The type check and production build passed. |
| **Full test suite** (finished by 2 December 2026, 05:04 (UTC+05:30)) | ✅ **384 passed**, with none failed or skipped (7 min 41 s). It ran once on this version, using a temporary database. There was 1 warning about a testing package. An earlier run, before the custom missions were added, had 354 passes and 11 failures from old assumptions, so those tests were updated. |
| **One-time final test on unseen missions** | ❌ **Not run.** Its rules and scripts are in `docs/reports/final_test_2026-12-02/`. Seeds 501-510 and rover terrains 4-5 are reserved for it. |

| Demo | Result in the real app |
|---|---|
| Normal landing | Landed 0.20 m away, with 70.6 kg of fuel left |
| Speed sensor fault | Found the velocimeter after 6.0 s and landed 0.18 m away |
| Two faults | Found the velocimeter after 6.0 s and the radar after 18.5 s. Landed 1.15 m away |
| Radar fault | Found the radar after 2.0 s and landed 0.32 m away |
| Late hazard (**22 m hazard** added at 118 m; the button adds 6 m) | Changed site once and landed 0.52 m from its final site |
| Impossible start | Crashed after 23.4 s, as expected |
| AI guard | The guard gave control to PID, which landed 0.69 m away |

### Development results

These tests helped us improve ASTRA, so **they aren't independent proof**. Most were run before the custom missions were added.

| Test | Result |
|---|---|
| New navigation, four newer seeds (284 flights for each system) | **282/284 landed**, with no working sensor isolated, no ABORTs and none out of fuel. Old navigation: 217/284 landed, and a working sensor was isolated in 64. |
| Vikram, Mars lander and InSight in that test | Vikram **84/84** (old 64/84), Mars lander **64/64**, InSight 62/64. After tuning, InSight landed **64/64** fault cases on newer seeds. |
| Hardest navigation cases | 191/192 landed, with no working sensor isolated |
| Vikram's camera with PID | **40/40** landed and none on a hazard. Normal flights had no site changes. |
| InSight tuning, 16 separate missions | **16/16** landed. Average fuel left rose from 17.0 to 28.2 kg, ABORTs fell from 7 to 0, and average error rose from 0.97 to 1.21 m. |
| Perseverance | **12/12** on terrains 1-2. Terrain 3 was **0/6**, but it always stopped safely. No collisions. |
| Pragyan | 3/3 surface missions in its latest small run. Earlier versions had some failures. |
| MPC, **before its last fix** | InSight and Mars 32/32, Vikram 60/63, camera 14/16. The full retest was stopped, so it gave no result. |

### Known limits

1. **Custom missions are always unchecked.** A pre-flight check can't promise a safe landing. Results for one setup don't apply to another, and only 8 custom missions have been flown.
2. **The sensor fault guide is a rule of thumb.** With only two sensors in one direction, ASTRA may not know which one is faulty. If every sideways sensor fails, the lander can crash.
3. **ASTRA assumes its sensors work for the first 10 s.** A sensor that stops reporting is recorded, but isn't isolated. After the velocimeter is isolated, an IMU fault can't be identified.
4. **The speed camera's simulation doesn't check for sunlight.** The hazard camera does.
5. **CAD gives only the shape.** Its inertia assumes the mass is spread evenly. Parts and materials aren't used, and the landing view shows ASTRA's standard lander.
6. **The team's real converter files haven't been tested,** because ASTRA hasn't received a sample.
7. **Rovers:** they can't be imported from CAD or JSON, and fault detection hasn't been tested with either real-size rover.
8. **Apollo landings and PPO don't use the new navigation.** PPO is only for the default Mars lander, and it can't fly missions with custom environments or removed sensors.
9. **Late hazards haven't been tested on the Mars lander** with the new navigation.
10. **There's no login or encryption.** Don't put ASTRA online or use it on a shared computer.

**Not checked:** the spoken demo, a computer restart, another computer, the 3D corner-steering view and saving a tuned vehicle in the app.

### What to do next

1. **Practise the demo with a timer** and record a backup video. Label it as a recording.
2. Try a real file from the team's CAD converter.
3. Run the unseen test once (about 1-1.5 hours) and report the result, even if it fails. If any code changes first, run the full test suite again (about 8 minutes).
4. Show the imported CAD shape in the landing view.

### Where everything is

| What | Where |
|---|---|
| Checks for this version | `docs/reports/release2_2026-12-02/` |
| Example mission from CAD | `docs/examples/cad_test_mission.json`. It's a **test box, not a real spacecraft**. |
| Navigation, camera, MPC and InSight results | The other `2026-12-02` folders and `navigation_bank_2026-12-01` in `docs/reports/` |
| Mission format and checks | `simulation/custom_mission.py`, `backend/api/routes_missions.py` and `frontend/src/components/MissionBuilder.tsx` |
| Release 1 backup | `ASTRA-backup-before-release2-20261202-0440` (next to ASTRA). Its `_saved_data` folder has the database and saved vehicles. The old app images are tagged `release1`. |

---

# Release 1 history (1 December 2026)

**Updated:** 1 December 2026, 21:57 (UTC+05:30) (combined fix test added)
**Build finished:** 1 December 2026, 21:36 (UTC+05:30)
**Backup from before this build:** `ASTRA-backup-before-final-build-20261201-2034`
**These are simulation results only.** ASTRA isn't flight software.

## Final release (1 December 2026, 22:23 (UTC+05:30))

**To run ASTRA, read `START_HERE.md`.** This section has the newest results. If an older section disagrees, use this one.

| Check | Result |
|---|---|
| **Full test suite** | ✅ **288 passed**, with none failed or skipped. It used a temporary database. |
| **Frontend** | ✅ The type check and production build passed. The main features and all 12 main pages were checked in the final version. |
| **Demo rehearsals** | ✅ **5 automated runs, 25/25 steps passed**, about 41 s each. They used the API. **The team still needs to practise the speech and clicks.** |
| **Start and Stop** | ✅ One click each. A full start took 20 s with everything already built, and the saved mission, decision, vehicle and report card counts didn't change. |
| **Same package versions** | ✅ All 43 Python packages match the locked versions. Frontend packages use `package-lock.json`. |

Each rehearsal did five things:
1. Imported, set up and deleted a lander.
2. Showed the impossible-start warning, without flying the mission.
3. Flew Radar fault: it isolated only the radar and landed with a 0.40 m error and 38.4 kg of fuel.
4. Opened the saved 5/6 report card, including its failure.
5. Ran AI guard: it gave control to PID and landed with a 0.69 m error.

**Added in the final release**
- **AI limits:** before a mission, the backend blocks the network outside its training range unless the guard can give control to PID. The guard can't be turned off. Changes during a mission still rely on the guard.
- **Browser protection:** before this fix, **any website you opened could send commands to ASTRA's local API**. The API now accepts browser requests only from ASTRA's own pages. It still has no login or encryption.
- **Fault warnings:** the app warns about velocimeter faults and faults in several sensors. They're still allowed for testing.
- **Easier to run:** Docker runs the production frontend, backend and database, so the development server isn't needed. An unused 144 MB video was left out, making the frontend image 78 MB instead of 336 MB.

**Not checked:** restarting the whole computer, the team's converter files, a different computer, or the spoken demo. A backup video hasn't been recorded. **No failed sensor fix was added or turned on.**

## 1. Summary

| Area | Status |
|---|---|
| All code from `FINAL_BUILD_README.md` | ✅ **Added:** 39 edits in 17 files |
| **Phase 2:** bring your own lander | ✅ **Working** with JSON. The team's converter files haven't been tested. |
| **Phase 3:** report card | ✅ **Working.** Vikram passed 5/6 checks. |
| **Phase 4:** demos, layout and final check | ✅ **Working.** 5 automated rehearsals passed. The spoken rehearsal, computer restart and backup video still need to be done. |
| **AI:** neural network that copies PID | ✅ **Working** on the default Mars lander. PID is still the default. |
| **Phase 1:** safer sensor rules | ❌ **Failed, so they're off.** Phase 1 ends as "tested, not released". |
| Final automatic check | ✅ **288 tests passed**, with none failed or skipped |

**Demo-ready after rehearsal:** Vikram (PID + LiDAR) with Normal landing, Radar fault or Late hazard; AI guard; a saved report card; and lander import.
**Not safe to demo:** velocimeter faults, several sensor faults, MPC with a velocimeter fault, or Vikram's camera.

## 2. What works

"In the app" means it ran in the real app. Some missions and checks used API commands instead of clicking every button. Each flight below was run once unless noted.

### Demos and missions in the app
| Mission | Result |
|---|---|
| Normal landing | Landed; 0.51 m error; 70.0 kg of fuel left |
| Radar fault *(run before this build)* | Isolated only the radar after 4.3 s. Landed with a 0.40 m error. |
| Late hazard | Hazard button clicked at 112 m. ASTRA changed site once and landed; 0.55 m error; 64.3 kg of fuel left |
| Impossible start | Shows the warning and crashes at 23.4 s, as expected |
| **AI guard** (new) | The Mars network started at 2900 m, outside its training range. The guard noticed an unusual speed and switched to PID; landed with a 0.69 m error. It gave the same error in both runs (one through the API, then one loaded with the button). |
| Imported example lander | Landed; 0.57 m error; 69.1 kg of fuel left. Its PDF downloaded. **It's a copy of Vikram's values, not a new design.** |
| Apollo lander | Landed |
| Pragyan rover (simplified) | Reached its goal after 385.6 s (seed 301) |

### Features in the app
| Feature | What was checked |
|---|---|
| **Missing-value form** | Finds missing values, rejects text and the wrong number of values, rechecks the file, and saves the correct values. |
| **Lander import** | Rejects bad JSON, unsafe settings and used IDs. Save, setup, flight and delete work. A loaded lander can't be deleted. |
| **STL preview** | Shows small binary and text test files. Rejects damaged and empty files with a clear message. **It's only a picture.** |
| **Report card** | Runs, stops and shows partial results clearly. Blocks a second card and won't start during a lander mission. Results stay saved after a restart, imported landers show **UNCHECKED**, and the JSON matches the app. |
| **Result card** | Shows the vehicle, seed and warnings. The downloaded JSON matches its mission. |
| **Training page** | **Stop training** ends the run and its workers. Stopped and interrupted runs show the right status. The network's results appear beside PID's. |
| **Pages** | All 12 main pages opened, and none scrolled sideways at 375 px. The landing page was also checked at 768 and 1280 px. Not every button was tested. |
| **API** | 36 of 39 simple read-only API pages worked. The other three had no finished mission to show then. They worked after missions finished. |

### AI network
It learned only by **copying PID**, using 150 simulated flights (91,146 examples). It didn't use reinforcement learning. The pass rules were set before training: at least 90% successful within 10 m, with an average error of 5 m or less. Both controllers flew the same **50 new flights**:

| Controller | Landed within 10 m | Average error |
|---|---:|---:|
| Neural network | **50/50** | **2.07 m** |
| PID | 50/50 | 2.79 m |

- **Don't say it's better than PID.** On one separate start in the app, PID's error was **0.67 m** and the network's was **2.44 m**. The test used PID's training settings, not exactly the settings PID uses in the app.
- **Possible false alarm:** on that start, the guard flagged the network's movement even though it landed. The guard was set to warn only, so it didn't switch to PID.
- It's trained only for **ASTRA's default Mars lander, starting at 400-1500 m**. **Outside its training range, the backend now blocks it unless the guard can give control to PID.**
- The app calls it **PPO** because it uses the PPO controller. Say "a neural network that copies PID".
- The AI guard demo doesn't prove that the network would have crashed without the guard.

### Automatic tests
- **Final release:** 288 tests passed, with none failed or skipped. Before the release changes, the result was 269 passed.
- **Frontend:** the type check and production build passed.
- **Before the code was added:** 125 import checks and 12 missing-value checks passed in a separate copy. They weren't rerun after the demo list changed.

## 3. What doesn't work

### Phase 1: failed and off
The **220 development missions** ran once (seeds 601-605): 110 with the new rules, then the same 110 with the old rules. They used Vikram, PID, LiDAR and the laser. There were no run errors.

| Result | New rules | Old rules |
|---|---:|---:|
| **Missions where a working sensor was isolated** | **0/110** | **56/110** |
| **Landed overall** | **73/110** | 60/110 |
| No faults, one drifting sensor, or only the laser stopping | 29/30 ❌ | 29/30 |
| Velocimeter + radar or laser drift | 16/30 ❌ (needed 24) | 5/30 |
| Velocimeter drifts and the laser stops | 11/15 ❌ (needed at least 12, and as many as the old rules) | 12/15 |
| Laser stops, then radar or TRN drifts | 10/10 ✅ | 10/10 |
| Velocimeter + TRN drift | 3/15 ❌ (some problems weren't shown clearly) | 0/15 |
| Three sensor faults (no landing target) | 4/10 | 4/10 |

- **Passed:** there were no wrong isolations, and the last working height sensor was never isolated. Average isolation times also met their limits: radar 13.3 s, laser 13.3 s and TRN 18.0 s.
- **Failed:** the landing and sensor-identification checks marked ❌.
- **Biggest problem:** when another sensor drifted 10 s after the velocimeter, the new rules landed **0/15**. They found the radar, laser or TRN fault, but missed the velocimeter. In some missions, they didn't show "can't identify" either. The lander probably kept using the drifting speed. Its final position was wrong by 267-285 m. The old rules also landed 0/15.
- **One velocimeter fault can also crash Vikram:** with seed 605, both rule sets isolated the velocimeter, used ABORT and crashed. With the new rules, the position error was about 150 m. **The cause has now been found (see below), and the app's old rules also crash.**
- **Some new-rule missions did worse:** for example, when the velocimeter drifted and the laser stopped at 45 s, the old rules landed seed 602 but the new rules crashed.

`VIKRAM_RULES_READY` is still `False`. The final test wasn't run, so **seeds 501-510 are still unused**. The rules weren't tuned after these results. **Never isolating a working sensor isn't enough to make a landing safe.**

### Cause found: ASTRA rejects the correct sensors
A replay of the seed 605 crash with the old rules showed what went wrong (`docs/reports/final_build_2026-12-01/seed605_replay.txt`):
1. The velocimeter drifts for 30.6 s before ASTRA isolates it. Around then, the height estimate is about **15 m wrong**.
2. ASTRA thinks its height is accurate to about **0.15 m**. This uncertainty is far too small.
3. It treats the correct sensors as wrong. From 65 s, it rejects **every radar, laser and TRN reading**. When Vikram hits the ground at 13.4 m/s, ASTRA still thinks it's about **190 m up**.

**A fix was tested but isn't in the app.** After isolating the velocimeter, it makes ASTRA less sure of its estimate, so the working sensors can correct it. The settings and pass rules were chosen before any missions with the fix ran. Each mission was flown with and without the fix, using a separate copy of the app:

| Test | Without the fix | With the fix |
|---|---:|---:|
| Seed 605, velocimeter fault only | Crashed | **Landed; 0.4 m final navigation error** |
| Velocimeter fault only, 10 new seeds (701-710) | 8/10 landed; a wrong isolation in 1 | **10/10 landed; none** ✅ |
| Two faults, 30 missions (seeds 701-705) | 9/30 landed; a wrong isolation in 11 | **8/30 landed** ❌; a wrong isolation in 7 |

It **failed the two-fault rule** (land at least as many missions), so it wasn't added or adjusted. With the fix, 5 two-fault missions hit the ground too fast after **running out of fuel**. Four of them had landed without the fix, but with only 4-6 kg left. The old cautious mode slows the descent again for each isolated sensor, which probably uses too much fuel. The results, test and code changes are in `docs/reports/final_build_2026-12-01/velocimeter_fix_not_used/`.

### Second test: crash fix + one cautious response + fuel check (failed, not in the app)
This used the same crash fix, but became more cautious only **once**. It slowed down and hovered longer only if there was enough fuel to land, plus 10% extra and 25 kg in reserve. The pass rules were set before any missions with this fix ran. There were 81 mission setups, each flown once with the app's current code and once with the fix (162 missions, no errors). New seeds 911-920 were used, plus the known seed 605 crash.

| Test | Current app | With the fix | Rule |
|---|---:|---:|---|
| Seed 605 | Crashed | **Landed** | ✅ |
| No fault, or one radar, laser or TRN fault: good results | 20/20 | 20/20 | ✅ |
| Velocimeter fault only: landed | 8/10 | **9/10** | ❌ Seed 912 newly crashed |
| Two faults: landed | 8/45 | **18/45** | ❌ One mission ran out of fuel |
| Velocimeter drifts, then the laser stops: landed | **5/5** | 4/5 | ❌ Seed 912 newly crashed |
| **All new-seed setups: landed** | 41/80 | **51/80** | - |
| **All new-seed setups: missions with a wrong isolation** | 36 | **21** | - |
| **Two-fault missions that ran out of fuel** | 6 | **1** | - |
| **Two-fault missions that used ABORT** | **10** | 16 | - |

- **Better overall, but not safe enough to use:** it fixed most of the fuel problem and landed more missions, but failed 3 of its 6 rules. It wasn't tuned or added to the app.
- **New problem: sideways speed.** All 4 missions that newly failed used **seed 912**. They touched down at **0.57-0.59 m/s sideways** (limit 0.5 m/s), with 41-43 kg of fuel left. These are 4 fault cases from one seed, not 4 independent results.
- **Possible cause, not tested:** the fix makes ASTRA less sure of its sideways speed too, even though the fault only affected vertical speed. This may let noisy TRN readings affect sideways speed more.
- **More ABORTs:** two-fault missions used ABORT more often with the fix (10 -> 16). With the fix, all 5 velocimeter + radar faults at 45 s and all 5 velocimeter + TRN faults at 45 s used it, and none of them landed.
- **One crash got much worse (seed 911, velocimeter + TRN at 45 s):** with the fix, ASTRA changed landing site **15 times**, ran out of fuel and hit the ground at **22.6 m/s**, with a 461.5 m position error. Without the fix, it crashed at 5.9 m/s, with 42.5 kg of fuel left. **After losing the velocimeter and TRN, it shouldn't keep changing site using a position it can't trust.**
- **Still unsolved:** when radar or TRN drifted 10 s after the velocimeter, neither version landed any of the 10 missions. All 10 had a wrong isolation with both versions. With laser drift, the fix landed 5/5 (current app: 0/5), but all 5 still had a wrong isolation. **Landing doesn't mean the sensor decision was right.**

Results and code changes: `docs/reports/combined_fix_test/`.

### Known problems
| Priority | Problem | What to do |
|---|---|---|
| **1. High** | **Velocimeter faults aren't safe in the app's old rules.** A working radar can be isolated as well. ASTRA can also reject every correct height reading and crash, as in seed 605. | Don't demo them. See section 4. |
| **2. High** | Vikram's camera caused ABORT and 81-82 site changes in all 3 earlier tests. | Use LiDAR. |
| **3. High** | MPC crashed with a velocimeter fault using both old and new rules (one run each). | Don't demo it. |
| **4. Medium** | The network's training range is checked only before a mission. Changes during the mission, such as more wind or sensor noise, rely on the guard. In earlier tests with another model, the guard missed extra sensor noise. | Use PID, or the tested AI guard demo. |
| **5. Medium** | There's no login or encryption. Other websites can't use the API from a browser, but programs on this computer still can. | Don't put it online or use it on a shared computer. |
| **6. Medium** | The simplified Perseverance rover reached its goal in 0/2 earlier tests and has only a 20 Wh battery. | Use Pragyan, and say it's simplified. |
| **7. Low** | InSight landed 5/5 times in earlier tests, but with only about 16 kg of fuel left each time. | Review its fuel and descent settings. |
| **8. Low** | After an app update, FastAPI may eventually stop supporting one startup method ASTRA uses. Tests only show a warning for now. | Update it after the hackathon. |

**Not built:** reading CAD files directly, using STL shapes in physics, automatic control tuning, real rover models, Moon rover terrain or an ESP32 panel.

## 4. What to change next

1. **Study the sideways-speed problem before trying another crash fix.** Replay seed 912 and see whether making ASTRA less sure of its sideways speed caused the problem. If so, one idea is to reduce trust only in the height and vertical speed, then test that with new seeds. A real velocimeter fault could affect any direction, so **don't assume it's always vertical**. Find out why the fix caused more ABORTs. The combined fix failed, so don't turn it on.
2. **Find velocimeter faults sooner.** The current check can take about 30 s. One idea is to compare its speed changes with the IMU and height-sensor trends. Test it offline first. Missed faults must count as failures too.
3. **Then write a new Phase 1 plan.** The no-guess rules made no wrong isolations, but need fixes 1 and 2. Seeds **601-605, 701-710 and 911-920 have been used**. Two older tests use at least one seed from 801-810, so don't call that set new. Keep 501-510 for one final test only.
4. **Test a real file from the team's CAD converter,** then fix any format problems.
5. **Check the network's possible false alarm.** Also check its training range during a mission, not just before it. *(The check before a mission is done.)*
6. **Fix Vikram's camera.** Test MPC separately.
7. After that, consider real rover models, CAD import and an ESP32 panel.

## 5. Problems fixed during this build

| Problem | Fix |
|---|---|
| The page reloaded the first time the STL viewer opened | Vite now prepares the viewer when it starts |
| Training couldn't be stopped in the app | Added **Stop training**, which also ends its workers |
| Training started in the app could show as running after a backend restart | It now shows as **interrupted**. The run you stopped earlier is marked **stopped**. |
| The network froze after training, before its result was saved | Starting new worker processes with `fork` can freeze PyTorch. It now starts fresh processes, and scores are saved before the guard step. The run was finished with the **same model, test flights and pass rules**. The model's fingerprint stayed the same. |
| The training page couldn't show the network's results | Added its results, PID's results and the pass rules |
| Three pages scrolled sideways on a phone | Fixed them with a phone-only style |
| Empty STL files showed an unclear error | Added a clear message |
| The network had no training-range warning | Added one, plus a tested AI guard demo |

## 6. Before the final demo

**You still need to:**
- [x] Full check on the final release: 288 tests passed. If you change any code, run it again.
- [ ] Restart the computer, then use **Start ASTRA.bat** and check the demo.
- [x] 5 automated rehearsals: 25/25 steps passed.
- [ ] Practise the speech and clicks together, and time them.
- [ ] Test a real converter file, or say clearly that it hasn't been tested.
- [ ] Record a backup video and label it as a recording.
- [x] The new judge guide is `docs/final/ASTRA_Judge_Guide.pdf`. Don't use the old Round 2 PDF.
- [ ] Update the slides to match the new guide.
- [ ] Make sure every presenter can explain the Phase 1 result and the AI network's limits.

**Suggested demo:** lander import → crash warning → **Radar fault** → saved report card, including its failure → **AI guard**. Practise it before choosing it.

**During the demo:** use PID and LiDAR for Vikram. Don't start training or a report card during a live mission. Keep Docker open and the computer awake.

## 7. What you can say

> "ASTRA lets you import a lander as JSON, checks whether it can stop, tests it in our simulation, and reports every pass and failure."

> "We trained a small neural network to copy PID. It landed within 10 m in all 50 new simulation tests. PID is still our default. In a demo outside the network's training range, the guard switched control to PID."

> "Our new sensor rules never isolated a working sensor in 110 development missions. But they missed some faults and failed our landing tests, so we kept them off."

**Don't say:** "all sensor faults are fixed", "the AI uses reinforcement learning", "the AI is better than PID", "the guard prevented a crash", "ready for real flight", "100% accurate", "certified", or "CAD and STL control the physics".

## 8. Where everything is

| What | Where |
|---|---|
| Full test notes | `TEST_REPORT.md`, section 13 |
| Phase 1 results | `docs/reports/phase1_finish/` |
| Combined fix test (failed) | `docs/reports/combined_fix_test/` |
| Seed 605 replay and the first fix that wasn't used | `docs/reports/final_build_2026-12-01/` |
| Final checks and AI training results | `docs/reports/final_build_2026-12-01/` |
| Trained network | `machine_learning/checkpoints/touchdown_ppo_clone_20261201_150601/` |
| Original staged code and plan | `FINAL_BUILD_README.md` (**already added; don't add it again**). The app also has later fixes. |
| Backup of files changed by the README | `ASTRA-before-groups-ABCDE-20261201-203504` (next to ASTRA) |

To hide the trained network, move its folder out of `machine_learning/checkpoints` and refresh the app. The **AI guard** demo will then show an error, so don't use it.
