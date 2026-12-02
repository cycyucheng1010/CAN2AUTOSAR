# 07 — 儀表核心大腦：`App_Cluster.c` 過熱邏輯與安全降級

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[autosar_ecu/src/main.c](../autosar_ecu/src/main.c)、[autosar_ecu/src/App_Cluster.c](../autosar_ecu/src/App_Cluster.c)

底層 BSP 與 BSW 都打通後，終於來到整個 ECU 最核心的業務邏輯——**SWC（Software Component）**。在我們的專案裡，它由 [main.c](../autosar_ecu/src/main.c) 的排程器與 [App_Cluster.c](../autosar_ecu/src/App_Cluster.c) 共同組成。

---

## `main.c`：Classic AUTOSAR 的週期心跳

真實車用系統講求**時間確定性（Determinism）**，所有模組都按固定節拍運作。[main.c](../autosar_ecu/src/main.c) 的啟動與主迴圈非常直覺：

1. **初始化 BSW 堆疊**：依序呼叫 `Can_Init → CanIf_Init → PduR_Init → E2E_Init → Com_Init → CanTp_Init → Dcm_Init`，最後啟動 CAN 通道與 `Com_IpduGroupStart(COM_GROUP_ID_CAN0, TRUE)`（若忘了這行，`Com` 不會收發任何訊號！）。
2. **雙節拍排程迴圈**：
   - **連續輪詢**：`Can_MainFunction_Read()` 與 `Can_MainFunction_Write()`（低延遲收發 CAN 幀）。
   - **每 1 ms**：`Com_MainFunction_Fast()`。
   - **每 10 ms**：依序執行 `Com_MainFunction()`、`CanTp_MainFunction()`、`Dcm_MainFunction()` 與 `App_Cluster_MainFunction_10ms()`。

---

## `App_Cluster.c` 的兩大核心行為

### 1. 過熱警示燈與遲滯判斷（`evaluate_overheat_lamp`）

每隔 10 ms，`App_Cluster` 透過 `Com_ReceiveSignal()` 取出最新水溫（`raw = degC + 40`），以**遲滯門檻**決定 `OverheatWarnLamp` 狀態，避免水溫在臨界點上下浮動造成警示燈閃爍：

| 水溫條件 | `OverheatWarnLamp` 狀態 | 說明 |
| :--- | :--- | :--- |
| `>= 108 °C` (`raw >= 148`) | `2` (`CRITICAL`) | 嚴重過熱警報 |
| `>= 100 °C` (`raw >= 140`) | `1` (`WARNING`) | 過熱警告（從 `CRITICAL` 降溫須 `<= 104 °C` 才降階） |
| `<= 95 °C` (`raw <= 135`) | `0` (`OFF`) | 溫度正常 |
| `raw == 0xFF` | `3` (`SNA`) | 感測器無效值 → 觸發安全降級 |

### 2. 安全狀態遷移（`enter_safe_state` → `DEGRADED_SAFE`）

以下三種異常任一發生時，ECU 會立刻進入安全降級模式（`ClusterMode = 2 (DEGRADED_SAFE)`、`OverheatWarnLamp = 3 (SNA)`）：
- **匯流排靜默逾時**：超過 **150 ms** 沒收到 `0x100`，`Com` 自動觸發 `CAN0_AMSC_EngineData_RX_RxTimeout()`。
- **E2E P11 校驗失敗**：CRC 錯誤或 Counter 異常時，`Com` 拒收髒資料且不重設逾時計時器，150 ms 後同樣觸發降級。
- **輸入合理性（Plausibility）異常**：收到 `EngineRPM > 8000` 或 `SNA` 無效值。

一旦恢復收到合法的 E2E `0x100` 報文，`CAN0_AMSC_EngineData_RX_RxNotification()` 就會解除逾時旗標，平順恢復 `NORMAL`！

---

## 為什麼車用 C 程式碼長得特別「嚴謹」？

翻開 `App_Cluster.c`，你會發現它遵守 **ISO 26262** 與 **MISRA C:2012** 規範：
- **零動態記憶體（禁用 `malloc` / `free`）**：避免碎片化與執行期記憶體不足。
- **零遞迴、所有迴圈皆有上限**：確保每次 10 ms 排程都在可預測時間內完成。
- **明確固定寬度型別（`uint8_t` / `uint16_t` / `uint32_t`）與完整大括號 `{}`**：消除跨平台字長差異與語法誤判風險。

---

[← 上一篇：06 — QEMU ARM 裸機與 MCAL 驅動](./06-qemu-baremetal-ecu.md) ｜ [目錄](./README.md) ｜ [下一篇：08 — ISO-TP 與 UDS 診斷服務 →](./08-uds-diagnostics.md)
