# `simple_ecu` 技術設計文件（Technical Document）

> 本文件完整記錄 `simple_ecu/` 的系統設計脈絡、QEMU 裸機虛擬化與 Classic AUTOSAR BSW 通訊／診斷堆疊的串接原理、車用有限狀態機（FSM）設計，以及實作過程中的關鍵排錯紀錄。
>
> **階段定位說明**：本目錄採用 `submodules/autoas-as` 的 **Classic AUTOSAR 4.4 BSW 通訊與診斷堆疊**搭配裸機 FSM 排程，屬於「BSW-only 精簡 ECU」。完整 Classic AUTOSAR（含 OSEK OS、ARXML/RTE、標準 SWC Runnable、EcuM/BswM、Dem/NvM）的達成條件請參考 [../autosar_ecu/README.md](../autosar_ecu/README.md)。

---

## 1. 設計背景與架構約束

動工前，系統必須同時滿足三個核心邊界條件：

1. **嚴格零修改邊界**：`example/` 與 `submodules/`（`cantools`、`python-can`、`autoas-as`）維持 100% 唯讀不修改，所有新程式碼、設定檔與建置腳本皆獨立於 `simple_ecu/`。
2. **單一 DBC 真相來源（Single Source of Truth）**：直接沿用 [../example/my_vehicle.dbc](../example/my_vehicle.dbc) 既有的 3 個節點（`AMSC_Engine`、`AMSC_Cluster`、`Tester`）、4 條報文（`0x100`、`0x200`、`0x7E0`、`0x7E8`）與 [../example/sim_modules/e2e_p11.py](../example/sim_modules/e2e_p11.py) 的 E2E Profile 11 規格。
3. **角色分工與目標平台選型**：
   - **Host PC（Python）**：扮演 `AMSC_Engine`（動力引擎模擬）與 `Tester`（UDS 診斷儀）。
   - **QEMU 虛擬 ARM 晶片**：扮演 `AMSC_Cluster`（儀表 ECU），直接編譯連結未修改的 `submodules/autoas-as/infras/` BSW 原始碼。

### 為何選擇 `qemu-system-arm -M versatilepb`？

ARM Versatile/PB（`ARM926EJ-S`）是嵌入式裸機驗證最成熟、暫存器地圖最簡潔的 QEMU 虛擬開發板，不需要複雜的 PLL 時脈樹或 Flash 加密初始化，僅需操作三組記憶體映射週邊即可驅動整套 BSW：

| 虛擬硬體週邊 | 記憶體基底位址 | 對應 BSP 原始碼 | 用途 |
| :--- | :--- | :--- | :--- |
| **SP804 Dual-Timer 0** | `0x101E2000`（經 `SYSCTRL0 0x10000000` bit 15 選取 1 MHz `TIMCLK`） | [platform/versatilepb/timer_sp804.c](./platform/versatilepb/timer_sp804.c) | 提供 1 微秒精度的單調遞增時鐘 `Std_GetTime()`，驅動 1 ms / 10 ms 排程與 150 ms Rx Timeout |
| **PL011 UART0** | `0x101F1000` | [platform/versatilepb/uart_pl011.c](./platform/versatilepb/uart_pl011.c) | 綁定 `-serial stdio`，透過 `__putchar()` 輸出 ECU 即時 `ASLOG` 資訊 |
| **PL011 UART1** | `0x101F2000` | [platform/versatilepb/uart_pl011.c](./platform/versatilepb/uart_pl011.c) ＋ [Can_Qemu.c](./platform/versatilepb/Can_Qemu.c) | 綁定 `-serial tcp:127.0.0.1:9000,server,nowait`，作為虛擬 CAN 通道 |

