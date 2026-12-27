# Hardware Setup & Calibration — Rootline

## Parts List
| Component | Notes |
|---|---|
| ESP32 DevKit v1 (or compatible ESP32 board) | Wi-Fi + 12-bit ADC |
| Capacitive Soil Moisture Sensor v1.2 / v2.0 | Less corrosion than resistive probes |
| 1-Channel 5V Relay Module | Most boards are active-low (`LOW = ON`) |
| 5V Mini Submersible Water Pump | Use a separate 5V supply, not an ESP32 pin |
| Silicone Tubing & Water Reservoir | Keep reservoir below electronics level |
| Jumper Wires | Male-female / male-male as needed |

## Wiring Table
| Part Pin | Connect To |
|---|---|
| Moisture Sensor `VCC` | ESP32 `3V3` |
| Moisture Sensor `GND` | ESP32 `GND` |
| Moisture Sensor `AOUT` | ESP32 `GPIO34` (ADC1 input-only) |
| Relay `VCC` | `5V` |
| Relay `GND` | `GND` |
| Relay `IN` | ESP32 `GPIO26` |
| Separate 5V Pump Supply `+` | Relay `COM` |
| Relay `NO` (Normally Open) | Pump `+` |
| Pump `-` | Separate 5V Pump Supply `-` |

> **Electrical Safety:** Never power the pump directly from an ESP32 GPIO pin. Keep water, tubing, and the reservoir physically separated from the ESP32 and relay board.

## Firmware Configuration
1. Install **ESP32 board support** and the **ArduinoJson (v7)** library in Arduino IDE (or `arduino-cli`).
2. Copy `device/secrets.example.h` to `device/secrets.h`.
3. Fill in:
   - `WIFI_SSID` and `WIFI_PASSWORD`
   - `SERVER_URL` (your computer's LAN IP, e.g. `http://192.168.1.10:8000/api/reading`)
   - `DEVICE_KEY` (must match `ROOTLINE_DEVICE_KEY` on the server)
   - `PLANT_ID` (matches a plant ID in the dashboard, e.g. `monstera`)
4. Upload `device/plant.ino` to your ESP32.

## Soil Moisture Sensor Calibration
Capacitive sensors output a **higher** raw ADC value when dry and a **lower** raw ADC value when wet.

1. Open Serial Monitor at `115200` baud.
2. Hold the sensor in **completely dry soil** (or dry air) and note the `raw=` value → set `DRY_RAW`.
3. Place the sensor in **thoroughly watered soil** (do not submerge the top electronics!) and note the `raw=` value → set `WET_RAW`.
4. Re-upload `device/plant.ino`.

## Running the Server in Hardware Mode
```powershell
$env:SIM="0"
$env:ROOTLINE_DEVICE_KEY="your-random-key"
python server.py
```
Allow Python through Windows Defender Firewall on your **Private** network so the ESP32 can reach port `8000`.
