# Classic AUTOSAR DBC & Modular Live CAN Simulation Example

**English** | [繁體中文](README.zh-TW.md)

This example demonstrates a complete Classic AUTOSAR-oriented CAN workflow using `cantools`, `python-can`, and `submodules/autoas-as`-compatible configuration:

1. Build a Classic AUTOSAR DBC (`my_vehicle.dbc`) with bidirectional messages, **E2E Profile 11**, Initial/Invalid (SNA) values, UDS diagnostic frames, and Vector/AUTOSAR attributes.
2. Provide matching `autoas-as` BSW configs (`autosar_config/Com.json` & `E2E.json`) that directly consume `my_vehicle.dbc`.
3. Run a **modular, generic DBC-driven live CAN simulator** (`sim_live.py`) featuring a physical engine thermal model, real E2E Profile 11 CRC/Counter computation, interactive sliders, live plots, and simultaneous `.csv` / `.asc` / `.blf` logging.

---

## Directory Structure

```text
example/
├── build_dbc.py                # Generates Classic AUTOSAR-compatible my_vehicle.dbc
├── sim_live.py                 # Thin CLI entry point (python example/sim_live.py <file.dbc>)
├── sim_modules/                # Modular simulation components
│   ├── dbc_loader.py           # Generic DBC parser & SignalSpec range/unit discovery
│   ├── physics.py              # Lumped-parameter EngineThermalModel (ODE, thermostat, fan)
│   ├── e2e_p11.py              # AUTOSAR R23-11 E2E Profile 11 (bit-compatible with autoas-as)
│   ├── logger.py               # Simultaneous .csv (headered), .asc, and .blf logger
│   ├── can_worker.py           # Virtual CAN TX/RX worker threads & shared SimState
│   └── ui_plotter.py           # Matplotlib dynamic subplots, sliders, and Pause/Start button
├── autosar_config/             # Ready-to-use submodules/autoas-as BSW configs
│   ├── Com.json                # Com config (UseDbc=true, TimeoutFactor=3, Signal Groups, E2E)
│   └── E2E.json                # E2E Profile 11 config (DataID, NIBBLE, offsets 48/56/60)
├── README.md                   # English documentation
└── README.zh-TW.md             # Traditional Chinese documentation
```

---

## 1. Classic AUTOSAR DBC Specification (`example/build_dbc.py`)

### ECU Nodes & Bus Attributes
- **Bus**: `CAN0`, `BusType="CAN"`, `Baudrate=500000`
- **Nodes (`BU_`)**:
  - `AMSC_Engine` (`ILUsed="Yes"`): Powertrain engine controller
  - `AMSC_Cluster` (`ILUsed="Yes"`): Instrument cluster
  - `Tester` (`ILUsed="No"`): External UDS diagnostic tester
- **Message / Signal Attributes**: `GenMsgSendType` (`Cyclic`/`Event`), `GenMsgCycleTime`, `GenMsgDelayTime`, `GenSigStartValue` (auto-emitted from `raw_initial`), and `VAL_` tables for enums & `SNA_INVALID` values.

### Message & Signal Matrix

