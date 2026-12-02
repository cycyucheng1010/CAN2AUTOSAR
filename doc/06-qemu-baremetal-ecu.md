# 06 — 在電腦裡養一顆 ARM 晶片：QEMU 裸機與 MCAL 驅動

> 預估閱讀時間：約 3 分鐘｜對應程式：[autosar_ecu/platform/versatilepb/](../autosar_ecu/platform/versatilepb/)、[autosar_ecu/Makefile](../autosar_ecu/Makefile)

沒有實體車用開發板，怎麼跑真正的嵌入式 C 程式？答案就是 **QEMU**——一套能精確模擬 CPU 指令與硬體週邊（計時器、序列埠）的開源虛擬機。

本專案使用 `arm-none-eabi-gcc` 把 AUTOSAR BSW 與應用層交叉編譯成 **ARM926EJ-S 裸機執行檔**（`amsc_cluster_qemu.elf`，僅約 29.7 KB），直接跑在 `qemu-system-arm -M versatilepb` 上。所謂**裸機（Bare-Metal）**，就是裡面沒有 Linux 或 Windows，開機第一條指令直接跑我們自己的程式！

---

## 裸機 BSP 的四塊拼圖（`platform/versatilepb/`）

| 檔案 | 在真實 MCU 上對應的角色 | 關鍵實作重點 |
| :--- | :--- | :--- |
| `startup.S` & `versatilepb.ld` | 開機啟動碼與記憶體配置 | 設定 RAM 起始位址 `0x00010000`、初始化堆疊（64 KB）、清零 `.bss`、提供關中斷/開中斷 `Std_EnterCritical()`，最後跳進 `main()` |
| `timer_sp804.c` | 硬體計時器（MCU Timer） | 啟用 VersatilePB 的 SP804 32-bit 倒數計時器（1 MHz），提供 1 微秒精度的 `Std_GetTime()`，讓 AUTOSAR 的 10 ms 排程與 150 ms 逾時準確運作 |
| `uart_pl011.c` | 雙序列埠（PL011 UART0 / UART1） | **UART0 (`0x101F1000`)** 接主控台印出 ECU Log（`-serial stdio`）；**UART1 (`0x101F2000`)** 綁定 TCP Port `9000` 當作虛擬 CAN 通道 |
| `Can_Qemu.c` | **AUTOSAR MCAL CAN 驅動** | 實作 `Can_Init`、`Can_SetControllerMode`、`Can_Write`、`Can_MainFunction_Read` 與 `Can_MainFunction_Write` |

---

## 虛擬 CAN 的 69-byte 封包格式

為了與 `submodules/autoas-as` 既有的 PC 工具相容，`Can_Qemu.c` 採用 `autoas-as` 原生定義的 **69-byte Serial-CAN 格式**透過 UART1 傳送：

```text
[ Byte 0 .. 63 : CAN Payload (不足補 0) ] [ Byte 64 .. 67 : 32-bit CAN ID (Big-Endian) ] [ Byte 68 : DLC ]
```

---

## 實戰踩坑重點：為什麼 `CanIf_TxConfirmation` 必須「延遲觸發」？

這是車用新手非常容易踩到、但在實作本專案時親眼驗證的經典 AUTOSAR 契約：

當 `CanTp`（ISO-TP 多幀傳輸）呼叫 `CanIf_Transmit() → Can_Write()` 送出第一幀時，**`CanTp` 要等到 `Can_Write()` 回傳 `E_OK` 之後，才會把自己的狀態機切換成「等待傳送完成」**。

- ❌ **錯誤做法**：在 `Can_Write()` 裡面直接同步呼叫 `CanIf_TxConfirmation()`。這會導致 `CanTp` 還沒切換狀態就先收到確認、直接忽略它，接著傻等到超時失敗（多幀 UDS 就會斷線！）。
- ✅ **正確做法（`Can_Qemu.c` 現況）**：`Can_Write()` 送完資料後，只把 `swPduHandle` 放進固定大小（16 格、零動態記憶體）的環形佇列，立即回傳 `E_OK`；再由主迴圈呼叫 `Can_MainFunction_Write()` 統一派發 `CanIf_TxConfirmation()`。

這個小改動，就讓多幀 ISO-TP（17 Bytes 的 VIN 讀取）一次穩定過關！

---

[← 上一篇：05 — DBC 自動程式碼生成](./05-dbc-to-codegen.md) ｜ [目錄](./README.md) ｜ [下一篇：07 — 儀表 SWC 與安全降級機制 →](./07-cluster-swc-failsafe.md)
