# 09 — 虛實合流與自動化測試：把整個系統跑起來

> 預估閱讀時間：約 2.5 分鐘｜對應程式：[autosar_ecu/scripts/qemu_can.py](../autosar_ecu/scripts/qemu_can.py)、[sim_qemu_live.py](../autosar_ecu/scripts/sim_qemu_live.py)、[tests/test_qemu_e2e.py](../autosar_ecu/tests/test_qemu_e2e.py)

來到最後一篇！我們已經有了跑在 QEMU 裡的 Classic AUTOSAR 儀表 ECU，現在來看看 Host 端如何把 **`example/my_vehicle.dbc` 的引擎模擬器**、**UDS 診斷儀** 與 **自動化驗收測試** 全部串成一個完整閉環。

---

## Host 端三支核心腳本的分工

1. **`qemu_can.py`（通訊橋接＋多用戶端廣播 Hub）**
   - 實作與 `Can_Qemu.c` 逐位元組一致的 69-byte TCP 編解碼，並附帶 Python 版 `verify_e2e_p11_nibble()`，用來反過來檢查 QEMU 送出的 `0x200` E2E 保護是否正確。
   - 由於 QEMU 的 `-serial tcp:127.0.0.1:9000` 一次只接受一條 TCP 連線，`qemu_can.py` 內建 **Broadcast Hub**：它連上 QEMU 的 `9000` 埠並開放 `9001` 埠，讓「引擎模擬器」與「UDS 診斷儀」可以**同時**對同一顆 QEMU ECU 通訊！

2. **`sim_qemu_live.py`（雙向即時模擬器）**
   - 以**唯讀**方式直接 import `example/sim_modules` 的熱力學模型與 E2E P11 產生器。
   - 每 50 ms 送出 `0x100 AMSC_EngineData` 到 QEMU，同時即時解碼並顯示 QEMU 回傳的 `0x200 AMSC_ClusterStatus`（警示燈、模式、E2E 狀態），並將雙向流量存成 `.csv`/`.asc`/`.blf`（於 `autosar_ecu/build/logs/`）。
   - GUI 模式附有 **RPM 滑桿**、**Pause TX（測逾時）** 與 **Inject Bad E2E CRC（測 E2E 故障）** 按鈕；無圖形介面時自動切換 `--headless`。

3. **`tests/test_qemu_e2e.py`（一鍵全自動端對端驗證）**
   - 自動啟動 QEMU，並在約 5 秒內依序驗證 6 大關鍵場景：
     1. 正常遙測（`2400 rpm` / `85 °C`）與 `0x200` E2E P11 Alive Counter 遞增
     2. 過熱升階（`102 °C → WARNING`、`110 °C → CRITICAL`）與降溫遲滯恢復（`90 °C → OFF`）
     3. E2E Bad CRC 故障注入 → QEMU 拒收並進入 `DEGRADED_SAFE`
     4. 恢復合法 E2E 報文 → 自動回到 `NORMAL`
     5. 匯流排靜默逾時（> 150 ms）→ `DEGRADED_SAFE` 與恢復
     6. UDS `0x10`、`0x3E`、多幀 `0x22 0xF190`（VIN）與即時遙測 `0x22 0x0100` / 計數器 `0x22 0x0101`

---

## 馬上動手試試看！

在專案根目錄下，只要這幾行指令就能親手體驗整套 Classic AUTOSAR 開發與測試流程：

```bash
# 1. 一鍵自動產碼、交叉編譯 ARM ELF，並執行 6 項 QEMU 端對端驗證測試
make -C autosar_ecu test

# 2. 若想手動互動（開啟 3 個終端機）：
# Terminal 1: 啟動 QEMU Classic AUTOSAR ECU
make -C autosar_ecu run-qemu
# Terminal 2: 啟動多用戶端 CAN Hub
./env/bin/python3 autosar_ecu/scripts/qemu_can.py --qemu-port 9000 --listen-port 9001
# Terminal 3: 跑引擎模擬器（加 --headless 可在純文字終端機執行）
./env/bin/python3 autosar_ecu/scripts/sim_qemu_live.py --port 9001 --headless --rpm 3600 --duration 10
# Terminal 4 (選用): 隨時插電腦查 UDS 診斷
./env/bin/python3 autosar_ecu/scripts/uds_tester.py --port 9001 --all
```

恭喜你走完從零建立 DBC、虛擬模擬、E2E 功能安全、Classic AUTOSAR 分層與產碼、QEMU 裸機驅動到 UDS 診斷的完整旅程！

---

[← 上一篇：08 — ISO-TP 與 UDS 診斷服務](./08-uds-diagnostics.md) ｜ [目錄](./README.md) ｜ [下一篇：10 — ASPICE SWE.4 與 SWE.5 測試實戰 →](./10-aspice-swe4-swe5.md)
