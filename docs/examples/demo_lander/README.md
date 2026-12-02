# ASTRA demo lander

A sample spacecraft for showing the CAD import. It's a made-up lander, **not a real spacecraft**.

| File | What it is |
|---|---|
| `ASTRA_demo_lander.stl` | The CAD model, in metres with Z up: an octagonal body, main engine, top deck, antenna, four legs with struts and footpads, and fuel tanks |
| `ASTRA_demo_lander.glb` | The same model in colour, for other 3D viewers |
| `ASTRA_demo_lander_mission.json` | A ready mission: the values ASTRA measured from the CAD file, plus sample engine values. It's set on the Moon, with all five sensors, LiDAR and a radar fault at 20 s. |

## Demo (about 2 minutes)

1. Open **Landing**, then **More tools > Customize mission**. Click **Start from a CAD file**.
2. Choose `ASTRA_demo_lander.stl`. Set **Units** to **m**, **Which way is up?** to **Z** and **Total mass** to **1000**. Click **Measure this model**.
3. Show the 3D preview and the measured values:

   | Value | Measured |
   |---|---|
   | Size | 2.55 × 2.55 × 2.32 m |
   | Closed solid | 18 parts |
   | Footprint radius | 1.730 m |
   | Drag area | 6.484 m² |
   | Centre-of-mass height | 1.101 m |
   | Inertia | 301.5, 301.7 and 388.6 kg m² |

4. Say: **"A shape can't tell us fuel, thrust or Isp, so those come from the design team. This file already includes them."**
5. Go back to **1. Start**. Under **Open JSON**, choose `ASTRA_demo_lander_mission.json`.
6. Open **4. Sensors and faults** to show the sensor guide and the radar fault. Then open **6. Check and fly**.
7. Click **Save and set up this mission**, choose **8x** and press **Start**. Open **Sensor health** to show the radar being isolated.

If the mission was saved before, ASTRA gives the new copy a different id, so the earlier one isn't replaced.

## Tested results

| Seed | Result |
|---|---|
| 1003 | Landed 0.25 m from the target with 99 kg of fuel left. The radar was isolated at 23.5 s. |
| 1004 | Landed 0.48 m from the target. The radar was isolated at 22.5 s, and there was one site change. |

These are simulation results only. Other seeds or settings can give different results.
