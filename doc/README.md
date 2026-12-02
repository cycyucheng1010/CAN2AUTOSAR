# CAN2AUTOSAR 新手導讀：從虛擬 CAN 到 QEMU 精簡 AUTOSAR BSW ECU

> 預估閱讀時間：約 2 分鐘｜適合對象：第一次接觸車用電子、CAN 匯流排與 Classic AUTOSAR 的開發者

歡迎來到 **CAN2AUTOSAR**！傳統車用軟體開發往往需要昂貴的商業工具與實體開發板，但本專案透過全開源工具鏈（`cantools`、`python-can`、`autoas-as` 與 `QEMU`），讓你在一般電腦上就能走完一條**接近真實車廠流程**的開發路線：

```text
  example/ (純 Python 起步)               simple_ecu/ (QEMU 虛擬 ARM 精簡 ECU)
  ─────────────────────────               ────────────────────────────────────
  建立 DBC 通訊字典                        直接讀取同一個 DBC
        │                                       │
        ▼                                       ▼
  Python 即時模擬引擎訊號  ◄── 虛擬 CAN ──►  autoas-as Classic AUTOSAR BSW
  (含熱力學模型 + E2E)       (TCP 69 Bytes)  (Com / E2E / CanIf / CanTp / Dcm)
                                                │
                                                ▼
                                          儀表應用層 FSM + UDS 診斷服務
```

本系列共 10 篇短文，**每一篇都控制在 3 分鐘內讀完**，帶你循序漸進理解從 `example/` 到 `simple_ecu/` 的每個設計與程式重點。

---

## 學習地圖（建議依序閱讀）

| 篇目 | 主題 | 預估時間 | 核心對應目錄 / 檔案 |
| :--- | :--- | :---: | :--- |
| [01 — CAN 匯流排與 DBC 通訊字典](./01-can-and-dbc.md) | 認識 ECU、CAN Frame 與 DBC 規格設計 | 2.5 分鐘 | `example/build_dbc.py`, `example/my_vehicle.dbc` |
| [02 — `example/` 純 Python 虛擬模擬](./02-example-virtual-sim.md) | 物理模型、即時波形與跨向 AUTOSAR 的契機 | 2.5 分鐘 | `example/sim_live.py`, `example/sim_modules/` |
| [03 — 功能安全與 E2E Profile 11](./03-e2e-safety.md) | CRC、Counter 與 DataID 如何防止錯誤訊號 | 2.5 分鐘 | `example/sim_modules/e2e_p11.py` |
| [04 — 初探 Classic AUTOSAR 分層架構](./04-autosar-layers.md) | 用「寄包裹」秒懂 MCAL / BSW / SWC | 3 分鐘 | `submodules/autoas-as/infras/` |
| [05 — 從 DBC 自動生成 BSW 程式碼](./05-dbc-to-codegen.md) | JSON 設定與程式碼產生器工作流 | 2.5 分鐘 | `simple_ecu/config/`, `simple_ecu/scripts/gen_bsw.py` |
| [06 — QEMU ARM 裸機與 MCAL 驅動](./06-qemu-baremetal-ecu.md) | 開機、1 MHz 計時、UART 虛擬 CAN 與延遲確認 | 3 分鐘 | `simple_ecu/platform/versatilepb/` |
| [07 — 儀表狀態機（FSM）與安全降級](./07-cluster-swc-failsafe.md) | 生命週期 FSM、過熱子狀態機、`DEGRADED_SAFE` 與車用 C 規範 | 2.5 分鐘 | `simple_ecu/src/App_Cluster.c`, `main.c` |
| [08 — ISO-TP 與 UDS 診斷服務](./08-uds-diagnostics.md) | 8 Bytes 如何傳 17 字元 VIN？拆解 `0x10`/`0x22`/`0x3E` | 2.5 分鐘 | `simple_ecu/config/Dcm.json`, `scripts/uds_tester.py` |
| [09 — 虛實串接與自動化端對端驗證](./09-host-bridge-and-testing.md) | Hub 併發串接、即時模擬器與 6 項自動化測試 | 2.5 分鐘 | `simple_ecu/scripts/`, `tests/test_qemu_e2e.py` |
| [10 — ASPICE SWE.4 與 SWE.5 測試實戰](./10-aspice-swe4-swe5.md) | 單元測試＋`gcov` 覆蓋率 vs QEMU 整合測試 | 2.5 分鐘 | `simple_ecu/tests/unit/`, `tests/test_qemu_e2e.py` |

---

## 本專案的核心設計原則

閱讀程式碼時，你會發現我們嚴格遵守三個原則：
1. **`submodules/` 零修改**：上游開源專案（`cantools`、`python-can`、`autoas-as`）只呼叫與連結，不改動其原始碼。
2. **`example/` 零修改**：`simple_ecu/` 以**唯讀**方式直接引用 `example/my_vehicle.dbc` 與 `example/sim_modules/`，確保「單一 DBC 真相來源（Single Source of Truth）」。
3. **清楚區分階段**：`simple_ecu/` 採裸機 FSM 排程＋BSW 通訊／診斷棧（無 OS/RTE）；完整 Classic AUTOSAR 所需達成條件請見 [autosar_ecu/README.md](../autosar_ecu/README.md)。

準備好了嗎？從 [第 1 篇：CAN 匯流排與 DBC 通訊字典](./01-can-and-dbc.md) 開始吧！