啟動與連結配置由 [platform/versatilepb/startup.S](./platform/versatilepb/startup.S)（設定 SVC 堆疊、清零 `.bss`、實作 CPSR 中斷開關 `Std_EnterCritical`/`Std_ExitCritical`）與 [platform/versatilepb/versatilepb.ld](./platform/versatilepb/versatilepb.ld)（RAM 載入位址 `0x00010000`，64 KB 堆疊）完成，最終 ELF 映像檔僅約 30.3 KB。

---

## 2. 核心機制：QEMU 無 CAN 晶片下的虛擬 CAN 橋接

`versatilepb` 開發板本身**沒有硬體 CAN 控制器**（例如 FlexCAN 或 MCAN）。本專案採用與 `submodules/autoas-as/tools/libraries/Can/src/qemu_serial_vcan.cpp` 100% 相容的 **69-byte Serial-CAN 封包格式**，透過 QEMU 的第二組序列埠（UART1）完成「借殼上市」：

### 69-byte Wire Frame 格式

```text
Offset   0 .. 63  (64 Bytes) : CAN Payload（不足 64 Bytes 以 0x00 補齊，相容 CAN FD）
Offset  64 .. 67  ( 4 Bytes) : 32-bit CAN ID（Big-Endian）
Offset  68        ( 1 Byte ) : DLC（0 .. 64）
```

### 跨邊界資料流（Host Python ↔ QEMU 暫存器 ↔ AUTOSAR MCAL）

```mermaid
flowchart LR
    subgraph Host["Host PC (Python / WSL2)"]
        Sim["sim_qemu_live.py / uds_tester.py"]
        Hub["qemu_can.py<br/>(69-byte Codec / Broadcast Hub)"]
        Sim <--> Hub
    end

    subgraph QEMU["QEMU -M versatilepb (ARM926EJ-S)"]
        UART1["PL011 UART1 暫存器<br/>0x101F2000"]
        BSP["uart_pl011.c<br/>Bsp_CanUartTryReadByte / Write"]
        MCAL["MCAL: Can_Qemu.c<br/>Can_MainFunction_Read / Write<br/>Can_Write"]
        BSW["Classic AUTOSAR BSW<br/>CanIf -> PduR -> Com/E2E & CanTp/Dcm"]

        UART1 <--> BSP
        BSP <--> MCAL
        MCAL <-->|"CanIf_RxIndication<br/>CanIf_TxConfirmation<br/>Can_Write"| BSW
    end

    Hub <-->|"TCP 127.0.0.1:9000<br/>69 Bytes / Frame"| UART1
```

關鍵抽象邊界在於 [platform/versatilepb/Can_Qemu.c](./platform/versatilepb/Can_Qemu.c)：
- **向下**：透過 `uart_pl011.c` 讀寫位址 `0x101F2000` 的 UART1 FIFO，收發 69 Bytes 封包（單次輪詢上限 `CAN_RX_MAX_BYTES_PER_RUN = 512U`，確保執行時間有界）。
- **向上**：暴露標準 Classic AUTOSAR MCAL CAN 介面（`Can_Init`、`Can_SetControllerMode`、`Can_Write`、`CanIf_RxIndication`、`CanIf_TxConfirmation`）。上層 `CanIf`、`PduR`、`Com`、`E2E`、`CanTp`、`Dcm` **完全無須知悉底層是虛擬 UART 而非實體 CAN 晶片**。

---

## 3. BSW 雙路徑分流：通訊堆疊 vs 診斷堆疊

所有靜態 BSW 設定表由 [scripts/gen_bsw.py](./scripts/gen_bsw.py) 讀取 [config/](./config/) 內的 6 份 JSON 與 `example/my_vehicle.dbc`，呼叫 `submodules/autoas-as/tools/generator` 自動產出至 `build/cfg/GEN/*_Cfg.c/h`。

當 `Can_Qemu.c` 呼叫 `CanIf_RxIndication(&mailbox, &pduInfo)` 後，`CanIf` 依據 `CanIf_Cfg.c` 查表比對 `CanId`，將流量精準分流至兩條完全獨立的協定堆疊：