| Message (ID / Type / Cycle / Delay) | Signal | Start Bit | Length | Formula | Valid Range (Init / Invalid) | Unit | Sender → Receiver |
| :--- | :--- | :---: | :---: | :---: | :--- | :---: | :--- |
| **`AMSC_EngineData`** (`0x100`, Cyclic 50 ms, Delay 10 ms) | `EngineRPM` | 0 | 16 b | `raw * 0.25` | `0..8000` (Init `0`, `0xFFFF=SNA_INVALID`) | `rpm` | `AMSC_Engine` → `AMSC_Cluster` |
| | `CoolantTemp` | 16 | 8 b | `raw - 40` | `-40..214` (Init `25 °C`, `0xFF=SNA_INVALID`) | `degC` | `AMSC_Engine` → `AMSC_Cluster` |
| | `EngineState` | 24 | 2 b | Enum | `0:OFF, 1:CRANKING, 2:RUNNING, 3:FAULT_SNA` | — | `AMSC_Engine` → `AMSC_Cluster` |
| | `CoolingFanReq` | 26 | 2 b | Enum | `0:OFF, 1:LOW_SPEED, 2:HIGH_SPEED, 3:SNA` | — | `AMSC_Engine` → `AMSC_Cluster` |
| | `EngineData_CRC` | 48 | 8 b | E2E P11 | CRC-8 SAE J1850 (`CRCOffset=48`) | — | `AMSC_Engine` → `AMSC_Cluster` |
| | `EngineData_Counter` | 56 | 4 b | E2E P11 | `0..14` (`15=INVALID`, `CounterOffset=56`) | — | `AMSC_Engine` → `AMSC_Cluster` |
| | `EngineData_DataIDNibble` | 60 | 4 b | E2E P11 | High nibble of DataID `0x0100` (`Offset=60`) | — | `AMSC_Engine` → `AMSC_Cluster` |
| **`AMSC_ClusterStatus`** (`0x200`, Cyclic 100 ms, Delay 20 ms) | `OverheatWarnLamp` | 0 | 2 b | Enum | `0:OFF, 1:WARNING, 2:CRITICAL, 3:SNA` | — | `AMSC_Cluster` → `AMSC_Engine` |
| | `ClusterMode` | 2 | 2 b | Enum | `0:SLEEP, 1:NORMAL, 2:DEGRADED_SAFE, 3:SNA` | — | `AMSC_Cluster` → `AMSC_Engine` |
| | `AmbientTempExt` | 8 | 8 b | `raw - 40` | `-40..214` (Init `25 °C`, `0xFF=SNA_INVALID`) | `degC` | `AMSC_Cluster` → `AMSC_Engine` |
| | `ClusterStatus_CRC` / `_Counter` / `_DataIDNibble` | 48 / 56 / 60 | 8 / 4 / 4 b | E2E P11 | Same P11 layout (`DataID=0x0200`) | — | `AMSC_Cluster` → `AMSC_Engine` |
| **`Diag_PhysReq_Cluster`** (`0x7E0`, Event) | `DiagReqData` | 0 | 64 b | Raw | UDS / ISO-TP physical request (`CanTp`/`Dcm`) | — | `Tester` → `AMSC_Cluster` |
| **`Diag_PhysResp_Cluster`** (`0x7E8`, Event) | `DiagRespData` | 0 | 64 b | Raw | UDS / ISO-TP physical response (`CanTp`/`Dcm`) | — | `AMSC_Cluster` → `Tester` |

### `AMSC_EngineData` (`0x100`) Byte Layout

```text
Byte 0..1 (bits  0..15) : EngineRPM (16-bit little-endian, 0.25 rpm/LSB)
Byte 2    (bits 16..23) : CoolantTemp (8-bit, offset -40 degC)
Byte 3    (bits 24..25) : EngineState (2-bit)
          (bits 26..27) : CoolingFanReq (2-bit)
Byte 4..5 (bits 32..47) : Reserved (0x00)
Byte 6    (bits 48..55) : EngineData_CRC (8-bit E2E P11 CRC-8 SAE J1850)
Byte 7    (bits 56..59) : EngineData_Counter (4-bit E2E P11 Alive Counter 0..14)
          (bits 60..63) : EngineData_DataIDNibble (4-bit E2E P11 DataID High Nibble)
```

---

## 2. Generate & Validate the DBC

Run from the project root (`C:\AUTOSAR-open`):

```powershell
# 1. Generate my_vehicle.dbc
python example/build_dbc.py

# 2. Inspect all 4 messages and bit layouts with cantools
python -m cantools dump example/my_vehicle.dbc

# 3. (Optional) Verify compatibility with submodules/autoas-as native DBC parser (requires `pip install ply`)
python -c "import sys; sys.path.append('submodules/autoas-as/tools'); from generator.dbc import parse; p = parse('my_vehicle.dbc'); print([m['Name'] for m in p['Messages']])"
```

---

## 3. Classic AUTOSAR (`autoas-as`) BSW Configuration (`example/autosar_config/`)

Ready-to-use JSON configs aligned with `submodules/autoas-as/tools/generator/Com.py` and `E2E.py`:
- **`autosar_config/Com.json`**: Loads `my_vehicle.dbc` (`"UseDbc": true`), sets `"Me": "AMSC_Cluster"`, configures `"TimeoutFactor": 3` (150 ms deadline monitoring on 50 ms `AMSC_EngineData`), defines `EngineDataGroup` & `ClusterStatusGroup` signal groups, and binds E2E Profile `P11`.
- **`autosar_config/E2E.json`**: Defines `CheckP11` for `AMSC_EngineData` (`DataID=0x0100`) and `ProtectP11` for `AMSC_ClusterStatus` (`DataID=0x0200`) in `NIBBLE` mode at offsets `48 / 56 / 60`.

