# `simple_ecu` — 基於 Classic AUTOSAR BSW 協定棧的 QEMU ARM 精簡 ECU (`AMSC_Cluster`)

本目錄在不修改既有 **`example/`** 與 **`submodules/`** 的前提下，整合 `example/my_vehicle.dbc` 與 `submodules/autoas-as` 的 **Classic AUTOSAR 4.4 BSW 通訊與診斷堆疊**，編譯並執行於 **QEMU ARM (`qemu-system-arm -M versatilepb`)** 裸機虛擬 ECU 上。

> **定位說明**：本目錄採用**裸機 Super-loop 排程**，且應用層直接呼叫 `Com_*` API，屬於「**BSW-only 精簡教學版 ECU**」，尚未包含完整 Classic AUTOSAR 要求的 OSEK OS、ARXML/RTE、標準 Runnable、EcuM/BswM 與 Dem/NvM。完整 Classic AUTOSAR 所需達成條件請見 [../autosar_ecu/README.md](../autosar_ecu/README.md)。

---

## 系統架構

```text
Host PC (Python / WSL2)                               QEMU ARM926EJ-S (-M versatilepb)
──────────────────────────────────────────            ─────────────────────────────────────────────
example/my_vehicle.dbc (唯讀)                          simple_ecu/platform/versatilepb/
example/sim_modules/   (唯讀)                           ├── startup.S / versatilepb.ld
        │                                               ├── timer_sp804.c (1 MHz Std_GetTime)
        ▼                                               ├── uart_pl011.c  (UART0 Log / UART1 CAN)
simple_ecu/scripts/                                     └── Can_Qemu.c    (AUTOSAR MCAL Can)
  ├── sim_qemu_live.py  ── 0x100 (E2E P11) ──┐                   │
  │                     ◄─ 0x200 (E2E P11) ──┼── TCP :9000 ──────┤ (69-byte autoas-as wire format)
  ├── uds_tester.py     ── 0x7E0 (ISO-TP)  ──┤   (or Hub :9001)  ▼
  │                     ◄─ 0x7E8 (UDS)     ──┘         submodules/autoas-as/infras/ (唯讀編譯連結)
  └── qemu_can.py (TCP Client / Broadcast Hub)           CanIf -> PduR -> Com + E2E P11 / CanTp -> Dcm
                                                                 │
                                                                 ▼
                                                       simple_ecu/src/App_Cluster.c (車用有限狀態機 FSM)
                                                         - 主 FSM: INIT -> WAIT_RX <-> NORMAL <-> DEGRADED_PLAUS / DEGRADED_TOUT
                                                         - 過熱子 FSM: OFF <-> WARNING (100°C) <-> CRITICAL (108°C) / SNA
                                                         - UDS 0x10 / 0x22 (0x0100, 0x0101, 0xF190) / 0x3E
```

### 通訊與訊號對應（源自 `example/my_vehicle.dbc`）

| CAN ID | 報文名稱 | 方向（對 `AMSC_Cluster`） | 週期 / 協定 | 說明 |
| :--- | :--- | :--- | :--- | :--- |
| `0x100` | `AMSC_EngineData` | **RX** | 50 ms Cyclic + E2E P11 (DataID `0x0100`) | 接收 `EngineRPM`、`CoolantTemp`、`EngineState`、`CoolingFanReq`，150 ms Rx Timeout |
| `0x200` | `AMSC_ClusterStatus` | **TX** | 100 ms Cyclic + E2E P11 (DataID `0x0200`) | 回傳 `OverheatWarnLamp`、`ClusterMode`、`AmbientTempExt` |
| `0x7E0` | `Diag_PhysReq_Cluster` | **RX** | Event / ISO-TP (`CanTp -> PduR -> Dcm`) | UDS 實體診斷請求 |
| `0x7E8` | `Diag_PhysResp_Cluster` | **TX** | Event / ISO-TP (`Dcm -> PduR -> CanTp`) | UDS 實體診斷回應 |

---

## 目錄結構