### 路線 A：週期通訊堆疊（`0x100` RX / `0x200` TX）

```text
[RX 0x100 AMSC_EngineData (50 ms Cyclic)]
Can_MainFunction_Read()
  └─► CanIf_RxIndication()              # CanIf_Cfg.c: 0x100 -> PduR_CanIfRxIndication
        └─► PduR_CanIfRxIndication()    # PduR_Cfg.c -> Com_RxIndication
              └─► Com_RxIndication()
                    ├─► 1. 執行自動生成的 RxIpduCallout -> E2E_P11Check() (CRC-8 / Counter / DataID=0x0100)
                    │      • 校驗失敗 (return FALSE)：Com 直接丟棄髒資料，不更新緩衝區、也不重設 150 ms 計時器！
                    │        連續失敗超過 150 ms 後，Com_MainFunction() 自動觸發 CAN0_AMSC_EngineData_RX_RxTimeout()
                    │      • 校驗成功 (return TRUE)：複製 8 Bytes 進緩衝區、重設 150 ms 計時器、觸發 RxNotification
                    └─► 2. 下次 10 ms 週期，App_Cluster_MainFunction_10ms() 呼叫 Com_ReceiveSignal() 讀取訊號

[TX 0x200 AMSC_ClusterStatus (100 ms Cyclic)]
App_Cluster.c 呼叫 Com_SendSignal(OverheatWarnLamp / ClusterMode / AmbientTempExt)
  └─► 每 100 ms Com_MainFunction() 打包 PDU
        └─► 執行自動生成的 TxIpduCallout -> E2E_P11Protect() (寫入 Counter、DataID Nibble=0x2 與 CRC-8)
              └─► PduR_ComTransmit() -> CanIf_Transmit() -> Can_Write() -> UART1 (69B) -> Host
```

### 路線 B：ISO-TP / UDS 診斷堆疊（`0x7E0` RX / `0x7E8` TX）

以 `uds_tester.py` 發送 `0x22 F1 90` 讀取 17 字元車身碼（VIN）為例，總回應長度為 **20 Bytes**（`62 F1 90` + `"CAN2AUTOSARQEMU01"`），超過單筆 CAN 8 Bytes 上限，完整展現 `CanTp` 多幀交握：

```text
[Tester -> QEMU: 0x7E0] 03 22 F1 90 55 55 55 55      (ISO-TP Single Frame, len=3)
  Can_MainFunction_Read()
    └─► CanIf_RxIndication()                         # CanIf_Cfg.c: 0x7E0 -> CanTp_RxIndication (不經過 Com)
          └─► CanTp_RxIndication()                   # 解包 SF -> PduR -> Dcm_StartOfReception / CopyRxData / TpRxIndication
                └─► Dcm_MainFunction() (10 ms)       # 識別 SID 0x22 + DID 0xF190 -> 呼叫 App_ReadDid_F190_VIN()
                      └─► 組出 20 Bytes 回應 -> PduR -> CanTp_Transmit()
                            ├─► [QEMU -> Tester: 0x7E8] 10 14 62 F1 90 43 41 4E   (First Frame, total=20B)
                            ├─► Can_MainFunction_Write() 延遲派發 CanIf_TxConfirmation -> CanTp 進入等待 FC 狀態
                            ├─► [Tester -> QEMU: 0x7E0] 30 00 00 55 55 55 55 55   (Flow Control: CTS, BS=0, STmin=0)
                            ├─► [QEMU -> Tester: 0x7E8] 21 32 41 55 54 4F 53 41   (Consecutive Frame #1)
                            └─► [QEMU -> Tester: 0x7E8] 22 52 51 45 4D 55 30 31   (Consecutive Frame #2 -> 重組完成)
```

