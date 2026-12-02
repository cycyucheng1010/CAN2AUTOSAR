# 04 — 初探 Classic AUTOSAR：為什麼要分這麼多層？

> 預估閱讀時間：約 3 分鐘｜對應程式：[submodules/autoas-as/infras/](../submodules/autoas-as/infras/)、[simple_ecu/src/main.c](../simple_ecu/src/main.c)

第一次看到 AUTOSAR 架構圖的新手，常會被滿牆的縮寫嚇到：`MCAL`、`CanIf`、`PduR`、`Com`、`E2E`、`CanTp`、`Dcm`、`SWC`……其實它的核心理念非常單純：**「把硬體與應用邏輯徹底切開，讓軟體能跨晶片重複使用」**。

換晶片時（例如從 QEMU 換成真實的 NXP / Infineon 車用 MCU），你只需要換掉最底層的硬體驅動，上層的儀表邏輯與診斷服務**一行都不用改**。

---

## 用「跨國寄包裹」秒懂三層架構

你可以把一顆 Classic AUTOSAR ECU 想像成一家分工嚴密的公司：

```mermaid
flowchart TB
    SWC["應用層 SWC：App_Cluster.c<br/>（業務主管：決定何時亮過熱警示燈、何時降級）"]
    subgraph BSW["基礎軟體層 BSW（submodules/autoas-as/infras/）"]
        Com["Com + E2E<br/>（打包拆包＋防偽品管）"]
        Dcm["Dcm<br/>（客服專員：處理 UDS 診斷）"]
        CanTp["CanTp<br/>（大包裹拆箱組裝：ISO-TP）"]
        PduR["PduR<br/>（總機分流中心：決定送去哪個部門）"]
        CanIf["CanIf<br/>（收發室：把 CAN ID 轉成內部編號）"]
    end
    MCAL["微控制器抽象層 MCAL：Can_Qemu.c<br/>（快遞員：直接操作硬體暫存器 / UART1）"]

    SWC <-->|"Com_SendSignal / Com_ReceiveSignal"| Com
    SWC <-->|"App_ReadDid_* 回呼"| Dcm
    Com <--> PduR
    Dcm <--> PduR
    PduR <--> CanIf
    PduR <--> CanTp
    CanTp <--> CanIf
    CanIf <-->|"Can_Write / CanIf_RxIndication"| MCAL
```

---

## 一筆 CAN Frame 進來後的真實旅程

當 QEMU 收到一筆來自外部的 CAN Frame 時，在我們的 `AMSC_Cluster` 裡會沿著這條路徑往上走：

1. **MCAL（`Can_Qemu.c`）**：從硬體（PL011 UART1）讀出原始位元組，還原出 `CanId` 與 `Data`，呼叫 `CanIf_RxIndication()`。
2. **CanIf（CAN Interface）**：查表比對 `CanId`：
   - 若是 **`0x100`（一般通訊）** → 交給 `PduR`，再轉送到 **`Com`**。
   - 若是 **`0x7E0`（診斷請求）** → 交給 **`CanTp`**（負責單幀／多幀重組），重組完成後經 `PduR` 轉給 **`Dcm`**。
3. **E2E + Com**：`Com` 在把資料寫入緩衝區前，會先呼叫自動生成的 `RxIpduCallout`（即 `E2E_P11Check`）：
   - **驗證通過**：更新訊號緩衝區、重設 150 ms 逾時計時器，並通知應用層。
   - **驗證失敗**：直接丟棄這筆髒資料，不重設逾時計時器！
4. **應用層（`App_Cluster.c`）**：應用層完全不需要知道 CAN ID 是 `0x100`、也不用自己寫位元位移，只需讀取解碼後的訊號交給狀態機判斷即可！（註：`simple_ecu/` 為了教學精簡，直接由應用層呼叫 `Com_ReceiveSignal()`；正式完整 Classic AUTOSAR 會在中間再夾一層 **RTE** 與 **OSEK OS**，詳見 [autosar_ecu/README.md](../autosar_ecu/README.md)。）

這就是 Classic AUTOSAR 分層的威力：**每一層只管一件事，而且全由標準介面串起來。**

---

[← 上一篇：03 — E2E Profile 11](./03-e2e-safety.md) ｜ [目錄](./README.md) ｜ [下一篇：05 — 從 DBC 自動生成 BSW 程式碼 →](./05-dbc-to-codegen.md)
