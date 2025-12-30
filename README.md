# Cat wheel speedometer
 Track your cat's exercise on a wheel with this ESPHome speedometer!

## Parts List
- ESP32 or ESP8266 microcontroller (e.g., Wemos D1 Mini, NodeMCU, etc.)
- KY-025 reed switch sensor (or similar magnetic sensor) 
- Small breadboard and jumper wires
- Strong magnets (to attach to the wheel) - I used N52 neodymium magnets 25 x 2 mm round
- (Optional) Nextion display for real-time speed/distance display

## Component Connections
Reed Switch Module (KY-025 or similar):
  [+]  -> ESP32 3.3V
  [G]  -> ESP32 GND
  [D0] -> ESP32 GPIO 14 (digital output)
  [A0] -> Not connected (we're using digital output only)

Nextion NX3224T028_011 Display (2.8" 320x240):
  [+5V] -> ESP32 5V (VIN pin)
  [GND] -> ESP32 GND
  [TX]  -> ESP32 GPIO 16 (RX2)
  [RX]  -> ESP32 GPIO 17 (TX2)

Note: Reed switch D0 output goes LOW when magnet is detected.

### Detailed Pin Connections

| Component   | Pin | ESP32 Pin     | Notes                       |
| ----------- | --- | ------------- | --------------------------- |
| Reed Switch | +   | 3.3V          | Power supply                |
| Reed Switch | G   | GND           | Ground                      |
| Reed Switch | D0  | GPIO 14       | Digital output (active LOW) |
| Reed Switch | A0  | NC            | Not used                    |
| Nextion     | +5V | VIN (5V)      | Power supply                |
| Nextion     | GND | GND           | Ground                      |
| Nextion     | TX  | GPIO 16 (RX2) | Serial receive              |
| Nextion     | RX  | GPIO 17 (TX2) | Serial transmit             |

### Physical Wiring Notes

1. **Reed Switch Mounting**: Mount the reed switch module on the stationary base/frame of the wheel
2. **Magnet Placement**: Attach magnets to the rotating rim - space evenly (>4 magnets recommended)
3. **Gap Distance**: Position magnets to pass within 10-15mm of reed switch during rotation. You can check this by powering the reed switch, passing a magnet by it, and looking for the LED to light up (or measuring the output voltage drop).
4. **Nextion Display**: Mount display where visible while cat is running

## Setup Instructions

Prequisites:
- Home Assistant with ESPHome installed (see https://esphome.io/)

1. Upload Configuration via Home Assistant ESPHome Dashboard
    1. Open ESPHome dashboard in Home Assistant
    1. Click "+ NEW DEVICE"
    1. Click "SKIP" when asked about wizard
    1. Give it a name: "cat-wheel"
    1. Paste the YAML configuration from `cat-wheel-speedometer.yaml.example` into the editor (with your adjustments)
    1. Click "INSTALL"
    1. Choose "Plug into this computer" for first upload
    1. After first upload, you can use wireless OTA updates
2. Configure wheel parameters (if you haven't already):
    - Open the YAML file and adjust:
      - `wheel_diameter_cm`: Measure your wheel diameter in cm
      - `num_magnets`: Set to number of magnets on your wheel
      - `reed_switch` GPIO pin if different from GPIO14