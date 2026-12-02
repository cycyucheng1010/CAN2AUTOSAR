# CAN2AUTOSAR — 開源 CAN 與 Classic AUTOSAR 多專案整合工作區

本專案透過 **Git Submodule** 整合現有開源車用專案，在不依賴商業軟體（如 Vector CANoe / CANdb++）與實體 CAN 硬體的情況下，涵蓋從 `.dbc` 建立、Python 虛擬 CAN 模擬，到以 **QEMU ARM** 執行 **Classic AUTOSAR 4.4** ECU（含 E2E、UDS 診斷與 ASPICE SWE.4/SWE.5 驗證）的完整開源工作流。

## 開發原則

- **Root 開發**：所有自行撰寫的程式、範例、教學文件與 Python 虛擬環境（`env/`）皆於本專案根目錄管理。
- **Submodules 零修改**：`submodules/` 內的開源專案維持乾淨不更動，純粹作為上游函式庫、BSW 與程式碼產生器呼叫。

---

## 目錄結構

```text
CAN2AUTOSAR/
├── README.md
├── .gitmodules                     # Submodule 設定（cantools / python-can / autoas-as）
├── env/                            # 統一建置於根目錄的 Python 虛擬環境
├── example/                        # DBC 建立與純 Python 即時虛擬 CAN 模擬範例
├── autosar_ecu/                    # Classic AUTOSAR 4.4 ECU（QEMU ARM 模擬與測試）
├── doc/                            # 新手系列教學文件（10 篇 3 分鐘內短文）
└── submodules/                     # 【不修改】現有開源專案（純供呼叫 / 連結）
    ├── cantools/
    ├── python-can/
    └── autoas-as/
```

---

## Submodule 專案清單

| Submodule 路徑 | 上游專案 | 負責角色 |
| :--- | :--- | :--- |
| `submodules/cantools` | https://github.com/cantools/cantools | 建立與解析 `.dbc`（Nodes / Signals / Bits / Cycle Rate） |
| `submodules/python-can` | https://github.com/hardbyte/python-can | CAN 匯流排收發、虛擬通道與 `.asc`/`.blf` 紀錄 |
| `submodules/autoas-as` | https://github.com/autoas/as | Classic AUTOSAR 4.4 BSW 與設定碼產生器（整合於 `autosar_ecu/`） |

---

## 各模組導覽

- **新手教學文件（[`doc/`](doc/README.md)）**：從零認識 CAN/DBC、E2E、Classic AUTOSAR 分層、QEMU 裸機、UDS 與 ASPICE SWE.4/SWE.5，共 10 篇短文，請見 [doc/README.md](doc/README.md)。
- **純 Python 虛擬 CAN 範例（[`example/`](example/README.zh-TW.md)）**：DBC 建立與即時波形模擬入門，詳細用法請參考 [example/README.zh-TW.md](example/README.zh-TW.md) 或 [example/README.md](example/README.md)。
- **QEMU Classic AUTOSAR ECU（[`autosar_ecu/`](autosar_ecu/README.md)）**：唯讀串接 `example/my_vehicle.dbc` 與 `submodules/autoas-as` 的 ARM926EJ-S 模擬 ECU、即時橋接與自動化測試，詳細用法請參考 [autosar_ecu/README.md](autosar_ecu/README.md)。

---

## 環境建置

### Linux / WSL2（推薦，支援完整 QEMU 與編譯測試）

```bash
# 1. 拉齊所有 Submodule
git submodule update --init --recursive

# 2. 建立 Python 虛擬環境並安裝依賴
python3 -m venv env
source env/bin/activate
pip install --upgrade pip
pip install -e ./submodules/python-can -e ./submodules/cantools
pip install matplotlib ply jinja2 pycrc scons

# 3. 安裝 QEMU 與 ARM 裸機交叉編譯工具鏈（供 autosar_ecu/ 使用）
sudo apt-get update && sudo apt-get install -y qemu-system-arm gcc-arm-none-eabi binutils-arm-none-eabi libnewlib-arm-none-eabi
```

> 若僅執行 `example/` 的純 Python 模擬，於 Windows PowerShell 建立虛擬環境並安裝 `python-can`、`cantools`、`matplotlib` 即可。

---

## To-do List

- [x] 整合 `submodules/autoas-as` 與 QEMU ARM Classic AUTOSAR ECU 模擬（`autosar_ecu/`）
- [x] 擴充雙向報文、E2E Profile 11 與 UDS（ISO-TP）診斷互動範例及自動化測試（SWE.4 / SWE.5）
- [x] 建立新手入門系列教學文件（`doc/`）
- [ ] 支援實體 CAN 硬體介面（Vector / PEAK / SocketCAN）
- [ ] 整合 `autoas-as` 原生 PC 工具（`CanBusSimulator` / `asone`）與靜態分析（MISRA C）
- [ ] 評估導入圖形化 CAN 模擬工具（例如 `COVESA/CANdevStudio`）

---

## 日常 Git 與 Submodule 維護

```bash
git status
git submodule status
git submodule update --remote --merge
```
