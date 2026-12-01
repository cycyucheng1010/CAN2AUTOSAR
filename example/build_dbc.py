import cantools
from cantools.database.can import Database, Message, Node, Signal
from cantools.database.conversion import BaseConversion

# 1. 建立 ECU Nodes（DBC 預設編碼為 cp1252，comment 建議使用英文避免編碼錯誤）
nodes = [
    Node(name="AMSC_Engine", comment="Powertrain engine controller"),
    Node(name="AMSC_Cluster", comment="Instrument cluster"),
]

# 2. 建立 Signals（新版 cantools 透過 BaseConversion.factory 設定 scale / offset）
sig_rpm = Signal(
    name="EngineRPM",
    start=0,
    length=16,                  # 16 bits
    byte_order="little_endian",
    is_signed=False,
    conversion=BaseConversion.factory(scale=0.25, offset=0),  # 物理值 = raw * 0.25
    minimum=0,
    maximum=8000,
    unit="rpm",
    receivers=["AMSC_Cluster"],
)

sig_temp = Signal(
    name="CoolantTemp",
    start=16,
    length=8,                   # 8 bits
    byte_order="little_endian",
    is_signed=False,
    conversion=BaseConversion.factory(scale=1, offset=-40),   # 物理值 = raw - 40
    minimum=-40,
    maximum=215,
    unit="degC",
    receivers=["AMSC_Cluster"],
)

# 3. 把 Signals 裝進 Message（定義 CAN ID、DLC、發送節點、發送週期 cycle_time）
msg_engine = Message(
    frame_id=0x100,
    name="AMSC_EngineData",
    length=8,
    signals=[sig_rpm, sig_temp],
    senders=["AMSC_Engine"],
    cycle_time=50,              # 50 ms 週期
)

# 4. 打包成 Database 並匯出成標準 .dbc 檔
db = Database(messages=[msg_engine], nodes=nodes)
cantools.database.dump_file(db, "my_vehicle.dbc")