同時，`Dcm` 亦提供即時遙測 DID **`0x0100`**（回傳由 `Com` 接收並經狀態機處理後的 `EngineRPM`、`CoolantTemp`、`OverheatWarnLamp`、`ClusterMode` 等 8 Bytes）與計數器 DID **`0x0101`**（`valid_rx_count` 與 `timeout_count`），完整驗證通訊棧與診斷棧的跨模組整合。

---

## 4. 車用有限狀態機（FSM）設計（`simple_ecu/src/`）

為了符合車用嵌入式系統對確定性與可審計性的要求，[src/main.c](./src/main.c)、[src/App_Cluster.h](./src/App_Cluster.h) 與 [src/App_Cluster.c](./src/App_Cluster.c) 採用三組明確的有限狀態機取代零散的布林旗標：

1. **ECU 生命週期 FSM（`main.c`）**：`ECU_STATE_STARTUP` → `ECU_STATE_RUN`（含防禦性 `ECU_STATE_SAFE_HALT` / `default:` 停止 CAN 輸出）。
2. **儀表主操作 FSM（`App_Cluster.c`）**：採集中式 Event Dispatcher（`App_Cluster_DispatchEvent`）＋ Entry Action（`App_Cluster_TransitionTo`）＋ 週期 Do-Activity 設計，刻意將降級拆分為兩個狀態：
   - **`CLUSTER_FSM_DEGRADED_PLAUSIBILITY`**：因訊號超範圍（`RPM > 8000`）或 `SNA` 降級；匯流排仍存活，每 10 ms 重檢合理性，恢復合理即切回 `NORMAL`。
   - **`CLUSTER_FSM_DEGRADED_TIMEOUT`**：因 150 ms 靜默或 E2E 連續拒收降級；**禁止使用舊 `Com` 緩衝區恢復**，嚴格等待全新的合法 E2E `RxNotification` 才允許返回 `NORMAL`。

```mermaid
stateDiagram-v2
    [*] --> INIT
    INIT --> WAIT_RX : EV_INIT_DONE
    WAIT_RX --> NORMAL : EV_RX_VALID
    WAIT_RX --> DEGRADED_PLAUSIBILITY : EV_RX_IMPLAUSIBLE
    WAIT_RX --> DEGRADED_TIMEOUT : EV_RX_TIMEOUT
    NORMAL --> DEGRADED_PLAUSIBILITY : EV_RX_IMPLAUSIBLE
    NORMAL --> DEGRADED_TIMEOUT : EV_RX_TIMEOUT
    DEGRADED_PLAUSIBILITY --> NORMAL : EV_RX_VALID
    DEGRADED_PLAUSIBILITY --> DEGRADED_TIMEOUT : EV_RX_TIMEOUT
    DEGRADED_TIMEOUT --> NORMAL : Fresh E2E RX (EV_RX_VALID)
    DEGRADED_TIMEOUT --> DEGRADED_PLAUSIBILITY : Fresh E2E RX (EV_RX_IMPLAUSIBLE)
```

3. **過熱警示燈子 FSM（`App_LampFsm_Step`）**：以 4 狀態 `switch`（`LAMP_STATE_OFF`、`WARNING`、`CRITICAL`、`SNA`）實作溫度遲滯門檻（`>= 100 °C` 警告、`>= 108 °C` 嚴重、`<= 104 °C` 降階、`<= 95 °C` 熄滅、`0xFF` 轉 `SNA`）。

全數狀態機皆遵守 **ISO 26262 / MISRA C:2012**：禁用動態記憶體與遞迴、所有迴圈具顯式上限，且所有 `switch` 皆含強制 `default:` 安全降級分支（MISRA C Rule 16.4），防範記憶體位元翻轉導致非法狀態。

---

## 5. 實作踩坑與關鍵決策紀錄（Lessons Learned）

以下三個實戰問題是在建置與驗證過程中真實遇到並徹底解決的核心關鍵：

