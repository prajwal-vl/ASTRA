# ASTRA testing and presentation guide

Use this guide to test Release 2 yourself, then practise the presentation. The expected results come from earlier simulations, so **they aren't a promise**. If your result is different, write it down instead of changing the code before the presentation.

## 1. What works

| Feature | Status | Show it? |
|---|---|---|
| **Moon and Mars landings with PID** | ✅ Working | Yes |
| **Finding one drifting sensor** | ✅ Working | **Yes: main feature** |
| **Finding two faulty sensors** | ✅ Working in our tests, but not for every possible pair | **Yes: main feature** |
| **Finding late hazards with Vikram's camera** | ✅ Working in our tests. Practise the button first. | Yes |
| **Customize mission** (lander, environment, sensors, faults and landing) | ✅ Working | **Yes: main feature** |
| **CAD measurements** | ✅ Works for shape. You enter fuel, thrust and Isp. | Yes |
| **Saving and opening mission JSON** | ✅ Working | Yes |
| **Crash warning** | ✅ Working, but approximate | Yes |
| **Decision log, replay and PDF or JSON results** | ✅ Built | Replay is a good backup |
| **Neural network that copies PID, with a guard** | ✅ Only for the default Mars lander | Only if judges ask |
| **Report card and automatic tuning** | ✅ Built, but takes several minutes | Use a result you made earlier |
| **Pragyan and Perseverance rovers** | ✅ Work in small tests. Avoid Perseverance on terrain 3. | Optional |
| **MPC** | ⚠️ Experimental | No |
| **ESP32 panel** | ⚠️ Only the simulated panel was tested | No, unless you test your board |
| **Your friend's converter files** | ❌ No real file has been tested | Only after you test one |
| **Final test on unseen missions** | ❌ Not run | Never say it passed |

## 2. Before you test

1. Keep Docker Desktop open. Start ASTRA with **`Start ASTRA.bat`**, then open http://127.0.0.1:5173.
2. Press **Ctrl+F5**, then open **Landing**.
3. Plug in the laptop and turn off sleep. Close heavy apps.
4. **Don't change code or run a report card, tuning or training during a mission.**
5. After loading a demo, **check the speed beside Start**. It may still show the last speed you used. The choices are **0.5x, 1x, 2x, 4x, 8x, 16x and max**.

**8x should run at about 8 times real speed on this laptop.** A 205-second Vikram landing should take about 26 seconds, but the time can change if the laptop is busy.

## 3. Test the features

Do these tests in order. The first six matter most.

### Test 1: normal landing (about 30 s)
1. Click **Normal landing**, choose **8x**, then press **Start**.
2. **Pass:** it lands, doesn't blame a sensor and doesn't change site.
3. **Expected:** about 0.20 m from the target, with about 70.6 kg of fuel left.

### Test 2: speed sensor fault (about 40 s)
1. Click **Speed sensor fault**, choose **2x**, then press **Start**.
2. Open the **Sensor health** tab below the 3D view. The fault begins at 20 s.
3. When ASTRA finds the fault at about 26 s, switch to **8x**.
4. **Pass:** only the **velocimeter** is isolated, and the lander lands. **Expected:** about 0.18 m from the target.

### Test 3: two faults (about 40 s)
1. Click **Two faults**, choose **4x**, press **Start**, and open **Sensor health**.
2. The velocimeter fault begins at 20 s and should be found at about **26 s**. The radar fault begins at 30 s and should be found at about **48.5 s**.
3. Then switch to **8x**.
4. **Pass:** only those two sensors are isolated, and the lander lands. **Expected:** about 1.15 m from the target.

### Test 4: late hazard (about 50 s; practise this most)
**The button works for only about 7 simulated seconds: about 7 real seconds at 1x, but less than 1 second at 8x.**

