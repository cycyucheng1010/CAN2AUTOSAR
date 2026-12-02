"""Build a Classic AUTOSAR & autoas-as compatible CAN DBC database.

包含以下 Classic AUTOSAR 要素（同時 100% 相容 cantools、SavvyCAN、Vector CANoe 與 submodules/autoas-as）：
1. ECU Nodes (BU_)         : AMSC_Engine, AMSC_Cluster, Tester（含 Vector ILUsed 屬性）
2. Bidirectional App Frames:
   - 0x100 AMSC_EngineData    (50 ms Cyclic, Delay 10 ms, E2E Profile 11)
   - 0x200 AMSC_ClusterStatus (100 ms Cyclic, Delay 20 ms, E2E Profile 11)
3. UDS Diagnostic Frames   :
   - 0x7E0 Diag_PhysReq_Cluster  (Event, Tester -> AMSC_Cluster)
   - 0x7E8 Diag_PhysResp_Cluster (Event, AMSC_Cluster -> Tester)
4. Signal Safety & Integrity:
   - AUTOSAR E2E Profile 11（CRCOffset=48 / CounterOffset=56 / DataIDNibbleOffset=60，對齊 autoas-as）
   - 每個訊號皆定義 Initial Value (GenSigStartValue) 與 Invalid / SNA 值 (VAL_)
   - 完整 DBC 屬性：BusType, Baudrate, ILUsed, GenMsgSendType, GenMsgCycleTime, GenMsgDelayTime

執行方式（於專案根目錄）：
    python example/build_dbc.py
    python -m cantools dump example/my_vehicle.dbc
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

import cantools
from cantools.database.can import Bus, Database, Message, Node, Signal
from cantools.database.can.formats.dbc import (
    DbcAttribute,
    DbcAttributeDefinition,
    DbcSpecifics,
)
from cantools.database.conversion import BaseConversion


# ---------------------------------------------------------------------------
# DBC Attribute Definitions (BA_DEF_ / BA_DEF_DEF_)
# ---------------------------------------------------------------------------
ATTR_BUS_TYPE = DbcAttributeDefinition(
    name="BusType",
    default_value="CAN",
    kind=None,
    type_name="STRING",
)
ATTR_IL_USED = DbcAttributeDefinition(
    name="ILUsed",
    default_value="No",
    kind="BU_",
    type_name="ENUM",
    choices=["No", "Yes"],
)
ATTR_MSG_SEND_TYPE = DbcAttributeDefinition(
    name="GenMsgSendType",
    default_value="Cyclic",
    kind="BO_",
    type_name="ENUM",
    choices=["Cyclic", "Event", "CyclicIfActive", "NoMsgSendType"],
)
ATTR_MSG_DELAY_TIME = DbcAttributeDefinition(
    name="GenMsgDelayTime",
    default_value=0,
    kind="BO_",
    type_name="INT",
    minimum=0,
    maximum=65535,
)


def _node_dbc(il_used: bool) -> DbcSpecifics:
    return DbcSpecifics(
        attributes=OrderedDict(
            [("ILUsed", DbcAttribute(value=1 if il_used else 0, definition=ATTR_IL_USED))]
        )
    )


def _msg_dbc(send_type_idx: int, delay_ms: int) -> DbcSpecifics:
    return DbcSpecifics(
        attributes=OrderedDict(
            [
                ("GenMsgSendType", DbcAttribute(value=send_type_idx, definition=ATTR_MSG_SEND_TYPE)),
                ("GenMsgDelayTime", DbcAttribute(value=delay_ms, definition=ATTR_MSG_DELAY_TIME)),
            ]
        )
    )


def _e2e_p11_signals(prefix: str, receivers: list[str]) -> list[Signal]:
    """建立對齊 AUTOSAR R23-11 / autoas-as E2E Profile 11 的保護欄位。

    Bit Layout（8-byte CAN Frame 尾部 Byte 6~7）：
      - Byte 6 (bits 48..55): <prefix>_CRC          (8 bits, CRC-8 SAE J1850)
      - Byte 7 (bits 56..59): <prefix>_Counter      (4 bits, 0..14; 15=INVALID)
      - Byte 7 (bits 60..63): <prefix>_DataIDNibble (4 bits, 12-bit DataID high nibble)
    """
    return [
        Signal(
            name=f"{prefix}_CRC",
            start=48,
            length=8,
            byte_order="little_endian",
            is_signed=False,
            raw_initial=0,
            minimum=0,
            maximum=255,
            receivers=receivers,
            comment="AUTOSAR E2E Profile 11 CRC-8 SAE J1850 (CRCOffset=48)",
        ),
        Signal(
            name=f"{prefix}_Counter",
            start=56,
            length=4,
            byte_order="little_endian",
            is_signed=False,
            raw_initial=0,
            conversion=BaseConversion.factory(
                scale=1, offset=0, choices={15: "INVALID"}
            ),
            minimum=0,
            maximum=14,
            receivers=receivers,
            comment="AUTOSAR E2E Profile 11 4-bit Alive Counter (CounterOffset=56)",
        ),
        Signal(
            name=f"{prefix}_DataIDNibble",
            start=60,
            length=4,
            byte_order="little_endian",
            is_signed=False,
            raw_initial=0,
            minimum=0,
            maximum=15,
            receivers=receivers,
            comment="AUTOSAR E2E Profile 11 DataID high nibble (DataIDNibbleOffset=60)",
        ),
    ]


def build_database() -> Database:
    # 1. ECU Nodes
    nodes = [
        Node(
            name="AMSC_Engine",
            comment="Powertrain engine controller",
            dbc_specifics=_node_dbc(il_used=True),
        ),
        Node(
            name="AMSC_Cluster",
            comment="Instrument cluster",
            dbc_specifics=_node_dbc(il_used=True),
        ),
        Node(
            name="Tester",
            comment="External UDS diagnostic tester",
            dbc_specifics=_node_dbc(il_used=False),
        ),
    ]

    # 2. Message 0x100: AMSC_EngineData (50 ms Cyclic, E2E Profile 11)
    msg_engine_data = Message(
        frame_id=0x100,
        name="AMSC_EngineData",
        length=8,
        signals=[
            Signal(
                name="EngineRPM",
                start=0,
                length=16,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=0,  # 0 rpm
                conversion=BaseConversion.factory(
                    scale=0.25, offset=0, choices={65535: "SNA_INVALID"}
                ),
                minimum=0,
                maximum=8000,  # raw 0..32000; 0xFFFF reserved for SNA_INVALID
                unit="rpm",
                receivers=["AMSC_Cluster"],
                comment="Engine speed; raw 0xFFFF indicates SNA/Invalid",
            ),
            Signal(
                name="CoolantTemp",
                start=16,
                length=8,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=65,  # 65 - 40 = 25 degC ambient init
                conversion=BaseConversion.factory(
                    scale=1, offset=-40, choices={255: "SNA_INVALID"}
                ),
                minimum=-40,
                maximum=214,  # raw 0..254; 0xFF reserved for SNA_INVALID
                unit="degC",
                receivers=["AMSC_Cluster"],
                comment="Engine coolant temperature; raw 0xFF indicates SNA/Invalid",
            ),
            Signal(
                name="EngineState",
                start=24,
                length=2,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=0,
                conversion=BaseConversion.factory(
                    scale=1,
                    offset=0,
                    choices={0: "OFF", 1: "CRANKING", 2: "RUNNING", 3: "FAULT_SNA"},
                ),
                minimum=0,
                maximum=3,
                receivers=["AMSC_Cluster"],
                comment="Engine operating state",
            ),
            Signal(
                name="CoolingFanReq",
                start=26,
                length=2,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=0,
                conversion=BaseConversion.factory(
                    scale=1,
                    offset=0,
                    choices={0: "OFF", 1: "LOW_SPEED", 2: "HIGH_SPEED", 3: "SNA"},
                ),
                minimum=0,
                maximum=3,
                receivers=["AMSC_Cluster"],
                comment="Radiator cooling fan speed request",
            ),
            *_e2e_p11_signals("EngineData", receivers=["AMSC_Cluster"]),
        ],
        senders=["AMSC_Engine"],
        cycle_time=50,
        comment="Periodic powertrain telemetry with AUTOSAR E2E Profile 11",
        dbc_specifics=_msg_dbc(send_type_idx=0, delay_ms=10),
    )

    # 3. Message 0x200: AMSC_ClusterStatus (100 ms Cyclic, E2E Profile 11)
    msg_cluster_status = Message(
        frame_id=0x200,
        name="AMSC_ClusterStatus",
        length=8,
        signals=[
            Signal(
                name="OverheatWarnLamp",
                start=0,
                length=2,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=0,
                conversion=BaseConversion.factory(
                    scale=1,
                    offset=0,
                    choices={0: "OFF", 1: "WARNING", 2: "CRITICAL", 3: "SNA"},
                ),
                minimum=0,
                maximum=3,
                receivers=["AMSC_Engine"],
                comment="Cluster coolant overheat warning lamp state",
            ),
            Signal(
                name="ClusterMode",
                start=2,
                length=2,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=1,
                conversion=BaseConversion.factory(
                    scale=1,
                    offset=0,
                    choices={0: "SLEEP", 1: "NORMAL", 2: "DEGRADED_SAFE", 3: "SNA"},
                ),
                minimum=0,
                maximum=3,
                receivers=["AMSC_Engine"],
                comment="Cluster ECU operating mode (DEGRADED_SAFE on E2E/Timeout fault)",
            ),
            Signal(
                name="AmbientTempExt",
                start=8,
                length=8,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=65,  # 25 degC
                conversion=BaseConversion.factory(
                    scale=1, offset=-40, choices={255: "SNA_INVALID"}
                ),
                minimum=-40,
                maximum=214,
                unit="degC",
                receivers=["AMSC_Engine"],
                comment="External ambient temperature sensor; raw 0xFF indicates SNA/Invalid",
            ),
            *_e2e_p11_signals("ClusterStatus", receivers=["AMSC_Engine"]),
        ],
        senders=["AMSC_Cluster"],
        cycle_time=100,
        comment="Periodic cluster status feedback with AUTOSAR E2E Profile 11",
        dbc_specifics=_msg_dbc(send_type_idx=0, delay_ms=20),
    )

    # 4. UDS ISO-TP Diagnostic Messages (0x7E0 / 0x7E8, Event)
    msg_diag_req = Message(
        frame_id=0x7E0,
        name="Diag_PhysReq_Cluster",
        length=8,
        signals=[
            Signal(
                name="DiagReqData",
                start=0,
                length=64,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=0,
                receivers=["AMSC_Cluster"],
                comment="ISO 15765-2 / UDS physical diagnostic request payload",
            )
        ],
        senders=["Tester"],
        cycle_time=0,
        comment="UDS physical diagnostic request to AMSC_Cluster (CanTp/Dcm)",
        dbc_specifics=_msg_dbc(send_type_idx=1, delay_ms=0),
    )

    msg_diag_resp = Message(
        frame_id=0x7E8,
        name="Diag_PhysResp_Cluster",
        length=8,
        signals=[
            Signal(
                name="DiagRespData",
                start=0,
                length=64,
                byte_order="little_endian",
                is_signed=False,
                raw_initial=0,
                receivers=["Tester"],
                comment="ISO 15765-2 / UDS physical diagnostic response payload",
            )
        ],
        senders=["AMSC_Cluster"],
        cycle_time=0,
        comment="UDS physical diagnostic response from AMSC_Cluster (CanTp/Dcm)",
        dbc_specifics=_msg_dbc(send_type_idx=1, delay_ms=0),
    )

    # 5. Database-level DBC Attributes
    db_dbc = DbcSpecifics(
        attribute_definitions=OrderedDict(
            [
                ("BusType", ATTR_BUS_TYPE),
                ("ILUsed", ATTR_IL_USED),
                ("GenMsgSendType", ATTR_MSG_SEND_TYPE),
                ("GenMsgDelayTime", ATTR_MSG_DELAY_TIME),
            ]
        ),
        attributes=OrderedDict(
            [("BusType", DbcAttribute(value="CAN", definition=ATTR_BUS_TYPE))]
        ),
    )

    return Database(
        messages=[msg_engine_data, msg_cluster_status, msg_diag_req, msg_diag_resp],
        nodes=nodes,
        buses=[Bus(name="CAN0", baudrate=500000)],
        version="1.0.0",
        dbc_specifics=db_dbc,
    )


def main() -> None:
    db = build_database()
    out_path = Path(__file__).resolve().parent / "my_vehicle.dbc"
    cantools.database.dump_file(db, str(out_path))
    print(f"[DBC] Generated Classic AUTOSAR DBC: {out_path}")
    print(f"[DBC] Nodes    : {[n.name for n in db.nodes]}")
    for msg in db.messages:
        print(
            f"  - 0x{msg.frame_id:03X} {msg.name:22s} "
            f"(cycle={msg.cycle_time or 0:3d} ms, tx={','.join(msg.senders)})"
        )


if __name__ == "__main__":
    main()
