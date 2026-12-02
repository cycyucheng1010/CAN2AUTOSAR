# 10 — 車廠怎麼驗收軟體？ASPICE SWE.4 與 SWE.5 實戰

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[simple_ecu/tests/unit/](../simple_ecu/tests/unit/)、[simple_ecu/tests/test_qemu_e2e.py](../simple_ecu/tests/test_qemu_e2e.py)

在車用產業中，軟體「能動」還不夠，還必須能證明「每一層都經過有系統的驗證」。全球車廠通用的流程標準叫做 **ASPICE（Automotive SPICE）**，其中的 **V-Model** 把測試清楚切分出不同層級：

```text
  左側：設計開發                        右側：對應驗證
  ──────────────                        ──────────────
  SWE.1 軟體需求   ◄──────────────────►  SWE.6 軟體需求驗證（整顆 ECU 黑箱功能驗收）
    └─ SWE.2 軟體架構 ◄───────────────►  SWE.5 軟體整合測試（跨模組介面／時序／回呼）
         └─ SWE.3 詳細設計 ◄──────────►  SWE.4 軟體單元驗證（單一函式白箱＋覆蓋率）
```

---

## SWE.4（軟體單元驗證）：隔離單一函式做白箱測試

**SWE.4** 不啟動 QEMU，而是直接在 PC 上用 Host 編譯器（`gcc --coverage`）搭配 **Mock 替身函式**，單獨拷問每一個 C 函式的邊界條件與防呆邏輯，並透過 **`gcov`** 檢查是否每一行與每個分支都有被跑到。

本專案在 `simple_ecu/tests/unit/` 建立了兩套 SWE.4 單元測試：

| 測試檔 | 被測單元（UUT） | Mock 隔離對象 | 驗證重點與覆蓋率 |
| :--- | :--- | :--- | :--- |
| `test_app_cluster.c` | `App_Cluster.c` | `Com_ReceiveSignal` / `Com_SendSignal` | 過熱子狀態機遲滯邊界（`95/96/99/100/104/105/108 °C`）、`SNA` 與超範圍 `RPM` 降級、Timeout/Recovery、DID `NULL` 與長度防呆（**83.5% 行 / 92.1% 分支執行**，未涵蓋處為防禦性 `default:` 分支） |
| `test_can_qemu.c` | `Can_Qemu.c` | `Bsp_CanUart*` / `CanIf_*` | 69-byte 封包格式、`Can_Write` 禁止同步觸發 `CanIf_TxConfirmation`、16 格確認佇列溢位保護、`DLC > 64` 丟棄（**100% 行 / 100% 分支執行**） |

執行 SWE.4 單元測試與覆蓋率報告：

```bash
make -C simple_ecu test-unit
```

---

## SWE.5（軟體整合測試）：拼起來跑在 QEMU 上驗證介面

單元各自沒問題，不代表拼在一起就不會打架（例如 [第 06 篇](./06-qemu-baremetal-ecu.md) 提到的 `Can_Write` 同步確認導致 `CanTp` 超時，就是典型的整合介面問題！）。

**SWE.5** 把真實的 `Can_Qemu`、BSW（`CanIf`/`PduR`/`Com`/`E2E`/`CanTp`/`Dcm`）與 `App_Cluster` 全部編譯進 QEMU ARM 映像檔，驗證跨層互動：
- **通訊棧整合**：`0x100` 經過 `CanIf → PduR → Com → E2E_P11Check` 驗證、150 ms 逾時回呼與 `0x200` E2E 保護回傳。
- **診斷棧整合**：`0x7E0`/`0x7E8` 多幀 ISO-TP（`0x22 F190`）與透過 `Dcm` 讀出 `Com` 收到的即時資料（`0x22 0100`）。

本專案的 [test_qemu_e2e.py](../simple_ecu/tests/test_qemu_e2e.py) 即涵蓋了完整整合（SWE.5）到整顆 ECU 外部行為驗收（SWE.6）的動態測試。想一次跑完 **SWE.4 + SWE.5**：

```bash
make -C simple_ecu test-all
```

---

[← 上一篇：09 — 虛實串接與自動化驗證](./09-host-bridge-and-testing.md) ｜ [回到目錄](./README.md)