### 問題 1：`autoas-as` 原生 DBC 解析器不支援 `CM_ BU_` 註解語法
- **現象**：將 `example/my_vehicle.dbc` 直接輸入 `submodules/autoas-as/tools/generator/dbc`（`ascyacc.py`）時，在第 65 行 `CM_ BU_ AMSC_Engine ...` 拋出 `SYNTAX ERROR`；且 `Com.py` 匯入整個 DBC 時若含 UDS 報文（`0x7E0`/`0x7E8`）會與 `CanTp` 衝突。
- **解法**：在不更動 `example/` 與 `submodules/` 的前提下，於 [scripts/gen_bsw.py](./scripts/gen_bsw.py) 以 `cantools` 唯讀解析 `example/my_vehicle.dbc`，動態產出乾淨的中介 `build/cfg/my_vehicle_com.dbc`（保留週期通訊報文 `0x100`/`0x200` 的精確位元排布與週期），同時自動比對驗證 `CanIf.json` 的 `0x7E0`/`0x7E8` ID 與原 DBC 一致。

### 問題 2：同步呼叫 `CanIf_TxConfirmation()` 導致 `CanTp` 多幀傳輸超時
- **現象**：單幀 UDS（`0x10 03`、`0x3E 00`）皆能回應，但讀取 17-byte VIN（`0x22 F1 90`）時 QEMU Log 持續印出 `CANTPE :[0] timer timeout in state 12` 與 `FC received when in state 0`。
- **根因**：初版 `Can_Qemu.c` 在 `Can_Write()` 寫完 UART1 後直接同步呼叫 `CanIf_TxConfirmation()`。然而依 AUTOSAR `CanTp` 狀態機實作，**`CanTp` 必須等到 `Can_Write()` 回傳 `E_OK` 後才會將狀態切換為 `CANTP_WAIT_FF_TX_COMPLETED`（state 12）**；同步回呼會讓確認事件提早送達並被舊狀態忽略，導致 `CanTp` 死等到 N_As 超時中止。
- **解法**：在 [Can_Qemu.c](./platform/versatilepb/Can_Qemu.c) 加入靜態固定大小的 16 格環形佇列 `lTxConfirmQueue`，`Can_Write()` 僅排入 `swPduHandle` 並立即回傳 `E_OK`，由主迴圈呼叫 `Can_MainFunction_Write()` **延遲派發** `CanIf_TxConfirmation()`，並於 [tests/unit/test_can_qemu.c](./tests/unit/test_can_qemu.c) 納入回歸測試斷言防止再犯。

### 問題 3：QEMU 單一 TCP 序列埠無法同時連接多支 Host 工具
- **現象**：QEMU 的 `-serial tcp:127.0.0.1:9000,server,nowait` 同一時間僅接受單一 TCP 用戶端，無法同時執行引擎模擬器（`sim_qemu_live.py`）與 UDS 診斷儀（`uds_tester.py`）。
- **解法**：在 [scripts/qemu_can.py](./scripts/qemu_can.py) 實作輕量多用戶端 **Broadcast Hub**（對 QEMU 維持單一 `:9000` 連線，對外開放 `:9001` 廣播所有 69-byte CAN Frame），在 Host 端完整重現真實 CAN 匯流排的多節點廣播特性。

---

## 6. 驗證方式與參考連結

```bash
make -C simple_ecu test-unit   # SWE.4：Host GCC 單元測試（App_Cluster + Can_Qemu）與 gcov 覆蓋率
make -C simple_ecu test        # SWE.5/SWE.6：啟動 QEMU 驗證 E2E、過熱、降級恢復與多幀 UDS
make -C simple_ecu test-all    # 一次執行完整 SWE.4 + SWE.5 測試套件
```

- 操作手冊：[README.md](./README.md)
- 完整 Classic AUTOSAR 驗收條件：[../autosar_ecu/README.md](../autosar_ecu/README.md)
- 新手系列導讀：[../doc/README.md](../doc/README.md)
