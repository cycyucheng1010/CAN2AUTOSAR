# AUTOSAR-open — 開源 CAN 與 Classic AUTOSAR 多專案整合工作區

本專案透過 **Git Submodule** 整合現有開源車用專案，在不依賴商業軟體（如 Vector CANoe / CANdb++）與實體 CAN 硬體的情況下，提供 **Database 建立（Nodes / Signals） → 即時訊號 Simulation 與 Visualization → Classic AUTOSAR 實作** 的完整操作與程式控制流程。

## 開發原則

- **Root 開發**：所有自行撰寫的程式、DBC 檔、Log 與 Python 虛擬環境（`.venv`）皆放在根目錄管理。
- **Submodules 零修改**：`submodules/` 內的開源專案維持乾淨不更動，純粹作為上游引擎與函式庫呼叫，方便日後透過 Git 同步上游更新。

---

## 目錄結構

```text
C:\AUTOSAR-open\
├── README.md
├── .gitmodules                     # Submodule 設定（cantools / python-can / autoas-as）
├── .venv\                          # 統一建置於根目錄的虛擬環境
├── build_dbc.py                    # 【自行開發】呼叫 cantools 建立 my_vehicle.dbc
├── my_vehicle.dbc                  # 產出的 CAN 資料庫檔
├── sim_live.py                     # 【自行開發】即時 CAN 模擬 + 互動滑桿 Panel + 波形繪圖 + Log 錄製
├── sim.log                         # 模擬產出的標準 candump 格式 CAN Log
├── example\
│   ├── README.md                   # DBC 建立與檢視範例說明（English）
│   └── README.zh-TW.md             # DBC 建立與檢視範例說明（繁體中文）
└── submodules\                     # 【不修改】現有開源專案（純供呼叫 / import）
    ├── cantools\
    ├── python-can\
    └── autoas-as\
```

---

## Submodule 專案清單與分工

| Submodule 路徑 | 上游專案 | 負責角色（對標商業工具） |
| :--- | :--- | :--- |
| `submodules/cantools` | https://github.com/cantools/cantools | 建立與解析 DBC（Nodes / Signals / Bits / Cycle Rate）、`dump` / `plot` / 產生 C 碼（對標 CANdb++） |
| `submodules/python-can` | https://github.com/hardbyte/python-can | CAN 匯流排收發、免硬體虛擬通道與 Log 錄製（對標 Vector XL Driver） |
| `submodules/autoas-as` | https://github.com/autoas/as | Classic AUTOSAR 4.4 BSW、`CanBusSimulator` 與 `asone` GUI Studio |

*(選配：日後若需要 C++/Qt 積木式桌面模擬介面，亦可再加入 [COVESA/CANdevStudio](https://github.com/COVESA/CANdevStudio) 作為 Submodule。)*

---

## 一、環境建置（PowerShell）

### 1. 取得專案與 Submodules

```powershell
# 若為全新 clone，請加上 --recursive 一併拉齊所有 submodule
git clone --recursive <本專案URL>

# 若已在 C:\AUTOSAR-open 本機目錄，確認 submodule 已初始化
cd C:\AUTOSAR-open
git submodule update --init --recursive
git submodule status
```

### 2. 建立根目錄虛擬環境並以 Editable 模式掛載 Python Submodules

統一安裝到根目錄 `.venv`，確保 `submodules/` 內部保持乾淨：

```powershell
cd C:\AUTOSAR-open
python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install --upgrade pip
pip install -e .\submodules\python-can
pip install -e .\submodules\cantools
pip install matplotlib
```

---

## 二、操作與程式控制 Workflow

> 以下所有指令皆在根目錄 `C:\AUTOSAR-open` 且已啟用 `.\.venv\Scripts\Activate.ps1` 的狀態下執行。

### 步驟 1：建立 Database（`.dbc`）

關於如何定義 Nodes、Signals、Messages 並使用 `cantools` 檢視 Bit Layout，請直接參考範例文件：
- **English**：[example/README.md](example/README.md)
- **繁體中文**：[example/README.zh-TW.md](example/README.zh-TW.md)

快速產生 `my_vehicle.dbc`：

```powershell
python build_dbc.py
```

---

### 步驟 2：啟動即時訊號 Simulation 與 Visualization（`sim_live.py`）

透過 `sim_live.py` 直接呼叫 `submodules/python-can` 與 `submodules/cantools`，在免硬體的虛擬 CAN 匯流排（`vcan0`）上啟動 `ECU_Engine`（50 ms 週期發報）與 `ECU_Cluster`（接收解碼），並開啟即時互動視窗：

```powershell
python sim_live.py
```

#### 視窗操作說明
- **即時波形圖（Graphics）**：上方顯示 `EngineRPM (rpm)`、下方顯示 `CoolantTemp (degC)`，即時呈現經由 DBC 編解碼後的虛擬 CAN 訊號曲線。
- **頂部即時 Trace 條**：顯示時間戳、`CAN ID (0x100)`、實際傳輸的 **8 bytes Raw Hex** 與解碼數值（終端機亦同步定期印出）。
- **互動控制 Panel**：
  - **`Target RPM` / `Base Temp` 滑桿**：即時調整目標轉速與基礎水溫（高轉速會連動拉高水溫）。
  - **`Auto Wave`**：勾選時自動疊加正弦波轉速變化；取消則完全由滑桿手動控制。
  - **`Pause Sim / Start Sim`**：即時暫停或恢復模擬發報。

#### 離線回看歷史波形（呼叫 `cantools plot`）
關閉模擬視窗後，系統會自動將整段通訊錄製為標準 `candump` 格式的 `sim.log`，隨時可用 `submodules/cantools` 內建繪圖指令回看與縮放：

```powershell
# 上下雙子圖
Get-Content .\sim.log | python -m cantools plot .\my_vehicle.dbc EngineRPM - CoolantTemp

# 同圖左右雙 Y 軸
Get-Content .\sim.log | python -m cantools plot .\my_vehicle.dbc --auto-color-ylabels EngineRPM , CoolantTemp
```

---

### 步驟 3（進階）：串接 Classic AUTOSAR（`submodules/autoas-as`）

若要進一步操作 Classic AUTOSAR 4.4 通訊與診斷堆疊（`Can → CanIf → PduR → Com / CanTp → Dcm`）：

1. **準備編譯工具（Windows）**：安裝 MSYS2（MinGW64 GCC）以及 `pip install scons==4.5.2 pyqt5 pyserial pybind11`。
2. **編譯虛擬匯流排與範例節點**（維持原始碼不更動）：
   ```powershell
   scons -C .\submodules\autoas-as --app=CanBusSimulator
   scons -C .\submodules\autoas-as --app=CanApp
   ```
3. **互動操作**：
   - 啟動 `CanBusSimulator.exe 0` 開啟本機 Socket 虛擬 CAN 匯流排，並啟動編譯好的 Classic AUTOSAR 虛擬 ECU。
   - 啟動 `autoas-as` 內建的 **`asone` GUI Studio**：透過 **`UICom`** 即時檢視/修改訊號與繪圖（支援 Lua 腳本），透過 **`UIDcm`** 手動發送 UDS 診斷請求。
   - 自行撰寫的控制腳本與設定檔放置於根目錄，透過 `PYTHONPATH` 或 `sys.path` 呼叫 `AsPy`。

---

## 三、日常 Git 與 Submodule 維護

```powershell
# 確認所有 submodule 保持乾淨未被修改
git status
git submodule status

# 同步上游 submodule 最新版本（按需執行）
git submodule update --remote --merge
```
