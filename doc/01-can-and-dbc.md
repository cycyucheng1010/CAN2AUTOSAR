# 01 — 車內神經網路：CAN 匯流排與 DBC 通訊字典

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[example/build_dbc.py](../example/build_dbc.py)、[example/my_vehicle.dbc](../example/my_vehicle.dbc)

## 什麼是 ECU 與 CAN？

現代汽車裡有數十顆微型電腦，分別掌管引擎、煞車、儀表、空調等工作，這些控制單元就稱為 **ECU（Electronic Control Unit）**。

如果每兩顆 ECU 之間都要單獨拉線，車內線束會重到無法想像。因此車廠採用 **CAN（Controller Area Network）匯流排**：所有 ECU 掛在同一對雙絞線上，採取**廣播機制**——任何節點送出一筆資料（稱為 **CAN Frame**），線上的其他節點都會收到，並依照 **CAN ID** 決定要不要處理。

一筆標準 CAN Frame 最多攜帶 **8 Bytes（64 bits）** 的原始位元組，例如：

```text
ID: 0x100 | Data: [80 25 7D 02 00 00 A4 13]
```

只看這串十六進位數字，誰也看不出裡面是轉速還是水溫——這正是 **DBC 檔案** 存在的意義。

---

## DBC：全車共用的「通訊翻譯字典」

**DBC（Database CAN）** 是一份純文字規格檔，定義了「哪一顆 ECU 會送哪個 ID、這 8 Bytes 裡哪幾個 bit 代表什麼物理訊號、怎麼換算成真實單位」。

在 [example/build_dbc.py](../example/build_dbc.py) 中，我們用開源套件 `cantools` 建立了一份標準 Classic AUTOSAR 風格的 `my_vehicle.dbc`，包含 **3 個節點** 與 **4 條報文**：

| CAN ID | 報文名稱 | 發送端 → 接收端 | 週期 / 類型 | 用途 |
| :--- | :--- | :--- | :--- | :--- |
| `0x100` | `AMSC_EngineData` | `AMSC_Engine` → `AMSC_Cluster` | 50 ms 週期 | 引擎轉速、水溫、引擎狀態、風扇請求 |
| `0x200` | `AMSC_ClusterStatus` | `AMSC_Cluster` → `AMSC_Engine` | 100 ms 週期 | 儀表過熱警示燈、運行模式、車外溫度 |
| `0x7E0` | `Diag_PhysReq_Cluster` | `Tester` → `AMSC_Cluster` | 事件觸發 | UDS 診斷儀發出的請求 |
| `0x7E8` | `Diag_PhysResp_Cluster` | `AMSC_Cluster` → `Tester` | 事件觸發 | 儀表 ECU 回傳的診斷結果 |

---

## 程式重點：物理值換算與無效值（SNA）

車用傳輸為了省空間，不會直接傳 4-byte 浮點數，而是用整數搭配 **Scale（倍率）** 與 **Offset（偏移量）** 來表達：

$$\text{Physical Value} = \text{Raw Value} \times \text{Scale} + \text{Offset}$$

看 [example/build_dbc.py](../example/build_dbc.py) 中 `EngineRPM` 與 `CoolantTemp` 的定義：

```python
# EngineRPM: 16 bits (Byte 0..1), 0.25 rpm/LSB -> raw=8000 代表 2000.0 rpm
Signal(name="EngineRPM", start=0, length=16,
       conversion=BaseConversion.factory(scale=0.25, offset=0, choices={65535: "SNA_INVALID"}),
       minimum=0, maximum=8000, unit="rpm")

# CoolantTemp: 8 bits (Byte 2), offset=-40 -> raw=125 代表 85 degC
Signal(name="CoolantTemp", start=16, length=8, raw_initial=65,  # 初始值 25 degC
       conversion=BaseConversion.factory(scale=1, offset=-40, choices={255: "SNA_INVALID"}),
       minimum=-40, maximum=214, unit="degC")
```

請特別留意兩個車用工程好習慣：
1. **初始值（`raw_initial`）**：開機尚未收到資料前，水溫預設 `65`（25 °C）而非 `0`（-40 °C），避免誤判。
2. **無效值（`SNA_INVALID`，Signal Not Available）**：保留最大值（`0xFFFF`、`0xFF`）專門代表「感測器失效或訊號不可信」，讓接收端能立刻偵測異常。

---

[← 回目錄](./README.md) ｜ [下一篇：02 — `example/` 純 Python 虛擬模擬 →](./02-example-virtual-sim.md)