1. Click **Late hazard**, choose **8x**, then press **Start**.
2. While it's hovering near **150 m**, and **before about 160 s**, switch to **1x**.
3. Between **120 m and 60 m** (about 171-178 s), click **Add the hazard now**.
4. When the target changes, switch back to **8x**.
5. **Pass:** it changes to a safe site and lands. If you miss the button, press **Reset** and try again.

> **Try this exact test before presenting.** Our check in the final app used a larger **22 m** hazard, but this button adds a **6 m** one. Earlier simulations with a 6 m hazard worked at about 120 m and 60 m. **We haven't repeated that in the final app.** Heights between them weren't tested either, so click as soon as the button turns on.

### Test 5: Vikram on Mars (about 1 min)
1. Open **Customize mission**. Under **Copy a spacecraft**, choose Vikram, then click **Copy and edit**.
2. In **Environment**, find **Use the environment from** and choose **Mars**.
3. Open **Check and fly**. **Pass:** it asks for Vikram's missing drag coefficient (`drag_cd`).
4. In **Spacecraft**, enter **1.1** as the drag coefficient. **This is only an example, not Vikram's real value.**
5. Return to **Check and fly**. **Pass:** it says the landing is **impossible**, because the engines give only about **0.86 times** the lander's weight. **Don't fly it.**

### Test 6: your own mission (about 1 min)
1. In **Customize mission**, go to **1. Start** and open `docs/examples/cad_test_mission.json`.
2. In **Sensors and faults**, show the sensor guide and the radar fault.
3. In **Check and fly**, click **Save and set up this mission**, then accept the message.
4. Choose **8x** and press **Start**.
5. **Pass:** only the radar is isolated, and the lander lands. **Expected:** it finds the fault about 5 s after it starts, then lands about **0.35 m** from the target.
6. Open the same JSON again. **Pass:** it gets a new id, so it doesn't replace the saved mission.

**This is a test box, not a real spacecraft.** Its mass, engine and limit values are test values.

### Test 7: CAD measurements (about 1 min)
1. In **Customize mission**, go to **1. Start** and click **Start from a CAD file**. Choose `docs/examples/test_lander.stl`.
2. Choose **m** for units, **Z** for up and **1000 kg** for the total mass. Click **Measure this model**.
3. **Expected:** a 2 x 2 x 1.5 m closed solid, with a footprint radius of about **1.414 m**, a drag area of **4 m²** and inertia of about **520.8, 520.8 and 666.7 kg m²**.
4. Enter a name and click **Continue**. **Pass:** measured values are filled in, and fuel, thrust and Isp say **Needed**.
5. Enter **800** for mass without fuel and **300** for fuel mass. **Pass:** it says the total doesn't match the CAD mass of 1000 kg. Change the fuel to **200**, and that error should disappear.

### Test 8: wrong or missing values (about 1 min)
| Try this | Expected result |
|---|---|
| Open `docs/examples/incomplete_lander.json` | Missing values say **Needed**, and it says ASTRA doesn't use `colour` |
| On the Moon with no air, set the wind to `5 0` | Blocked, because there's no air |
| Set gravity to `-1` | Blocked |
| Choose **No** for both radar and laser | Blocked: choose at least one |
| Choose **No** for both TRN and the velocimeter | Blocked: choose at least one |
| Add a fault that starts at 5 s | Warns that faults in the first 10 s may not be found |

### Test 9: extra features (if you have time)
| Feature | How to test it | What to look for |
|---|---|---|
| **Impossible start** | Click the demo and read the warning. You can fly it as a planned crash. | Crash at about 23.4 s |
| **AI guard** | Click the demo, choose **8x** and press **Start** | The guard gives control to PID, which lands about 0.69 m away |
| **Replay** | After a landing, click **Play back this landing** | The saved flight plays in 3D |
| **Decision log** | During or after a mission, open the **Decisions** tab below the 3D view | It explains why ASTRA acted |
| **Report card** | Load Vikram, open **Report card** and click **Run report card** | Wait for it to finish, then write down every failed check. **Older cards may be from Release 1, so check the date.** |
| **Automatic tuning** | Load a lander, open **Automatic tuning** and click **Start tuning** | Takes several minutes. It offers only settings that pass, so it may offer none. Saving them hasn't been tested in the app. |
| **Rovers** | Open **Rover** and choose Pragyan, or Perseverance on terrain 1 or 2 | Write down the result. A safe stop isn't the same as reaching the goal. |

