# 08 — 進廠插電腦的原理：ISO-TP 與 UDS 診斷服務

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[autosar_ecu/config/Dcm.json](../autosar_ecu/config/Dcm.json)、[autosar_ecu/src/App_Cluster.c](../autosar_ecu/src/App_Cluster.c)、[autosar_ecu/scripts/uds_tester.py](../autosar_ecu/scripts/uds_tester.py)

車子開進保養廠時，技師把診斷儀插上 OBD-II 接口，就能讀出車身碼（VIN）、即時水溫轉速甚至故障碼。這套全球車廠共通的「問答協定」就是 **UDS（Unified Diagnostic Services，ISO 14229）**。

---

## 8 Bytes 怎麼傳 17 字元的 VIN？認識 ISO-TP（`CanTp`）

標準 CAN 一幀最多 8 Bytes，但我們的車身碼 DID `0xF190` 回覆總長高達 **20 Bytes**（`62 F1 90` + 17 字元 `CAN2AUTOSARQEMU01`），一幀根本塞不下！

這時就需要 **ISO-TP（ISO 15765-2，在 AUTOSAR 裡叫 `CanTp`）** 來自動拆包與重組：

```text
  Tester (0x7E0)                                    QEMU AMSC_Cluster (0x7E8)
  ──────────────                                    ─────────────────────────
  [03 22 F1 90 55 55 55 55]  ── Single Frame (SF) ──►  CanTp -> PduR -> Dcm
                                                       呼叫 App_ReadDid_F190_VIN()
  [10 14 62 F1 90 43 41 4E]  ◄── First Frame (FF)  ──  宣告總長 0x014 = 20 Bytes
  [30 00 00 55 55 55 55 55]  ── Flow Control (FC)  ──► 允許繼續送 (Clear To Send)
  [21 32 41 55 54 4F 53 41]  ◄── Consecutive #1    ──  續傳第 1 段
  [22 52 51 45 4D 55 30 31]  ◄── Consecutive #2    ──  續傳第 2 段（重組完成！）
```

- **單幀（SF，首位 `0x0_`）**：7 Bytes 以內的短請求／回覆一幀搞定。
- **多幀（FF `0x1_` → FC `0x30` → CF `0x21, 0x22...`）**：超過 7 Bytes 自動交握分片！

---

## 本專案實作的三個 UDS 服務（`Dcm.json`）

UDS 的設計規則非常好記：**請求服務編號（SID）若成功，回應首碼一定是 `SID + 0x40`**（例如 `0x22` → `0x62`；若拒絕則回 `0x7F` 否定回應碼 NRC）：

| 服務 | 請求範例 | 正面回應範例 | 在 `AMSC_Cluster` 的用途 |
| :--- | :--- | :--- | :--- |
| **`0x10` SessionControl** | `10 03` | `50 03 00 32 01 F4` | 切換至延伸診斷模式（`Extended Session`），由 `App_GetSessionChangePermission()` 審核 |
| **`0x3E` TesterPresent** | `3E 00` | `7E 00` | 診斷儀心跳包，避免延伸模式超過 5 秒（`S3Server`）自動退回預設模式 |
| **`0x22` ReadDataByIdentifier** | `22 F1 90`<br>`22 01 00`<br>`22 01 01` | `62 F1 90 ...`<br>`62 01 00 ...`<br>`62 01 01 ...` | 讀取三個自訂 DID：<br>• `0xF190`：17 字元 VIN（驗證多幀 ISO-TP）<br>• `0x0100`：即時轉速、水溫、警示燈與模式<br>• `0x0101`：合法 E2E 收包數與逾時次數 |

想在自己電腦上親眼看到這整個問答過程，只需對運行中的 QEMU 執行：

```bash
./env/bin/python3 autosar_ecu/scripts/uds_tester.py --port 9000 --all
```

---

[← 上一篇：07 — 儀表 SWC 與安全降級](./07-cluster-swc-failsafe.md) ｜ [目錄](./README.md) ｜ [下一篇：09 — 虛實串接與自動化端對端驗證 →](./09-host-bridge-and-testing.md)
