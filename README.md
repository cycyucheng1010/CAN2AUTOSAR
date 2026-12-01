# AUTOSAR-open — 開源 CAN 與 Classic AUTOSAR 多專案整合工作區

本專案透過 **Git Submodule** 整合現有開源車用專案，在不依賴商業軟體（如 Vector CANoe / CANdb++）與實體 CAN 硬體的情況下，進行 CAN Database 建立、訊號模擬與視覺化開發。

## 開發原則

- **Root 開發**：所有自行撰寫的程式、範例與 Python 虛擬環境（`.venv`）皆於本專案管理。
- **Submodules 零修改**：`submodules/` 內的開源專案維持乾淨不更動，純粹作為上游函式庫與工具呼叫，方便日後同步上游更新。

---

## 目錄結構

```text
C:\AUTOSAR-open\
├── README.md
├── .gitmodules                     # Submodule 設定（cantools / python-can / autoas-as）
├── .venv\                          # 統一建置於根目錄的虛擬環境
├── example\                        # 範例程式與說明文件
│   ├── build_dbc.py                # 呼叫 cantools 建立 .dbc 資料庫
│   ├── sim_live.py                 # 通用 DBC 驅動即時 CAN 模擬與視覺化程式
│   ├── README.md                   # 範例完整說明（English）
│   └── README.zh-TW.md             # 範例完整說明（繁體中文）
└── submodules\                     # 【不修改】現有開源專案（純供呼叫 / import）
    ├── cantools\
    ├── python-can\
    └── autoas-as\
```

---

## Submodule 專案清單

| Submodule 路徑 | 上游專案 | 負責角色 |
| :--- | :--- | :--- |
| `submodules/cantools` | https://github.com/cantools/cantools | 建立與解析 `.dbc`（Nodes / Signals / Bits / Cycle Rate） |
| `submodules/python-can` | https://github.com/hardbyte/python-can | CAN 匯流排收發與免硬體虛擬通道 |
| `submodules/autoas-as` | https://github.com/autoas/as | Classic AUTOSAR 4.4 BSW（預先導入，待後續整合） |

---

## 環境建置（PowerShell）

```powershell
# 1. 拉齊所有 Submodule
cd C:\AUTOSAR-open
git submodule update --init --recursive

# 2. 在根目錄建立 .venv 並以 Editable 模式安裝 Python Submodules
python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install --upgrade pip
pip install -e .\submodules\python-can
pip install -e .\submodules\cantools
pip install matplotlib
```

---

## 範例（`example/`）

`example/` 提供從零建立 `.dbc` 資料庫到即時虛擬 CAN 模擬的完整入門範例，涵蓋節點與訊號定義、即時波形視覺化、物理熱力學連動模型以及帶標頭的 CSV 紀錄輸出。使用者只需透過 `python example/build_dbc.py` 產生資料庫，再執行 `python example/sim_live.py my_vehicle.dbc`（亦可直接代入其他任意 `.dbc` 檔）即可操作互動滑桿並觀察即時 CAN Trace 與曲線變化。詳細的訊號規格、Bit Layout 與物理模型說明請參考 [example/README.md](example/README.md) 或 [example/README.zh-TW.md](example/README.zh-TW.md)。

---

## To-do List

- [ ] 整合 `submodules/autoas-as`（Classic AUTOSAR BSW 編譯、`CanBusSimulator` 與 `asone` 串接）
- [ ] 支援實體 CAN 硬體介面（Vector / PEAK / SocketCAN）
- [ ] 擴充多報文（Multi-Message）同時模擬與 UDS 診斷互動範例
- [ ] 評估導入圖形化 CAN 模擬工具（例如 `COVESA/CANdevStudio`）

---

## 日常 Git 與 Submodule 維護

```powershell
git status
git submodule status
git submodule update --remote --merge
```