---

## 4. Modular Live Simulation, E2E P11, Multi-Format Logging & Thermal Model

Launch the simulator with any `.dbc` file:

```powershell
python example/sim_live.py my_vehicle.dbc
```

### Key Features
- **Generic DBC-Driven UI**: Automatically reads message metadata, signal bounds/units, and generates matching subplots, sliders, and a non-overlapping **`Pause Sim / Start Sim`** button. Protocol/derived fields (`*_CRC`, `*_Counter`, `*_DataIDNibble`, `EngineState`, `CoolingFanReq`) are updated automatically without cluttering the plots.
- **Real AUTOSAR E2E Profile 11 (`sim_modules/e2e_p11.py`)**: Automatically computes CRC-8 SAE J1850 (`poly=0x1D`, `init=0xFF`, `xorout=0xFF`), increments the 4-bit counter (`0..14`), and packs the DataID nibble — bit-compatible with `submodules/autoas-as/infras/communication/E2E/E2E.c`.
- **Simultaneous Multi-Format Logging (`sim_modules/logger.py`)**: Closing the window saves 3 files next to the DBC:
  - `<MessageName>_sim.csv` — headered CSV with all decoded signals (Excel / pandas / PlotJuggler ready)
  - `<MessageName>_sim.asc` — Vector ASCII CAN log (SavvyCAN / CANoe ready)
  - `<MessageName>_sim.blf` — Vector Binary Log Format (SavvyCAN / CANoe ready)

### Engine Thermal Physics Model (`sim_modules/physics.py`)

When the loaded DBC contains both `EngineRPM` and `CoolantTemp`, `EngineThermalModel` is automatically enabled and the second slider becomes **`AmbientTemp`** (-20 to 50 °C):

$$
\frac{dT}{dt} = \dot{Q}_{\text{gen}}(\text{RPM}) - \left( k_{\text{amb}} + k_{\text{rad}} \cdot \alpha(T) + k_{\text{fan}}(T) \right)(T - T_{\text{amb}})
$$

| Model Component | Equation / Rule | Physical Meaning |
| :--- | :--- | :--- |
| **Heat Generation** $\dot{Q}_{\text{gen}}(\text{RPM})$ | `0` if `RPM < 50`, else $1.6 + 6.5u + 14.0u^2$ where $u = \text{RPM}/\text{RPM}_{\max}$ | Combustion heat (linear) + high-RPM friction losses (quadratic) |
| **Passive Ambient Cooling** | $k_{\text{amb}} = 0.035$ | Newton's law of cooling whenever $T > T_{\text{amb}}$ |
| **Thermostat Opening** $\alpha(T)$ | $\text{clamp}\left(\frac{T - 82}{92 - 82}, 0, 1\right)$ with $k_{\text{rad}} = 0.110$ | Closed below 82 °C for fast warm-up; opens linearly from 82 to 92 °C |
| **Cooling Fan (Hysteresis)** | ON at $T \ge 96^{\circ}\text{C}$ ( $k_{\text{fan}} = 0.085$ ), OFF at $T \le 91^{\circ}\text{C}$ | Hysteresis prevents chattering around the switching threshold |

### Interactive Scenarios — $T_{\text{amb}} = 25^{\circ}\text{C}$

| `EngineRPM` Slider | Expected Thermal Behavior |
| :--- | :--- |
| **`2000 RPM`** (Cruise) | Warms up from 70 °C and stabilizes near **~85 °C** with the thermostat partially open |
| **`4000 RPM`** (Highway) | Thermostat opens wide and stabilizes near **~90 °C** without needing the fan |
| **`6000 RPM`** (Sustained High Load) | Climbs to 96 °C → **Fan ON** cools down to 91 °C → **Fan OFF** → realistic **91–96 °C sawtooth cycling** |
| **`8000 RPM`** (Redline) | Heat generation exceeds radiator + fan capacity; climbs past 100 °C toward **~121 °C overheating** |
| **`0 RPM`** (Engine Off) | Heat generation drops to zero; temperature decays exponentially back toward **`AmbientTemp`** |

The top trace banner displays live raw CAN hex bytes, decoded physical values, E2E status (`CRC`, `Cnt`), ambient temperature (`T_amb`), thermostat opening (`Therm %`), and fan state (`Fan ON/OFF`).
