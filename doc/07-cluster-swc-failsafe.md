# 07 — 儀表核心大腦：車用有限狀態機（FSM）與安全降級

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[simple_ecu/src/main.c](../simple_ecu/src/main.c)、[simple_ecu/src/App_Cluster.h](../simple_ecu/src/App_Cluster.h)、[simple_ecu/src/App_Cluster.c](../simple_ecu/src/App_Cluster.c)

在車用嵌入式軟體中，用一堆布林旗標拼湊條件非常容易漏掉邊界組合；業界標準做法是採用**明確的有限狀態機（FSM，Finite State Machine）**，讓「每個狀態能接受哪些事件、要轉移去哪裡、進入時要做什麼」一目了然。（註：完整 Classic AUTOSAR 還需補上 OSEK OS、RTE 與標準 Runnable，詳見 [autosar_ecu/README.md](../autosar_ecu/README.md)。）

---

## 1. ECU 生命週期 FSM（`main.c`）

[main.c](../simple_ecu/src/main.c) 以 `Ecu_LifecycleStateType` 管理整顆 ECU 的開機與週期排程：
- **`ECU_STATE_STARTUP`**：初始化 UART、SP804 1 MHz Timer、BSW 堆疊（`Can → CanIf → PduR → E2E → Com → CanTp → Dcm`）與 `Com_IpduGroupStart()`，完成後切換至 `ECU_STATE_RUN`。
- **`ECU_STATE_RUN`**：連續輪詢 `Can_MainFunction_Read/Write`，每 **1 ms** 執行 `Com_MainFunction_Fast()`，每 **10 ms** 執行 `Com`、`CanTp`、`Dcm` 與 `App_Cluster_MainFunction_10ms()`。
- **`ECU_STATE_SAFE_HALT` / `default:`**：若狀態變數因異常落入非法值，立即停止 CAN 輸出並鎖定安全停機。

---

## 2. 儀表主狀態機與過熱警示子狀態機（`App_Cluster.c`）

[App_Cluster.c](../simple_ecu/src/App_Cluster.c) 拆成兩層明確的 `switch` 狀態機，所有狀態轉移集中由 `App_Cluster_DispatchEvent()` 與 `App_Cluster_TransitionTo()` 處理（並在 UART0 印出 `FSM Transition: A -> B`）：

```mermaid
stateDiagram-v2
    [*] --> INIT
    INIT --> WAIT_RX : EV_INIT_DONE
    WAIT_RX --> NORMAL : EV_RX_VALID
    WAIT_RX --> DEGRADED_TIMEOUT : EV_RX_TIMEOUT
    NORMAL --> DEGRADED_PLAUSIBILITY : EV_RX_IMPLAUSIBLE (SNA/超範圍)
    NORMAL --> DEGRADED_TIMEOUT : EV_RX_TIMEOUT (150ms/E2E錯誤)
    DEGRADED_PLAUSIBILITY --> NORMAL : EV_RX_VALID
    DEGRADED_PLAUSIBILITY --> DEGRADED_TIMEOUT : EV_RX_TIMEOUT
    DEGRADED_TIMEOUT --> NORMAL : 收到新 E2E 合法幀 (EV_RX_VALID)
```

為什麼要把降級細分成兩個狀態？
- **`DEGRADED_PLAUSIBILITY`**（超範圍 `RPM > 8000` 或 `SNA`）：通訊沒斷，每 10 ms 持續重檢，訊號合理即恢復。
- **`DEGRADED_TIMEOUT`**（150 ms 靜默或 E2E CRC 連續拒收）：**嚴格禁止使用舊緩衝區恢復**，必須等 `CAN0_AMSC_EngineData_RX_RxNotification()` 收到全新合法 E2E 幀才允許回到 `NORMAL`！

進入 `NORMAL` 後，水溫交由 4 狀態的**過熱警示子狀態機（`App_LampFsm_Step`）**以遲滯門檻運作：`>= 100 °C` 轉 `WARNING`、`>= 108 °C` 轉 `CRITICAL`、降回 `<= 104 °C` 降階、降回 `<= 95 °C` 才回 `OFF`；收到 `0xFF` 直接轉 `SNA`。

---

## ISO 26262 / MISRA C:2012 防禦設計重點

- **零動態記憶體（禁用 `malloc`/`free`）、零遞迴、所有迴圈皆有上限**。
- **強制 `default:` 安全分支（MISRA C Rule 16.4）**：每個 `switch` 皆含 `default:`，即使記憶體位元翻轉造成非法列舉值，也能決定性落入安全狀態。

---

[← 上一篇：06 — QEMU ARM 裸機與 MCAL 驅動](./06-qemu-baremetal-ecu.md) ｜ [目錄](./README.md) ｜ [下一篇：08 — ISO-TP 與 UDS 診斷服務 →](./08-uds-diagnostics.md)