### Test 10: your friend's converter
1. Open a real converter file in **Customize mission → 1. Start**.
2. Check **every value and unit** against the original design. ASTRA can't tell if a believable value is wrong.
3. Write down everything marked **Needed** or **Not used**, and find the missing values in the design documents. **Don't guess them.**
4. Only say the converter works with ASTRA if you tried a real file and checked every value.

## 4. Record your results

Run Tests 2, 3, 4 and 6 **three times each**. Repeating the same demo shows that it works reliably, but **it isn't new proof of safety**. Don't report it as a success rate. Write down failures too.

| Test | Run 1 | Run 2 | Run 3 | Sensor or site choice correct? | Notes |
|---|---|---|---|---|---|
| 1. Normal landing | | - | - | | |
| 2. Speed sensor fault | | | | | |
| 3. Two faults | | | | | |
| 4. Late hazard, **using the button** | | | | | |
| 5. Vikram on Mars warning | | - | - | | |
| 6. Your mission JSON | | | | | |
| 7. CAD measurements | | - | - | | |
| 8. Wrong or missing values | | - | - | | |
| 10. Real converter file | | - | - | | |

**If something fails,** save a screenshot and the **Result data (JSON)** (if there is one). Write down the demo, seed, speed and exact steps, then press **Reset** and try once more. If it fails again, **leave it out of the live demo**. Don't change code just before presenting.

## 5. Five-minute presentation

**Main message: "ASTRA tests whether a lander can survive when its sensors can't be trusted."**

Use three people if you can: one speaks, one controls the app, and one watches the time and has the backup video ready. **Keep talking while a mission runs.**

### Before you start
- Open ASTRA, press **Ctrl+F5**, and load **Speed sensor fault**. Choose **2x**, but don't start it.
- Save your custom mission and test it once.
- If you have an extra minute for Test 6 below, show the mission live. Otherwise, show its saved result.
- Have the judge guide and backup video ready. Don't open anything that shows private information.

### What to show and say

| Time | Do this | Say this |
|---|---|---|
| **0:00-0:30** | Show the Landing page | "A sensor can look normal but slowly become wrong, and a lander that trusts it can crash. **ASTRA is a crash-test lab for lander software.** It finds faulty sensors and tries to land safely using the others." |
| **0:30-1:20** | **Speed sensor fault:** start at **2x** and open **Sensor health**. After ASTRA finds the fault, switch to **8x**. | "The velocimeter starts drifting at 20 seconds. ASTRA isn't told. It compares filters that use different groups of sensors, and finds the group that best explains the readings. It stops trusting the velocimeter and keeps going." |
| **1:20-2:10** | **Two faults:** start at **4x**. After it finds both faults, switch to **8x**. | "Now two sensors drift. If ASTRA isn't sure which sensor is faulty, it doesn't blame one yet. It uses a safer choice while it collects more evidence." |
| **2:10-3:10** | **Late hazard:** start at **8x**, switch to **1x** while hovering, then click the button. After it changes site, return to **8x**. | "The sensors are fine this time, but a new hazard appears at the landing site. The simulated camera checks nearby areas and looks for a safer site." |
| **3:10-4:10** | **Customize mission:** show Vikram on Mars and its warning. | "You can use any lander in any environment within our limits. ASTRA won't guess Vikram's missing drag value. We'll enter an example value, and it warns that the engines are too weak for Mars." |
| **4:10-4:40** | Go back to **1. Start**, open `cad_test_mission.json` and show its values, sensors and fault. | "CAD gives us the shape, and engineers add the other values. One JSON file holds the whole mission, so a team can share it and run it again." |
| **4:40-5:00** | Stop and face the judges | "**All 384 automated software tests passed.** Everything here is simulated, and the unseen final test hasn't been run. ASTRA helps teams find failures before testing real hardware. Thank you." |

