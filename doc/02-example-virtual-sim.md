# 02 — 免硬體起步：`example/` 的純 Python 虛擬模擬

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[example/sim_live.py](../example/sim_live.py)、[example/sim_modules/](../example/sim_modules/)

有了 `my_vehicle.dbc` 之後，第一步並不是立刻寫複雜的嵌入式 C 程式，而是先在 PC 上用純 Python 把訊號收發、物理變化與紀錄檔全部跑通——這就是 `example/` 的角色。

---

## `example/` 的模組化設計

[example/sim_live.py](../example/sim_live.py) 是精簡主入口，背後拆成 6 個職責清楚的模組（位於 `example/sim_modules/`）：

```text
  my_vehicle.dbc
        │
        ▼ (dbc_loader.py 解析規格)
  ui_plotter.py (滑桿調轉速 / 即時折線圖)
        │ 修改目標 RPM
        ▼
  can_worker.py (TX 執行緒每 50 ms 發送) ──► physics.py (轉速 → 引擎水溫 ODE 熱力學)
        │                                ──► e2e_p11.py (自動填 CRC + Counter)
        ▼ python-can 虛擬通道 (virtual / vcan0)
  can_worker.py (RX 執行緒收包解碼) ───────► logger.py (同步存 .csv / .asc / .blf)
```

幾個特別值得留意的實作巧思：
- **通用 DBC 驅動（`dbc_loader.py`）**：程式不把訊號名稱寫死，改傳入其他 `.dbc` 也能自動長出對應的圖表與滑桿。
- **真實熱力學連動（`physics.py`）**：當你把滑桿轉速拉高，水溫不是瞬間跳變，而是透過微分方程模型緩慢上升；超過 82 °C 水龜開啟、超過 96 °C 冷卻風扇啟動、降回 91 °C 以下才關閉（**遲滯控制 Hysteresis**，防止風扇在臨界點瘋狂開關）。
- **業界標準 Log 格式（`logger.py`）**：關閉模擬器後會同步產出 `.csv`、`.asc` 與 `.blf`，後兩者可直接丟進 SavvyCAN 或 Vector CANoe 分析。

---

## 為什麼還需要 `simple_ecu/`？

`example/sim_live.py` 非常適合快速驗證 DBC 設計，但從「真正做一顆車用 ECU」的角度來看，它還有三個明顯的界線：

1. **通訊範圍只限單一行程**：`python-can` 的 `interface="virtual"` 只在同一個 Python 行程的記憶體內互傳，無法跨行程連接另一支程式或虛擬機。
2. **沒有真正的接收端 ECU 邏輯**：`sim_live.py` 主要是自己發 `0x100`、自己收來畫圖，並沒有另一顆獨立的 `AMSC_Cluster` ECU 去檢查 E2E、判斷過熱警示燈、或回傳 `0x200`。
3. **尚未接觸 Classic AUTOSAR 嵌入式架構**：真實車用控制器跑的是 C 語言寫的 **AUTOSAR BSW 協定堆疊**，編譯成 MCU 機器碼（如 ARM）在資源有限、沒有作業系統或僅有 RTOS 的環境中執行。

因此，我們在不更動 `example/` 任何一行程式的前提下，在根目錄建立 **`simple_ecu/`**，把 `AMSC_Cluster` 做成一顆採用 **Classic AUTOSAR BSW 協定棧＋車用有限狀態機**、跑在 **QEMU ARM 虛擬晶片**上的精簡 ECU，並讓 `example/my_vehicle.dbc` 成為兩邊共同的溝通橋樑！

---

[← 上一篇：01 — CAN 與 DBC](./01-can-and-dbc.md) ｜ [目錄](./README.md) ｜ [下一篇：03 — 功能安全與 E2E Profile 11 →](./03-e2e-safety.md)
