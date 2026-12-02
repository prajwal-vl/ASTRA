# Start here: ASTRA

ASTRA is a **crash-test lab for planetary lander software**. Build a custom mission from CAD, JSON or a built-in spacecraft. Choose its planet, sensors and faults, check whether it can stop, then fly it. **It's only a simulation, not flight software.**

## Start ASTRA (Windows)

**You need:** Windows 10 or 11, [Docker Desktop](https://www.docker.com/products/docker-desktop/) and about 10 GB of free space. The first start also needs the internet.

1. If you have a ZIP, right-click it, choose **Extract All** and open the extracted `ASTRA` folder. **Don't run ASTRA from inside the ZIP.**
2. Double-click **`Start ASTRA.bat`**. The first start can take 10-20 minutes; later starts are much faster. Docker Desktop may open and ask you to accept its terms.
3. ASTRA opens in your browser. You can also go to **http://127.0.0.1:5173**.

**To stop:** double-click **`Stop ASTRA.bat`**. Your missions and landers are kept. If something is still running, it asks before stopping.

- If you don't stop ASTRA, it starts again when Docker Desktop opens.
- **After changing any code,** run this from the ASTRA folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_astra.ps1 -Rebuild
```

> **Never run `docker compose down -v`.** It permanently deletes saved missions and landers.
> Every copy of ASTRA on this computer shares the same saved data. Run only one copy at a time.

## Try it: 5-minute demo

Open **Landing**. Choose **8x** speed unless the step says otherwise. **`TESTING_AND_DEMO_GUIDE.md` has the full steps, expected results and presentation script.**

1. **Speed sensor fault:** load the demo and press Start. Open **Sensor health** to see ASTRA find the faulty velocimeter, then land with the other sensors.
2. **Two faults:** ASTRA finds both faulty sensors without being told which ones they are.
3. **Late hazard:** start at 8x, **then switch to 1x while it hovers near 150 m**. Click **Add the hazard now** between 120 m and 60 m. You have only about 7 seconds at 1x. Practise this first. ASTRA's camera finds it, and the lander moves to a safe place.
4. **Customize mission:** choose **Copy a spacecraft → Vikram**, then **Mars** as its environment. ASTRA asks for a drag value. Enter one (such as 1.1) to see the crash warning: **Vikram's engines are too weak for Mars**. Don't fly it.
5. **Your own mission:** open a saved mission JSON or start from CAD. Show the sensor fault guide, then **Save and set up this mission**. Prepare and test this mission before the demo.

**Don't run a report card, automatic tuning or AI training during a live mission.** Use only the results in `FINAL_STATUS_REPORT.md`, not the success rate in the mission history.

## Make a custom mission

Open **Landing**, then **Customize mission** under **More tools**:

| Step | What you do |
|---|---|
| **1. Start** | Copy a built-in spacecraft or saved mission, open a JSON file, measure a CAD file (STEP, IGES, STL, OBJ, PLY or GLB), or use a blank form |
| **2. Spacecraft** | Enter mass, thrust, fuel, size and landing limits. **ASTRA never guesses required values.** CAD gives only the shape's values, so you must enter fuel, thrust and Isp. |
| **3. Environment** | Use the Moon, Mars or a saved mission's environment, then change gravity, air, wind, ground, rocks and sunlight. Impossible values are blocked. |
| **4. Sensors and faults** | Choose the sensors, read which faults ASTRA can usually find, and add faults |
| **5. Landing** | Set the start, target, hovers and controller |
| **6. Check and fly** | Fix any problems, read the crash warning, then save, download or fly |

- **One JSON file holds the whole mission,** so you can share it or import it again. Use **Example mission file** to see the format. ASTRA also accepts older lander files and simple lists such as `{"dry_mass": 500, "isp": 310}`. It lists anything it doesn't use. **The team's real converter files haven't been tested.**
- Custom missions are always marked **unchecked**. Results for one spacecraft and planet don't apply to another, and **a safe landing isn't guaranteed**.

## What works

Each result comes from a small number of simulations. See `FINAL_STATUS_REPORT.md`.

| Feature | Notes |
|---|---|
| **Moon and Mars landings** | PID is recommended. Vikram uses its own camera. |
| **Fault-tolerant navigation** | Finds drifting sensors and keeps landing with the others. It doesn't cover every fault. |
| **Custom missions, CAD and JSON** | See above. CAD gives the shape only, and the landing view still uses ASTRA's standard lander. |
| **Crash warning** | An approximate check before a mission |
| **Late hazards and report cards** | Failed checks are always included. |
| **Automatic tuning** | Tests new control settings on different missions and saves them only if they pass. Takes several minutes. |
| **Pragyan and Perseverance** | Use their published main sizes. Some other details are assumed. Pragyan uses simplified Moon ground. |
| **Neural network and guard** | It copies PID and works only with the default Mars lander. It uses the older navigation. |
| **Fault panel (ESP32)** | The simulated panel works. **A real board hasn't been tested.** See `hardware/README.md`. |

## Known limits

- **Not run:** the one-time final test on unseen missions. Don't say it passed. (The full software test suite did pass: 384 tests. That's a separate check.)
- **MPC is experimental.** Its last fix has had only a few checks, so use PID.
- **Faults in the first 10 seconds** may not be found. **If every sideways sensor fails,** the lander can crash. With fewer sensors, ASTRA can't always tell which one is faulty.
- **Perseverance on terrain 3** stops safely because the gaps are too narrow. Terrains 1 and 2 worked in our tests. Rover fault detection hasn't been tested with either real-size rover.
- **Apollo landings** don't use the new fault detection.
- **Not built:** your CAD shape in the landing view, rover import from CAD or JSON, and reading materials or parts from CAD.

**Don't call ASTRA ready for flight, certified or 100% accurate.** The network doesn't use reinforcement learning, and we haven't shown that it's better than PID.

## Security and privacy

- ASTRA is available **only on this computer**. Its database isn't open to the network, and browser rules stop other websites from using its API.
- **It has no login or encryption.** Don't put it online or use it on a shared computer.
- Saved missions and landers stay in Docker on this computer. Only import lander designs you have permission to use.

## If something goes wrong

| Problem | What to do |
|---|---|
| **Docker isn't running** | Open Docker Desktop, wait until it's running, then start ASTRA again. |
| **Port 5173 or 8000 is being used** | Close any old ASTRA developer window (`npm run dev`) or other app using that port, then try again. |
| **The page is blank or out of date** | Press **Ctrl+F5**. If you changed any code, use the `-Rebuild` command above. |
| **The first start fails** | Check your internet connection and free disk space, then try again. Don't delete Docker volumes. |
| **You can't choose the neural network** | `machine_learning/checkpoints` is missing a network that passed its tests. PID still works. |
| **The neural network is blocked** | Use PID, or choose **Flag + hand over to PID**. |

## More information

| File | What it's for |
|---|---|
| `docs/final/ASTRA_Judge_Guide.pdf` | 5-minute pitch, answers and demo |
| `hardware/README.md` | How to set up the fault panel |
| `TESTING_AND_DEMO_GUIDE.md` | How to test each feature, plus the presentation script and likely questions |
| `FINAL_STATUS_REPORT.md` | What works, what doesn't and what to do next |
| `TEST_REPORT.md` | Detailed test history. Newer sections replace older results. |
| `README.md` | Technical background. Some details are older, so use this guide for setup. |
| `scripts/final_check.ps1` | Full checks for developers, using a temporary database. Install Node.js and run `npm ci` in `frontend` first. |
