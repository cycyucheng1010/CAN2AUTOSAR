# Classic AUTOSAR DBC 與模組化即時 CAN 模擬範例

[English](README.md) | **繁體中文**

本範例示範一套對齊 **Classic AUTOSAR CP 4.4 / R23-11** 與 **`submodules/autoas-as`** 的完整 CAN 開發與模擬流程：

1. 使用 `cantools` 建立具備雙向報文、**E2E Profile 11**、Initial / Invalid（SNA）值、UDS 診斷報文與完整 DBC 屬性的 `my_vehicle.dbc`。
2. 提供可直接讀取 `my_vehicle.dbc` 的 `autoas-as` BSW 設定檔（`autosar_config/Com.json` 與 `E2E.json`）。
3. 透過**模組化、通用 DBC 驅動的即時 CAN 模擬器**（`sim_live.py`），整合引擎熱力學物理模型、即時 AUTOSAR E2E Profile 11 CRC/Counter 計算、互動滑桿、波形圖，並同步輸出 `.csv` / `.asc` / `.blf` 三種紀錄檔。

---

## 目錄結構

```text
example/
├── build_dbc.py                # 建立相容 Classic AUTOSAR 與 autoas-as 的 my_vehicle.dbc
├── sim_live.py                 # 精簡主入口（python example/sim_live.py <file.dbc>）
├── sim_modules/                # 模組化模擬元件
│   ├── dbc_loader.py           # 通用 DBC 讀取與 SignalSpec 範圍/單位推算
│   ├── physics.py              # 集中參數引擎熱力學模型（ODE、水龜、風扇遲滯）
│   ├── e2e_p11.py              # AUTOSAR R23-11 E2E Profile 11（與 autoas-as 逐位元一致）
│   ├── logger.py               # 多格式紀錄器：同步寫入 .csv（含標頭）、.asc、.blf
│   ├── can_worker.py           # 虛擬 CAN 匯流排 TX/RX 執行緒與共享 SimState
│   └── ui_plotter.py           # Matplotlib 動態子圖、互動滑桿與 Pause/Start 按鈕
├── autosar_config/             # 對應 submodules/autoas-as 的 BSW 設定檔
│   ├── Com.json                # Com 設定（UseDbc=true、TimeoutFactor=3、Signal Groups、E2E）
│   └── E2E.json                # E2E Profile 11 設定（DataID、NIBBLE、偏移量 48/56/60）
├── README.md                   # 英文說明文件
└── README.zh-TW.md             # 繁體中文說明文件
```

---

## 1. Classic AUTOSAR DBC 規格（`example/build_dbc.py`）

### ECU 節點與匯流排屬性
- **匯流排**：`CAN0`、`BusType="CAN"`、`Baudrate=500000`
- **節點（`BU_`）**：
  - `AMSC_Engine`（`ILUsed="Yes"`）：動力引擎控制器
  - `AMSC_Cluster`（`ILUsed="Yes"`）：儀表控制器
  - `Tester`（`ILUsed="No"`）：外部 UDS 診斷儀
- **報文與訊號屬性**：包含 `GenMsgSendType`（`Cyclic`/`Event`）、`GenMsgCycleTime`、`GenMsgDelayTime`、`GenSigStartValue`（由 `raw_initial` 自動寫入）以及 `VAL_` 枚舉與 `SNA_INVALID` 無效值定義。

### 報文與訊號總覽表

