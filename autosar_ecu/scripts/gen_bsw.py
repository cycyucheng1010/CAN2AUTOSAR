"""Generate Classic AUTOSAR BSW C/H files for AMSC_Cluster from example/my_vehicle.dbc.

Strictly read-only with respect to both `example/` and `submodules/autoas-as/`:
1. Reads `example/my_vehicle.dbc` using `cantools`.
2. Emits an `autoas-as` `ascyacc.py`-compatible Com DBC into `autosar_ecu/build/cfg/my_vehicle_com.dbc`
   containing the periodic Com application messages (excluding ISO-TP/UDS frames routed via CanTp/Dcm).
3. Verifies UDS diagnostic frame IDs in `CanIf.json` match `example/my_vehicle.dbc`.
4. Invokes `submodules/autoas-as/tools/generator` to emit:
   - E2E_Cfg.c / E2E_Cfg.h
   - Com_Cfg.c / Com_Cfg.h
   - CanIf_Cfg.c / CanIf_Cfg.h
   - PduR_Cfg.c / PduR_Cfg.h
   - CanTp_Cfg.c / CanTp_Cfg.h
   - Dcm_Cfg.c / Dcm_Cfg.h
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import cantools


ECU_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ECU_ROOT.parent
SOURCE_DBC = REPO_ROOT / "example" / "my_vehicle.dbc"
CONFIG_DIR = ECU_ROOT / "config"
BUILD_CFG_DIR = ECU_ROOT / "build" / "cfg"
GEN_DIR = BUILD_CFG_DIR / "GEN"
AUTOAS_TOOLS = REPO_ROOT / "submodules" / "autoas-as" / "tools"

# Diagnostic messages are handled by CanIf -> CanTp -> PduR -> Dcm (not Com)
DIAG_MESSAGE_NAMES = {"Diag_PhysReq_Cluster", "Diag_PhysResp_Cluster"}


def _format_num(val: float | int | None, default: int = 0) -> str:
    if val is None:
        return str(default)
    if isinstance(val, int) or (isinstance(val, float) and val.is_integer()):
        return str(int(val))
    return f"{val:g}"


def export_autoas_com_dbc(source_dbc: Path, target_dbc: Path) -> cantools.database.Database:
    """Convert source DBC into clean `autoas-as` ascyacc.py-compatible Com DBC."""
    db = cantools.database.load_file(str(source_dbc))

    node_names = [n.name for n in db.nodes]
    com_messages = [m for m in db.messages if m.name not in DIAG_MESSAGE_NAMES]

    lines: list[str] = [
        'VERSION "1.0.0"',
        "",
        "NS_ :",
        "\tNS_DESC_",
        "\tCM_",
        "\tBA_DEF_",
        "\tBA_",
        "\tVAL_",
        "\tBA_DEF_DEF_",
        "",
        "BS_:",
        "",
        f"BU_: {' '.join(node_names)}",
        "",
    ]

    cycle_lines: list[str] = []
    init_lines: list[str] = []

    for msg in com_messages:
        sender = msg.senders[0] if msg.senders else "Vector__XXX"
        lines.append(f"BO_ {msg.frame_id} {msg.name}: {msg.length} {sender}")
        for sig in msg.signals:
            endian = "1" if sig.byte_order == "little_endian" else "0"
            sign = "-" if sig.is_signed else "+"
            scale = _format_num(sig.scale, 1)
            offset = _format_num(sig.offset, 0)
            smin = _format_num(sig.minimum, 0)
            smax = _format_num(sig.maximum, 0)
            unit = sig.unit or ""
            receivers = ",".join(sig.receivers) if sig.receivers else "Vector__XXX"
            lines.append(
                f' SG_ {sig.name} : {sig.start}|{sig.length}@{endian}{sign} '
                f'({scale},{offset}) [{smin}|{smax}] "{unit}"  {receivers}'
            )
            if sig.raw_initial is not None and sig.raw_initial != 0:
                init_lines.append(
                    f'BA_ "GenSigStartValue" SG_ {msg.frame_id} {sig.name} {int(sig.raw_initial)};'
                )
        lines.append("")
        cycle_ms = int(msg.cycle_time) if msg.cycle_time else 0
        cycle_lines.append(f'BA_ "GenMsgCycleTime" BO_ {msg.frame_id} {cycle_ms};')

    lines.extend(
        [
            'BA_DEF_ BO_  "GenMsgCycleTime" INT 0 65535;',
            'BA_DEF_ SG_  "GenSigStartValue" INT 0 65535;',
            'BA_DEF_DEF_  "GenMsgCycleTime" 0;',
            'BA_DEF_DEF_  "GenSigStartValue" 0;',
        ]
    )
    lines.extend(cycle_lines)
    lines.extend(init_lines)
    lines.append("")

    target_dbc.write_text("\n".join(lines), encoding="utf-8")
    return db


def verify_diag_ids(db: cantools.database.Database, canif_json: Path) -> None:
    """Verify UDS request/response IDs in CanIf.json stay in sync with example/my_vehicle.dbc."""
    req_msg = db.get_message_by_name("Diag_PhysReq_Cluster")
    resp_msg = db.get_message_by_name("Diag_PhysResp_Cluster")

    canif = json.loads(canif_json.read_text(encoding="utf-8"))
    net = canif["Networks"][0]
    rx_map = {p["Name"]: int(str(p["Id"]), 0) for p in net.get("RxPdus", [])}
    tx_map = {p["Name"]: int(str(p["Id"]), 0) for p in net.get("TxPdus", [])}

    if rx_map.get("P2P_RX") != req_msg.frame_id:
        raise ValueError(
            f"CanIf P2P_RX (0x{rx_map.get('P2P_RX', 0):X}) != DBC Diag_PhysReq_Cluster (0x{req_msg.frame_id:X})"
        )
    if tx_map.get("P2P_TX") != resp_msg.frame_id:
        raise ValueError(
            f"CanIf P2P_TX (0x{tx_map.get('P2P_TX', 0):X}) != DBC Diag_PhysResp_Cluster (0x{resp_msg.frame_id:X})"
        )


def main() -> None:
    if not SOURCE_DBC.is_file():
        raise FileNotFoundError(f"Source DBC not found: {SOURCE_DBC}")

    BUILD_CFG_DIR.mkdir(parents=True, exist_ok=True)
    GEN_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Stage all JSON configs into build/cfg/
    cfg_names = [
        "E2E.json",
        "Com.json",
        "CanIf.json",
        "PduR.json",
        "CanTp.json",
        "Dcm.json",
    ]
    for name in cfg_names:
        shutil.copy2(CONFIG_DIR / name, BUILD_CFG_DIR / name)

    # 2. Export autoas-as compatible Com DBC derived directly from example/my_vehicle.dbc
    com_dbc_path = BUILD_CFG_DIR / "my_vehicle_com.dbc"
    db = export_autoas_com_dbc(SOURCE_DBC, com_dbc_path)
    verify_diag_ids(db, BUILD_CFG_DIR / "CanIf.json")
    print(f"[GEN] Derived Com DBC from {SOURCE_DBC} -> {com_dbc_path}")

    # 3. Run submodules/autoas-as/tools/generator directly (force regeneration cleanly)
    sys.path.insert(0, str(AUTOAS_TOOLS))
    from generator import Generate  # type: ignore[import-not-found]

    staged_cfgs = [str(BUILD_CFG_DIR / name) for name in cfg_names]
    Generate(staged_cfgs, force=True)

    generated = sorted(p.name for p in GEN_DIR.iterdir() if p.is_file())
    print(f"[GEN] Generated {len(generated)} files in {GEN_DIR}:")
    for fname in generated:
        print(f"      - {fname}")


if __name__ == "__main__":
    main()
