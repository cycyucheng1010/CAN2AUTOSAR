# DBC Generation Example

**English** | [繁體中文](README.zh-TW.md)

This example demonstrates how to programmatically create a CAN database (`.dbc`) with `cantools` and inspect its message layout.

## 1. Define Nodes, Signals, and Messages

In `example/build_dbc.py`, we define two ECU nodes (`AMSC_Engine`, `AMSC_Cluster`), two signals (`EngineRPM`, `CoolantTemp`), and one periodic CAN message (`AMSC_EngineData`):

```python
nodes = [
    Node(name="AMSC_Engine", comment="Powertrain engine controller"),
    Node(name="AMSC_Cluster", comment="Instrument cluster"),
]

sig_rpm = Signal(
    name="EngineRPM",
    start=0,
    length=16,                  # 16 bits
    byte_order="little_endian",
    is_signed=False,
    conversion=BaseConversion.factory(scale=0.25, offset=0),  # physical = raw * 0.25
    minimum=0,
    maximum=8000,
    unit="rpm",
    receivers=["AMSC_Cluster"],
)

sig_temp = Signal(
    name="CoolantTemp",
    start=16,
    length=8,                   # 8 bits
    byte_order="little_endian",
    is_signed=False,
    conversion=BaseConversion.factory(scale=1, offset=-40),   # physical = raw - 40
    minimum=-40,
    maximum=215,
    unit="degC",
    receivers=["AMSC_Cluster"],
)

msg_engine = Message(
    frame_id=0x100,
    name="AMSC_EngineData",
    length=8,
    signals=[sig_rpm, sig_temp],
    senders=["AMSC_Engine"],
    cycle_time=50,              # 50 ms period
)
```

### Signal Specification Summary

| Message (ID / Cycle) | Signal | Start Bit | Length | Byte Order | Formula | Range | Unit | Sender → Receiver |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `AMSC_EngineData` (`0x100` / 50 ms) | `EngineRPM` | 0 | 16 bits | Little-endian | `raw * 0.25` | 0 to 8000 | `rpm` | `AMSC_Engine` → `AMSC_Cluster` |
| `AMSC_EngineData` (`0x100` / 50 ms) | `CoolantTemp` | 16 | 8 bits | Little-endian | `raw - 40` | -40 to 215 | `degC` | `AMSC_Engine` → `AMSC_Cluster` |

## 2. Generate and Inspect the DBC

Run `example/build_dbc.py` from the project root to generate `my_vehicle.dbc`, then inspect it with `cantools dump`:

```powershell
python example/build_dbc.py
python -m cantools dump ./my_vehicle.dbc
```

## 3. Expected Output

Running the dump command produces the following message metadata, bit layout (`x` = start bit / LSB, `<` = MSB), and signal tree:

```text
------------------------------------------------------------------------

  Name:           AMSC_EngineData
  Id:             0x100
  Length:         8 bytes
  Cycle time:     50 ms
  Senders:        AMSC_Engine
  Layout:

                          Bit

             7   6   5   4   3   2   1   0
           +---+---+---+---+---+---+---+---+
         0 |------------------------------x|
           +---+---+---+---+---+---+---+---+
         1 |<------------------------------|
           +---+---+---+---+---+---+---+---+
             +-- EngineRPM
           +---+---+---+---+---+---+---+---+
         2 |<-----------------------------x|
     B     +---+---+---+---+---+---+---+---+
     y       +-- CoolantTemp
     t     +---+---+---+---+---+---+---+---+
     e   3 |   |   |   |   |   |   |   |   |
           +---+---+---+---+---+---+---+---+
         4 |   |   |   |   |   |   |   |   |
           +---+---+---+---+---+---+---+---+
         5 |   |   |   |   |   |   |   |   |
           +---+---+---+---+---+---+---+---+
         6 |   |   |   |   |   |   |   |   |
           +---+---+---+---+---+---+---+---+
         7 |   |   |   |   |   |   |   |   |
           +---+---+---+---+---+---+---+---+

  Signal tree:

    -- {root}
       +-- EngineRPM
       +-- CoolantTemp

------------------------------------------------------------------------
```