| 報文（ID / 模式 / 週期 / 延遲） | 訊號名稱 | 起始位元 | 長度 | 換算公式 | 合法範圍（初始值 / 無效值） | 單位 | 發送端 → 接收端 |
| :--- | :--- | :---: | :---: | :---: | :--- | :---: | :--- |
| **`AMSC_EngineData`**（`0x100`、Cyclic 50 ms、Delay 10 ms） | `EngineRPM` | 0 | 16 b | `raw * 0.25` | `0..8000`（Init `0`、`0xFFFF=SNA_INVALID`） | `rpm` | `AMSC_Engine` → `AMSC_Cluster` |
| | `CoolantTemp` | 16 | 8 b | `raw - 40` | `-40..214`（Init `25 °C`、`0xFF=SNA_INVALID`） | `degC` | `AMSC_Engine` → `AMSC_Cluster` |
| | `EngineState` | 24 | 2 b | Enum | `0:OFF, 1:CRANKING, 2:RUNNING, 3:FAULT_SNA` | — | `AMSC_Engine` → `AMSC_Cluster` |
| | `CoolingFanReq` | 26 | 2 b | Enum | `0:OFF, 1:LOW_SPEED, 2:HIGH_SPEED, 3:SNA` | — | `AMSC_Engine` → `AMSC_Cluster` |
| | `EngineData_CRC` | 48 | 8 b | E2E P11 | CRC-8 SAE J1850（`CRCOffset=48`） | — | `AMSC_Engine` → `AMSC_Cluster` |
| | `EngineData_Counter` | 56 | 4 b | E2E P11 | `0..14`（`15=INVALID`、`CounterOffset=56`） | — | `AMSC_Engine` → `AMSC_Cluster` |
| | `EngineData_DataIDNibble` | 60 | 4 b | E2E P11 | DataID `0x0100` 高半字（`Offset=60`） | — | `AMSC_Engine` → `AMSC_Cluster` |
| **`AMSC_ClusterStatus`**（`0x200`、Cyclic 100 ms、Delay 20 ms） | `OverheatWarnLamp` | 0 | 2 b | Enum | `0:OFF, 1:WARNING, 2:CRITICAL, 3:SNA` | — | `AMSC_Cluster` → `AMSC_Engine` |
| | `ClusterMode` | 2 | 2 b | Enum | `0:SLEEP, 1:NORMAL, 2:DEGRADED_SAFE, 3:SNA` | — | `AMSC_Cluster` → `AMSC_Engine` |
| | `AmbientTempExt` | 8 | 8 b | `raw - 40` | `-40..214`（Init `25 °C`、`0xFF=SNA_INVALID`） | `degC` | `AMSC_Cluster` → `AMSC_Engine` |
| | `ClusterStatus_CRC` / `_Counter` / `_DataIDNibble` | 48 / 56 / 60 | 8 / 4 / 4 b | E2E P11 | 同 P11 排布（`DataID=0x0200`） | — | `AMSC_Cluster` → `AMSC_Engine` |
| **`Diag_PhysReq_Cluster`**（`0x7E0`、Event） | `DiagReqData` | 0 | 64 b | Raw | UDS / ISO-TP 實體診斷請求（`CanTp`/`Dcm`） | — | `Tester` → `AMSC_Cluster` |
| **`Diag_PhysResp_Cluster`**（`0x7E8`、Event） | `DiagRespData` | 0 | 64 b | Raw | UDS / ISO-TP 實體診斷回應（`CanTp`/`Dcm`） | — | `AMSC_Cluster` → `Tester` |

### `AMSC_EngineData`（`0x100`）位元組排布

```text
Byte 0..1 (bits  0..15) : EngineRPM (16-bit little-endian, 0.25 rpm/LSB)
Byte 2    (bits 16..23) : CoolantTemp (8-bit, offset -40 degC)
Byte 3    (bits 24..25) : EngineState (2-bit)
          (bits 26..27) : CoolingFanReq (2-bit)
Byte 4..5 (bits 32..47) : 保留未用 (0x00)
Byte 6    (bits 48..55) : EngineData_CRC (8-bit E2E P11 CRC-8 SAE J1850)
Byte 7    (bits 56..59) : EngineData_Counter (4-bit E2E P11 Alive Counter 0..14)
          (bits 60..63) : EngineData_DataIDNibble (4-bit E2E P11 DataID 高半字)
```

---

## 2. 產生並驗證 DBC 檔案

於專案根目錄（`C:\AUTOSAR-open`）執行：

```powershell
# 1. 產生新版 Classic AUTOSAR DBC
python example/build_dbc.py

# 2. 使用 cantools 檢視 4 條報文與完整 Bit Layout
python -m cantools dump example/my_vehicle.dbc

# 3. （選用）驗證 submodules/autoas-as 原生 DBC 解析器相容性（需先 pip install ply）
python -c "import sys; sys.path.append('submodules/autoas-as/tools'); from generator.dbc import parse; p = parse('my_vehicle.dbc'); print([m['Name'] for m in p['Messages']])"
```

---

## 3. Classic AUTOSAR（`autoas-as`）BSW 設定檔（`example/autosar_config/`）

對應 `submodules/autoas-as/tools/generator/Com.py` 與 `E2E.py` 的即用設定檔：
- **`autosar_config/Com.json`**：直接載入 `my_vehicle.dbc`（`"UseDbc": true`）、指定 `"Me": "AMSC_Cluster"`、設定 `"TimeoutFactor": 3`（針對 50 ms 的 `AMSC_EngineData` 提供 150 ms Rx 逾時監控）、定義 `EngineDataGroup` / `ClusterStatusGroup` 訊號群組，並掛載 E2E Profile `P11`。
- **`autosar_config/E2E.json`**：以 `NIBBLE` 模式設定 `AMSC_EngineData`（`DataID=0x0100`, `CheckP11`）與 `AMSC_ClusterStatus`（`DataID=0x0200`, `ProtectP11`），偏移量固定為 `48 / 56 / 60`。

---

