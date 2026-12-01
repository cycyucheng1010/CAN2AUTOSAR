# DBC 資料庫建立範例

[English](README.md) | **繁體中文**

本範例示範如何透過 `cantools` 以程式方式建立 CAN 資料庫（`.dbc`），並檢視其報文與位元排布（Bit Layout）。

## 1. 定義 Nodes、Signals 與 Messages

在 `example/build_dbc.py` 中，我們定義兩個 ECU 節點（`AMSC_Engine`、`AMSC_Cluster`）、兩個訊號（`EngineRPM`、`CoolantTemp`），以及一條週期性 CAN 報文（`AMSC_EngineData`）：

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
    conversion=BaseConversion.factory(scale=0.25, offset=0),  # 物理值 = raw * 0.25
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
    conversion=BaseConversion.factory(scale=1, offset=-40),   # 物理值 = raw - 40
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
    cycle_time=50,              # 50 ms 週期
)
```

### 訊號規格總覽

| 報文（ID / 週期） | 訊號名稱 | 起始位元 | 長度 | 位元組序 | 換算公式 | 數值範圍 | 單位 | 發送端 → 接收端 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `AMSC_EngineData`（`0x100` / 50 ms） | `EngineRPM` | 0 | 16 bits | Little-endian | `raw * 0.25` | 0 ～ 8000 | `rpm` | `AMSC_Engine` → `AMSC_Cluster` |
| `AMSC_EngineData`（`0x100` / 50 ms） | `CoolantTemp` | 16 | 8 bits | Little-endian | `raw - 40` | -40 ～ 215 | `degC` | `AMSC_Engine` → `AMSC_Cluster` |

## 2. 產生並檢視 DBC 檔案

在專案根目錄先執行 `example/build_dbc.py` 產生 `my_vehicle.dbc`，再使用 `cantools dump` 檢視內容：

```powershell
python example/build_dbc.py
python -m cantools dump ./my_vehicle.dbc
```

## 3. 預期輸出結果

執行 `dump` 指令後，會看到如下的報文資訊、位元排布圖（`x` 代表起始位元 / LSB、`<` 代表最高有效位元 / MSB）以及訊號樹狀結構：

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

## 4. 即時模擬、CSV 紀錄與引擎熱力學物理模型

透過 `example/sim_live.py` 載入任意 `.dbc` 檔，即可啟動即時虛擬 CAN 模擬、互動控制滑桿、動態波形圖與帶標頭的 CSV 紀錄：

```powershell
python example/sim_live.py my_vehicle.dbc
```

- **通用 DBC 動態驅動**：程式會自動從 DBC 讀取報文資訊（`frame_id`、`length`、`cycle_time`、`senders`）與所有 Signal 範圍/單位，動態建立對應數量的波形子圖與滑桿，並自動輸出 `<MessageName>_sim.csv`（例如 `AMSC_EngineData_sim.csv`）：
  ```csv
  timestamp_s,channel,can_id,message_name,senders,dlc,raw_hex,EngineRPM (rpm),CoolantTemp (degC)
  ```
- **自動啟用引擎熱力學連動（`EngineRPM` → `CoolantTemp`）**：當載入的 DBC 同時包含 `EngineRPM` 與 `CoolantTemp` 時，會自動啟用集中參數熱力學模型（`EngineThermalModel`），並將第二條滑桿切換為 **`AmbientTemp`（環境溫度，-20 ～ 50 °C）**：

$$\frac{dT}{dt} = \dot{Q}_{\text{gen}}(\text{RPM}) - \left( k_{\text{amb}} + k_{\text{rad}} \cdot \alpha(T) + k_{\text{fan}}(T) \right)\,(T - T_{\text{amb}})$$

| 模型項目 | 數學式 / 規則 | 物理意義 |
| :--- | :--- | :--- |
| **引擎產熱** $\dot{Q}_{\text{gen}}(\text{RPM})$ | `RPM < 50` 時為 `0`，否則 $1.6 + 6.5\,u + 14.0\,u^2$（$u = \text{RPM}/\text{RPM}_{\max}$） | 結合燃燒產熱（線性項）與高轉摩擦損耗（二次項） |
| **自然散熱** | $k_{\text{amb}} = 0.035$ | 牛頓冷卻定律，只要 $T > T_{\text{amb}}$ 就會持續散熱 |
| **節溫器開度（水龜）** $\alpha(T)$ | $\text{clamp}\!\left(\frac{T - 82}{92 - 82},\;0,\;1\right)$，搭配 $k_{\text{rad}} = 0.110$ | 低於 82 °C 關閉以快速暖機；82 ～ 92 °C 線性開啟導入水箱大循環 |
| **電子冷卻風扇（遲滯控制）** | $T \ge 96\,^\circ\text{C}$ 啟動（$k_{\text{fan}} = 0.085$），$T \le 91\,^\circ\text{C}$ 關閉 | 遲滯區間（Hysteresis）避免在臨界點反覆開關抖動 |

### 互動測試情境（$T_{\text{amb}} = 25\,^\circ\text{C}$）

| 操作滑桿 (`EngineRPM`) | 預期水溫物理表現 |
| :--- | :--- |
| **`2000 RPM`**（巡航） | 從 70 °C 快速暖機，82 °C 水龜微開後穩態停在 **~85 °C** |
| **`4000 RPM`**（中高速） | 水龜大幅開啟散熱，穩態停在 **~90 °C**（不需啟動風扇） |
| **`6000 RPM`**（持續高轉） | 水溫衝上 96 °C → **Fan ON** 壓回 91 °C → **Fan OFF** → 呈現真實高負載 **91 ～ 96 °C 鋸齒循環** |
| **`8000 RPM`**（紅線極限） | 產熱超過水箱＋風扇總散熱極限，突破 100 °C 爬向 **~121 °C 過熱區** |
| **`0 RPM`**（熄火） | 產熱歸零，水溫依指數冷卻曲線緩慢掉回 **`AmbientTemp`** |

頂部 Trace 條會即時同步顯示原始 CAN Raw Hex、解碼數值、環境溫度（`T_amb`）、水龜開度（`Therm %`）與風扇狀態（`Fan ON/OFF`）。
