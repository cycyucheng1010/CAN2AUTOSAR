# 05 — 從 DBC 到 C 語言：BSW 自動程式碼生成

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[autosar_ecu/config/](../autosar_ecu/config/)、[autosar_ecu/scripts/gen_bsw.py](../autosar_ecu/scripts/gen_bsw.py)

## 為什麼 AUTOSAR 靠「生成」而不是「手寫」？

剛入門的人常好奇：一輛車有上千個 CAN 訊號，難道工程師要手寫上千個 bit-mask 與路由表嗎？
**完全不用！** Classic AUTOSAR 的核心工作流是 **Configuration-Driven Code Generation（設定檔驅動程式碼生成）**：

- **BSW 靜態原始碼（固定不變）**：位於 `submodules/autoas-as/infras/`，例如 `Com.c`、`E2E.c`、`CanIf.c`、`Dcm.c`。
- **BSW 設定程式碼（自動生成）**：每次 `my_vehicle.dbc` 或 JSON 設定更新，就重新產出 `*_Cfg.c` 與 `*_Cfg.h`，把訊號位置、週期、路由表與 E2E 參數全部編進 C 結構體。

---

## `autosar_ecu/config/` 的 6 份設定檔

在 `autosar_ecu/config/` 裡，我們針對 **`AMSC_Cluster`** 這顆 ECU 寫了 6 份精簡的 JSON 設定（格式完全對齊 `submodules/autoas-as/tools/generator`）：

| 設定檔 | 負責定義的內容 |
| :--- | :--- |
| `Com.json` | 宣告本機節點 `"Me": "AMSC_Cluster"`、開啟 `"UseDbc": true`、設定 `"TimeoutFactor": 3`（50 ms × 3 = 150 ms 逾時）並掛載 E2E Callout |
| `E2E.json` | 設定 `0x100` 做 `CheckP11`、`0x200` 做 `ProtectP11`（NIBBLE 模式，偏移量 48 / 56 / 60） |
| `CanIf.json` | 自動匯入 DBC 報文，並補上 UDS `0x7E0` (RX) / `0x7E8` (TX) 導向 `CanTp` |
| `PduR.json` | 自動建立 `CanIf ↔ Com` 路由，並加上 `CanTp ↔ Dcm` 診斷路由 |
| `CanTp.json` | 建立 ISO-TP 點對點通道 `P2P` |
| `Dcm.json` | 開放 UDS `0x10`、`0x3E` 與 `0x22`（註冊 `0x0100`、`0x0101`、`0xF190` 三個 DID） |

---

## `gen_bsw.py` 解決的實戰眉角

執行 `make gen` 時，[autosar_ecu/scripts/gen_bsw.py](../autosar_ecu/scripts/gen_bsw.py) 做了三件非常實用的事，讓我們能**同時維持 `example/` 與 `submodules/` 零修改**：

1. **相容性轉換**：`example/my_vehicle.dbc` 含有節點註解 `CM_ BU_ ...`，而上游 `autoas-as` 內建的簡易 PLY 語法解析器不支援該行。`gen_bsw.py` 用 `cantools` 唯讀載入 `example/my_vehicle.dbc`，自動輸出乾淨的 `build/cfg/my_vehicle_com.dbc`（只保留給 `Com` 的週期應用報文 `0x100`/`0x200`）。
2. **診斷 ID 一致性檢查**：順便從 `example/my_vehicle.dbc` 核對 `Diag_PhysReq_Cluster (0x7E0)` 與 `Diag_PhysResp_Cluster (0x7E8)` 是否與 `CanIf.json` 完全一致，防止改了 DBC 卻忘記同步設定。
3. **呼叫上游產生器**：直接呼叫 `submodules/autoas-as/tools/generator.Generate()`，在 `autosar_ecu/build/cfg/GEN/` 產出 17 個檔案——例如 `Com_Cfg.c` 尾端就自動長出了 E2E 掛鉤函式：

```c
/* 由 autoas-as generator 自動產生於 build/cfg/GEN/Com_Cfg.c */
boolean CAN0_AMSC_ClusterStatus_TX_TxIpduCallout(PduIdType PduId, const PduInfoType *PduInfoPtr) {
  Std_ReturnType ret = E2E_P11Protect(E2E_PROTECT_P11_AMSC_CLUSTER_STATUS, PduInfoPtr->SduDataPtr, PduInfoPtr->SduLength);
  return (E_OK == ret);
}
```

你完全沒手寫這段膠水碼，它就已經自動接好了 `Com` 與 `E2E`！

---

[← 上一篇：04 — Classic AUTOSAR 分層架構](./04-autosar-layers.md) ｜ [目錄](./README.md) ｜ [下一篇：06 — QEMU ARM 裸機與 MCAL 驅動 →](./06-qemu-baremetal-ecu.md)
