# 03 — 功能安全第一課：E2E Profile 11 防篡改與防當機

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[example/sim_modules/e2e_p11.py](../example/sim_modules/e2e_p11.py)、[autosar_ecu/config/E2E.json](../autosar_ecu/config/E2E.json)

## 為什麼 CAN 本身有 CRC 還不夠？

CAN 控制器硬體雖然內建 CRC 檢查，但它只能保護「電線傳輸瞬間有沒有雜訊」，卻防不了軟體層面的致命故障，例如：
- **發送端軟體當機**：一直重複送出同一筆舊水溫（Frozen Data），儀表以為水溫正常，引擎卻已經燒壞。
- **路由錯置（Masquerading）**：閘道器或設定出錯，把別條報文的資料塞進引擎報文裡。
- **記憶體位元翻轉**：資料還沒送出 CAN 硬體前就已經損毀。

為了滿足車用功能安全標準 **ISO 26262**，AUTOSAR 定義了 **E2E（End-to-End Protection）**——在應用層資料打包時就加上「防偽封條」，接收端拆封時逐項核對。

---

## E2E Profile 11 的三個安全欄位

本專案的 `0x100 AMSC_EngineData` 與 `0x200 AMSC_ClusterStatus` 都在 8-byte 報文的尾端（Byte 6～7）配置了 **AUTOSAR E2E Profile 11（NIBBLE 模式）**：

```text
Byte 0..1 : EngineRPM (16 bit)
Byte 2    : CoolantTemp (8 bit)
Byte 3    : EngineState (2 bit) + CoolingFanReq (2 bit)
Byte 4..5 : Reserved (0x00)
Byte 6    : EngineData_CRC          (8 bit, offset=48)  ← 防資料竄改 (CRC-8 SAE J1850)
Byte 7    : [3:0] EngineData_Counter      (4 bit, offset=56) ← 防卡死/重複 (0..14 循環)
            [7:4] EngineData_DataIDNibble (4 bit, offset=60) ← 防收錯報文 (DataID 高 4 位)
```

三個欄位各司其職：
1. **Counter（4-bit 活耀計數器）**：每送一幀就 `+1`（在 `0..14` 之間循環，`15` 保留為無效）。若接收端連收兩幀相同的 Counter，就知道發送端可能卡住了。
2. **DataID（12-bit 報文識別碼）**：`0x100` 對應 `DataID=0x0100`，`0x200` 對應 `DataID=0x0200`。高 4 位元寫在封包內，低 8 位元不送出但會**參與 CRC 運算**，因此就算別的報文誤闖，CRC 也一定算不過。
3. **CRC-8（SAE J1850）**：對 `DataID` 與除了 CRC 本身以外的全部資料位元組計算雜湊值（多項式 `0x1D`、初值 `0xFF`、輸出 XOR `0xFF`）。

---

## 跨語言逐位元對齊的關鍵

在我們的整合架構中，**Python 端（`AMSC_Engine`）負責 `Protect` 封裝**，**QEMU C 語言端（`autoas-as` `E2E.c`）負責 `Check` 驗證**（反之 `0x200` 則是 QEMU 封裝、Python 驗證）。只要其中一個 bit 的順序或偏移量差一點點，雙方就會全部拒收！

[example/sim_modules/e2e_p11.py](../example/sim_modules/e2e_p11.py) 與 [autosar_ecu/config/E2E.json](../autosar_ecu/config/E2E.json) 精準對齊了相同的參數：`DataIDMode = "NIBBLE"`、`CRCOffset = 48`、`CounterOffset = 56`、`DataIDNibbleOffset = 60`。當測試故意翻轉 Byte 6（Bad CRC）時，QEMU 端會立刻印出 `E2EE :[0] P11 Wrong Crc` 並拒收該幀！

---

[← 上一篇：02 — `example/` 虛擬模擬](./02-example-virtual-sim.md) ｜ [目錄](./README.md) ｜ [下一篇：04 — 初探 Classic AUTOSAR 分層架構 →](./04-autosar-layers.md)
