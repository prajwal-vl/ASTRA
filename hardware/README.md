# ASTRA fault panel

Turn on a slow sensor fault with a physical panel, and watch ASTRA find it. There are three ways to use it:

| | What you need | What it is |
|---|---|---|
| **Virtual panel** | Python 3.10+ | Sends the same signed messages from this computer. **Not real hardware.** |
| **Wokwi** | Wokwi in VS Code and its private gateway | A **simulated** ESP32. Check which Wokwi plan you need. |
| **Real ESP32** | ESP32 board, slider, 2 buttons, LED with a 220 ohm resistor, SSD1306 screen, trusted Wi-Fi | The real panel |

```
panel  --signed message-->  panel_relay.py  --checked message-->  ASTRA (this computer only)
```

Only the relay accepts panel messages. ASTRA's API has no login, so never open port 8000 to other devices. Never expose either port to the internet.

## Virtual panel

1. Start ASTRA, set up a landing mission and start it.
2. In one terminal, run `python hardware/panel_relay.py`
3. In another, run `python hardware/panel_simulator.py radar 1.0 --seconds 30`

## Wokwi or a real ESP32

1. In `esp32_panel/src`, copy `secrets.example.h` to `secrets.h`. **Never share `secrets.h`.**
2. Run `python hardware/panel_relay.py --show-key` and paste the key into `secrets.h`. The key is stored outside the project.
3. For a real board, also enter your trusted Wi-Fi details, set the channel to `0`, and use `http://YOUR-COMPUTER-IP:8090`.
4. Build with PlatformIO: run `pio run` in `esp32_panel`. For a real board, run `pio run -t upload`.
5. Start the relay. Wokwi uses `python hardware/panel_relay.py`. A real board needs `python hardware/panel_relay.py --lan`.
   Windows may ask about firewall access. If you choose to allow it, allow **private networks only**, and stop the relay after the demo.

| Part | ESP32 pin |
|---|---|
| Slider signal | 34 |
| SELECT button (other side to GND) | 18 |
| FAULT button (other side to GND) | 19 |
| LED, through a 220 ohm resistor | 2 |
| Screen SDA and SCL | 21 and 22 |

Power the slider and screen from **3.3 V**, not 5 V.

## How to use it

- **SELECT** chooses a sensor while the fault is off. The **slider** sets how fast it drifts. **FAULT** turns the fault on or off.
- Laser and speed camera faults work only if the lander has those sensors.
- The panel can't change or clear faults set by the app or a schedule.
- Resending the same fault doesn't restart it.
- If the panel is silent for more than 5 s, ASTRA clears the panel's faults.
- A new mission starts without panel faults. Turn FAULT off, then on again.

## Security

- Each message is signed with the key. ASTRA refuses wrong keys, changed messages and copies of old messages.
- **Messages aren't encrypted**, so people on the same Wi-Fi may be able to read them. They still can't make their own without the key.
- To make a new key, delete the old key file, restart the relay and update `secrets.h`. If the key file isn't valid, the relay shows where it is.