## 4. 模組化即時模擬、E2E P11、多格式紀錄與引擎熱力學模型

直接傳入任意 `.dbc` 檔即可啟動即時模擬：

```powershell
python example/sim_live.py my_vehicle.dbc
```

### 主要特色
- **通用 DBC 動態介面**：自動解析報文與訊號範圍/單位，產生對應數量的即時折線子圖、互動滑桿與不重疊的 **`Pause Sim / Start Sim`** 按鈕；E2E 協定欄位與物理衍生狀態（`EngineState`、`CoolingFanReq`）由系統自動更新，不佔用圖表與滑桿空間。
- **真實 AUTOSAR E2E Profile 11（`sim_modules/e2e_p11.py`）**：即時計算 CRC-8 SAE J1850（`poly=0x1D`, `init=0xFF`, `xorout=0xFF`）、遞增 4-bit Alive Counter（`0..14`）並寫入 DataID Nibble，與 `submodules/autoas-as/infras/communication/E2E/E2E.c` 逐位元一致。
- **同步三格式紀錄（`sim_modules/logger.py`）**：關閉視窗後會自動在 `.dbc` 同目錄產出：
  - `<MessageName>_sim.csv`：帶標頭 CSV（含全部解碼後訊號，適合 Excel / pandas / PlotJuggler）
  - `<MessageName>_sim.asc`：Vector ASCII CAN Log（SavvyCAN / CANoe 原生可讀）
  - `<MessageName>_sim.blf`：Vector Binary Log Format（SavvyCAN / CANoe 原生可讀）

### 引擎熱力學物理模型（`sim_modules/physics.py`）

當載入的 DBC 同時包含 `EngineRPM` 與 `CoolantTemp` 時，系統會自動啟用集中參數熱力學模型（`EngineThermalModel`），並將第二條滑桿切換為 **`AmbientTemp`（環境溫度，-20 ～ 50 °C）**：

$$
\frac{dT}{dt} = \dot{Q}_{\text{gen}}(\text{RPM}) - \left( k_{\text{amb}} + k_{\text{rad}} \cdot \alpha(T) + k_{\text{fan}}(T) \right)(T - T_{\text{amb}})
$$

| 模型項目 | 數學式 / 規則 | 物理意義 |
| :--- | :--- | :--- |
| **引擎產熱** $\dot{Q}_{\text{gen}}(\text{RPM})$ | `RPM < 50` 時為 `0`，否則 $1.6 + 6.5u + 14.0u^2$，其中 $u = \text{RPM}/\text{RPM}_{\max}$ | 結合燃燒產熱（線性項）與高轉摩擦損耗（二次項） |
| **自然散熱** | $k_{\text{amb}} = 0.035$ | 牛頓冷卻定律，只要 $T > T_{\text{amb}}$ 就會持續散熱 |
| **節溫器開度（水龜）** $\alpha(T)$ | $\text{clamp}\left(\frac{T - 82}{92 - 82}, 0, 1\right)$，搭配 $k_{\text{rad}} = 0.110$ | 低於 82 °C 關閉以快速暖機；82 ～ 92 °C 線性開啟導入水箱大循環 |
| **電子冷卻風扇（遲滯控制）** | $T \ge 96^{\circ}\text{C}$ 啟動（ $k_{\text{fan}} = 0.085$ ），$T \le 91^{\circ}\text{C}$ 關閉 | 遲滯區間（Hysteresis）避免在臨界點反覆開關抖動 |

### 互動測試情境 — $T_{\text{amb}} = 25^{\circ}\text{C}$

| 操作滑桿 (`EngineRPM`) | 預期水溫物理表現 |
| :--- | :--- |
| **`2000 RPM`**（巡航） | 從 70 °C 快速暖機，82 °C 水龜微開後穩態停在 **~85 °C** |
| **`4000 RPM`**（中高速） | 水龜大幅開啟散熱，穩態停在 **~90 °C**（不需啟動風扇） |
| **`6000 RPM`**（持續高轉） | 水溫衝上 96 °C → **Fan ON** 壓回 91 °C → **Fan OFF** → 呈現真實高負載 **91 ～ 96 °C 鋸齒循環** |
| **`8000 RPM`**（紅線極限） | 產熱超過水箱＋風扇總散熱極限，突破 100 °C 爬向 **~121 °C 過熱區** |
| **`0 RPM`**（熄火） | 產熱歸零，水溫依指數冷卻曲線緩慢掉回 **`AmbientTemp`** |

頂部 Trace 條會即時同步顯示原始 CAN Raw Hex、解碼物理數值、E2E 狀態（`CRC`、`Cnt`）、環境溫度（`T_amb`）、水龜開度（`Therm %`）與風扇狀態（`Fan ON/OFF`）。