```text
simple_ecu/
├── Makefile                    # gen / build / run-qemu / run-qemu-gdb / test-unit / test / test-all / clean
├── README.md                   # 本說明文件
├── config/                     # Classic AUTOSAR BSW 設定檔 (autoas-as JSON 格式)
│   ├── Com.json                # UseDbc=true, TimeoutFactor=3 (150ms), E2E P11 callouts
│   ├── E2E.json                # E2E Profile 11 NIBBLE (DataID 0x0100 / 0x0200, Offsets 48/56/60)
│   ├── CanIf.json              # UseDbc=true + 0x7E0/0x7E8 CanTp routing
│   ├── PduR.json               # UseDbc=true + CanTp <-> Dcm routing
│   ├── CanTp.json              # ISO 15765-2 P2P channel
│   └── Dcm.json                # UDS 0x10, 0x22 (DID 0x0100/0x0101/0xF190), 0x3E
├── platform/versatilepb/       # ARM926EJ-S 裸機 BSP & QEMU Serial-CAN MCAL 驅動
├── src/                        # App_Cluster.c/h (主 FSM + 過熱子 FSM) & main.c (ECU 生命週期 FSM)
├── scripts/
│   ├── gen_bsw.py              # 呼叫 submodules/autoas-as/tools/generator 產出 BSW *_Cfg.c/h
│   ├── qemu_can.py             # 69-byte autoas-as Serial-CAN TCP Client 與多用戶端 Hub
│   ├── sim_qemu_live.py        # 唯讀串接 example/my_vehicle.dbc 與 QEMU 雙向即時模擬器
│   └── uds_tester.py           # UDS ISO-TP 診斷測試 CLI
└── tests/
    ├── unit/                   # SWE.4 C 單元測試 (test_app_cluster.c, test_can_qemu.c)
    └── test_qemu_e2e.py        # SWE.5/SWE.6 QEMU 自動化端對端驗證測試套件
```

---

## 快速開始

### 1. 產生 BSW 設定碼並編譯 ARM ELF

```bash
cd /home/rickchen/CAN2AUTOSAR/simple_ecu
make build
```

`Makefile` 會先呼叫 `scripts/gen_bsw.py` 從 `../example/my_vehicle.dbc` 自動產出 `build/cfg/GEN/*_Cfg.c/h`，再以 `arm-none-eabi-gcc`（自動偵測系統 PATH 或 `simple_ecu/.toolchains/`）編譯連結 `build/amsc_cluster_qemu.elf`。

### 2. 執行自動化測試（SWE.4 單元測試 ＋ SWE.5 QEMU 整合驗證）

```bash
# 單獨執行 SWE.4 C 單元測試與 gcov 覆蓋率報告
make test-unit

# 單獨執行 SWE.5/SWE.6 QEMU 端對端整合驗證
make test

# 一鍵執行完整 SWE.4 + SWE.5 測試套件
make test-all
```

自動啟動 QEMU 並依序驗證：正常遙測與 E2E P11、過熱 `WARNING`/`CRITICAL` 與遲滯恢復、E2E CRC 錯誤注入觸發 `DEGRADED_SAFE`、匯流排靜默逾時降級與恢復，以及 UDS `0x10`/`0x3E`/多幀 `0x22 0xF190`/即時遙測 `0x22 0x0100`/計數器 `0x22 0x0101`。

### 3. 手動互動模擬（QEMU + 即時模擬器 + UDS 診斷同時連線）

開啟三個終端機視窗：

**Terminal 1 — 啟動 QEMU 精簡 ECU：**
```bash
cd /home/rickchen/CAN2AUTOSAR/simple_ecu
make run-qemu
```

**Terminal 2 — 啟動多用戶端 CAN Broadcast Hub（若需同時開模擬器與 UDS Tester）：**
```bash
../env/bin/python3 scripts/qemu_can.py --qemu-port 9000 --listen-port 9001
```

**Terminal 3 — 啟動 DBC 驅動即時模擬器（或直接使用 `--port 9000` 直連 QEMU）：**
```bash
# 有桌面環境時會開啟 Matplotlib 互動視窗（含 RPM 滑桿、Pause TX、Bad CRC 故障注入按鈕）
../env/bin/python3 scripts/sim_qemu_live.py --port 9001

# 無桌面環境（WSL 純終端機）可使用 --headless 模式：
../env/bin/python3 scripts/sim_qemu_live.py --port 9001 --headless --rpm 3500 --duration 15
```

**Terminal 4 — 執行 UDS 診斷查詢（透過 Hub `:9001`）：**
```bash
../env/bin/python3 scripts/uds_tester.py --port 9001 --all
```

### 4. 使用 GDB 對 QEMU ECU 單步除錯

```bash
# Terminal 1: 啟動 QEMU 並暫停於入口等待 GDB
make run-qemu-gdb

# Terminal 2: 連線除錯
gdb-multiarch build/amsc_cluster_qemu.elf -ex "target remote localhost:1234"
```