**If you're running late,** skip **Two faults** first, then **Late hazard**. Always keep **Speed sensor fault** and **Customize mission**.

**If you have an extra minute,** run the saved custom mission from Test 6 at 8x.

### If something goes wrong

| Problem | What to do |
|---|---|
| You miss the hazard button | Say, "This button only works at heights we've tested," then move on. |
| The app freezes | Press **Ctrl+F5** once. If that doesn't work, play the backup video and say **"This is a recording."** |
| A mission crashes | Don't hide it. Say, "This is the kind of failure ASTRA is built to find. We'd save it and investigate." **Don't guess the cause.** |
| Docker stops | Use the backup video. Don't rebuild the app in front of the judges. |

## 6. Questions judges may ask

| Question | Answer |
|---|---|
| **What's new about it?** | "It brings fault-tolerant landing, custom missions and clear failure reports together. The main improvement is comparing different groups of sensors instead of relying on one filter." *(Don't say nobody else has done this.)* |
| **Where's the AI?** | "The main autonomy uses explainable models for navigation, fault detection, hazard checks and site choice. We also have a neural network that copies PID, with a guard. PID is the default." |
| **Is it reinforcement learning?** | "Not the network we're using. It learned by copying PID. Our earlier reinforcement learning attempts made landings less accurate." |
| **How much better is the new navigation?** | "In our development tests, it landed 282 of 284 flights, compared with 217 for the old version. It never isolated a working sensor in those flights; the old version did in 64. These tests helped us improve it, so they aren't independent proof." |
| **How do you know which sensor is wrong?** | "Each filter uses a different group of sensors. When the sensors disagree, we look for the group that best explains the readings. If more than one explanation fits, we don't blame a sensor." |
| **Can it find every fault?** | "No. It may miss early faults, and some sensor setups don't give enough evidence. Losing every sideways sensor can cause a crash." |
| **Can it use any spacecraft?** | "It can try any lander whose values are complete and within our limits. Custom missions are always marked unchecked, and a safe landing isn't guaranteed." |
| **What does CAD give you?** | "Size, footprint and drag area. For a closed solid, it can also estimate the centre of mass. If we enter the mass, it can estimate inertia, assuming the mass is spread evenly. Fuel, thrust and Isp must be entered." |
| **Does your converter work?** | Only say yes if you've tried a real file and checked its values. Otherwise: "ASTRA can read the format we've defined, but we haven't tested a real converter file yet." |
| **Is it ready for real spacecraft?** | "No. It's a simulation tool. Real use would need checks against real data, hardware tests, independent reviews and certification." |
| **What do the 384 tests prove?** | "They check that the software behaves as expected. They don't prove that every landing will be safe." |
| **Did you use AI to build it?** | "Yes, for coding, testing and documents. We chose the direction and can explain the system and its limits." |
| **What's next?** | "Run the unseen test and report every result, test real converter files, show the CAD shape in the landing view, and compare the models with real data." |

## 7. Don't say

- "It's 100% accurate", "every landing is safe", "it finds every fault", "it's certified" or "it's ready for flight"
- "The final test passed" or "MPC is proven"
- "We tested a real ESP32 board" or "the converter works", unless you've tested it yourselves
- "The AI is better than PID" or "the network uses reinforcement learning"
- "CAD tells us the fuel, thrust or Isp"
- The success rate in **History**. It includes planned crashes and repeated tests.

## 8. Final checklist

- [ ] Tests 1-8 done, with every result written down
- [ ] Late hazard tried three times **using the real button**
- [ ] Custom mission saved and tested
- [ ] Presentation timed at least twice, with everyone knowing their part
- [ ] Backup video recorded and clearly labelled
- [ ] Slides match this guide
- [ ] Laptop charged, sleep turned off and Docker running
- [ ] No more code changes