## 4. Live Simulation, CSV Logging & Engine Thermal Model

Run `example/sim_live.py` with any `.dbc` file to launch the real-time virtual CAN simulation, interactive control sliders, live plots, and headered CSV logger:

```powershell
python example/sim_live.py my_vehicle.dbc
```

- **Generic DBC-Driven Architecture**: Automatically discovers message metadata (`frame_id`, `length`, `cycle_time`, `senders`), signal ranges/units, creates matching subplots & sliders, and saves a CSV log (`<MessageName>_sim.csv`, e.g., `AMSC_EngineData_sim.csv`) with columns:
  ```csv
  timestamp_s,channel,can_id,message_name,senders,dlc,raw_hex,EngineRPM (rpm),CoolantTemp (degC)
  ```
- **Automatic Physical Thermal Coupling (`EngineRPM` → `CoolantTemp`)**: When the loaded DBC contains both `EngineRPM` and `CoolantTemp`, `sim_live.py` automatically enables a lumped-parameter engine cooling model (`EngineThermalModel`) and turns the second slider into **`AmbientTemp`** (-20 to 50 °C):

$$\frac{dT}{dt} = \dot{Q}_{\text{gen}}(\text{RPM}) - \left( k_{\text{amb}} + k_{\text{rad}} \cdot \alpha(T) + k_{\text{fan}}(T) \right)\,(T - T_{\text{amb}})$$

| Model Component | Equation / Rule | Physical Meaning |
| :--- | :--- | :--- |
| **Heat Generation** $\dot{Q}_{\text{gen}}(\text{RPM})$ | `0` if `RPM < 50`, else $1.6 + 6.5\,u + 14.0\,u^2$ ($u = \text{RPM}/\text{RPM}_{\max}$) | Combustion heat (linear) + high-RPM friction losses (quadratic) |
| **Passive Ambient Cooling** | $k_{\text{amb}} = 0.035$ | Newton's law of cooling whenever $T > T_{\text{amb}}$ |
| **Thermostat Opening** $\alpha(T)$ | $\text{clamp}\!\left(\frac{T - 82}{92 - 82},\;0,\;1\right)$ with $k_{\text{rad}} = 0.110$ | Closed below 82 °C for fast warm-up; opens linearly from 82 to 92 °C for radiator circulation |
| **Cooling Fan (Hysteresis)** | ON at $T \ge 96\,^\circ\text{C}$ ($k_{\text{fan}} = 0.085$), OFF at $T \le 91\,^\circ\text{C}$ | Prevents chattering around the switching threshold |

### Interactive Scenarios ($T_{\text{amb}} = 25\,^\circ\text{C}$)

| `EngineRPM` Slider | Expected Thermal Behavior |
| :--- | :--- |
| **`2000 RPM`** (Cruise) | Warms up from 70 °C and stabilizes near **~85 °C** with the thermostat partially open |
| **`4000 RPM`** (Highway) | Thermostat opens wide and stabilizes near **~90 °C** without needing the fan |
| **`6000 RPM`** (Sustained High Load) | Climbs to 96 °C → **Fan ON** cools down to 91 °C → **Fan OFF** → realistic **91–96 °C sawtooth cycling** |
| **`8000 RPM`** (Redline) | Heat generation exceeds combined radiator + fan capacity; climbs past 100 °C toward **~121 °C overheating** |
| **`0 RPM`** (Engine Off) | Heat generation drops to zero; temperature decays exponentially back toward **`AmbientTemp`** |

The top trace banner displays live raw CAN hex bytes, decoded signal values, ambient temperature (`T_amb`), thermostat opening (`Therm %`), and fan state (`Fan ON/OFF`).
