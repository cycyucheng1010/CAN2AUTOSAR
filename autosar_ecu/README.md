# `autosar_ecu` — 完整 Classic AUTOSAR ECU 預留目錄與驗收條件

> **目前狀態**：本目錄目前僅為規劃預留空間（尚無程式碼）。
> 若要執行目前可運作的 **QEMU ARM + Classic AUTOSAR BSW 精簡 ECU**，請參考 [../simple_ecu/README.md](../simple_ecu/README.md)。

---

## 為什麼要區分 `simple_ecu/` 與 `autosar_ecu/`？

[simple_ecu/](../simple_ecu/README.md) 雖然已經跑通了 `submodules/autoas-as` 的 BSW 通訊與診斷堆疊（`Can` / `CanIf` / `PduR` / `Com` / `E2E` / `CanTp` / `Dcm`），但仍採用裸機 `for(;;)` 輪詢排程、且應用層直接呼叫 `Com_*` API。

為了不誤導初學者，本專案嚴格界定：**唯有達成下列架構、介面與驗證條件，才稱得上是符合 Classic AUTOSAR 精神與規格的 `autosar_ecu/`。**

---

## 成為 `autosar_ecu/` 必須達成的條件（Acceptance Criteria）

### 1. 真實 AUTOSAR / OSEK OS 與中斷驅動排程（不可使用 `main()` 無窮輪詢）
- [ ] 移除 `main()` 中的 `for(;;)` Super-loop，改由 `StartOS()` 啟動 **OSEK/AUTOSAR OS**（可使用 `submodules/autoas-as/infras/system/kernel/os/`）。
- [ ] 由硬體計時器中斷（如 VersatilePB SP804 Timer IRQ + VIC）驅動 OS **Counter / Alarm / ScheduleTable**，週期性 Activate 具優先權的 `TASK(Task_1ms)`、`TASK(Task_10ms)` 等任務。
- [ ] 所有 BSW 週期函式由 **SchM（BSW Scheduler）** 統一排程，並具備正確的臨界區（Exclusive Area）保護。

### 2. ARXML 定義與自動生成的標準 RTE（Runtime Environment）
- [ ] 以標準 **ARXML**（或等價結構化介面描述）定義 SWC 的 Port Interface（Sender-Receiver、Client-Server）、Internal Behavior、Runnable 與觸發事件（`TimingEvent`、`DataReceivedEvent`、`OperationInvokedEvent`）。
- [ ] 由程式碼產生器產出標準 `Rte_Type.h`、`Rte_<SwcName>.h`、`Rte.c` 與 `*_MemMap.h`。

### 3. 嚴格解耦的 SWC 與標準 Runnable
- [ ] SWC 原始碼**嚴禁直接 `#include "Com.h"`、`"Dcm.h"`、`"CanIf.h"` 等 BSW 標頭檔**，僅允許 `#include "Rte_<SwcName>.h"`。
- [ ] 所有對外訊號與服務呼叫一律透過標準 RTE API：
  - `Rte_Read_<port>_<data>()` / `Rte_Write_<port>_<data>()`（收發 `AMSC_EngineData` / `AMSC_ClusterStatus`）
  - `Rte_Call_<port>_<op>()`（呼叫故障上報或底層服務）
- [ ] UDS DID 讀取改由 **Client-Server Port（`DataServices_DID_*`）** 對應之 `OperationInvokedEvent` Runnable 實作，而非由 `Dcm_Cfg.c` 直接綁定手寫函式。
- [ ] 遵守 AUTOSAR `Compiler.h`（`FUNC` / `P2VAR` / `P2CONST`）與 `MemMap.h`（`START_SEC_CODE` / `START_SEC_VAR`）分區巨集規範。

### 4. 完整系統服務與模式管理（`EcuM` / `BswM` / `ComM` / `CanSM`）
- [ ] 導入 **`EcuM`** 管理 ECU 啟動（StartupOne/Two）、RUN、POST_RUN 與 SLEEP 生命週期，不再於 `main.c` 手寫初始化與 `Com_IpduGroupStart()`。
- [ ] 導入 **`ComM` / `CanSM` / `BswM`** 管理通訊通道狀態切換、Bus-Off 恢復與模式仲裁。

### 5. RTE 層級 E2E 保護狀態與故障持久化（`E2EXf` / `Dem` / `NvM`）
- [ ] E2E Profile 11 檢核結果能直接回傳至 SWC（透過 **E2E Transformer `E2EXf`** 或 RTE Wrapper 回傳 `RTE_E_E2E_*` 狀態碼），不需僅靠逾時被動察覺。
- [ ] 導入 **`Dem`（Diagnostic Event Manager）** 與 **`NvM`（NVRAM Manager）**：當過熱嚴重、E2E 錯誤或 Rx Timeout 發生時，SWC 透過 `Rte_Call_Event_*_SetEventStatus()` 記錄標準 DTC 故障碼並持久化。
- [ ] 支援 UDS **`0x19`（ReadDTCInformation）** 與 **`0x14`（ClearDiagnosticInformation）** 讀取／清除故障碼。

### 6. 正式 ASPICE（SWE.4 / SWE.5）與 ISO 26262 驗證條件
- [ ] **SWE.4 單元驗證**：SWC 以獨立編譯方式針對 RTE Mock 執行單元測試，補足 **MISRA C:2012 靜態分析**（如 `cppcheck --addon=misra` 或商用靜態工具）與偏離紀錄（Deviation Report），並視目標 ASIL 等級檢核分支／MC/DC 覆蓋率。
- [ ] **SWE.5 整合驗證**：建立需求／架構／測試案例的**雙向追溯表（Traceability Matrix）**，並在 QEMU ARM 目標環境量測 **Worst-Case Stack Usage**、RAM/ROM 佔用與 10 ms 排程執行時間（WCET）。

---

## 與工作區其他目錄的關係

| 目錄 | 階段定位 | 說明 |
| :--- | :--- | :--- |
| [example/](../example/README.zh-TW.md) | 階段 1：純 Python 模擬 | 建立 `my_vehicle.dbc` 與 PC 端訊號／物理模型模擬 |
| [simple_ecu/](../simple_ecu/README.md) | 階段 2：BSW-only 精簡 ECU | 串接 `my_vehicle.dbc` + `autoas-as` BSW 執行於 QEMU（裸機排程、無 RTE/OS） |
| **`autosar_ecu/`（本目錄）** | **階段 3：完整 Classic AUTOSAR ECU** | **待達成上述 6 大條件後正式實作** |
