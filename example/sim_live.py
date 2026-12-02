"""Entry point for DBC-driven Live CAN Simulation & Multi-Format Logging.

模組化架構（位於 example/sim_modules/）：
- dbc_loader.py : 讀取任意 .dbc 並自動萃取報文與訊號規格
- physics.py    : 引擎冷卻水溫熱力學模型（EngineRPM -> CoolantTemp）
- logger.py     : 同步輸出 .csv（含標頭）、.asc、.blf（可供 SavvyCAN / CANoe 開啟）
- can_worker.py : 虛擬 CAN 匯流排 TX/RX 執行緒與共享狀態
- ui_plotter.py : Matplotlib 即時波形圖與互動控制面板

使用方式：
    python example/sim_live.py my_vehicle.dbc
"""

from __future__ import annotations

import argparse
from pathlib import Path

from sim_modules import (
    CanDataLogger,
    CanSimWorker,
    LiveCanPlotter,
    SimState,
    create_thermal_model_if_applicable,
    detect_e2e_p11_binding,
    load_dbc_context,
    resolve_default_dbc,
)


SCRIPT_DIR = Path(__file__).resolve().parent
BUS_INTERFACE = "virtual"
BUS_CHANNEL = "vcan0"
MAX_POINTS = 200


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Modular DBC-driven Live CAN Simulator & Visualizer"
    )
    parser.add_argument(
        "dbc",
        type=Path,
        nargs="?",
        default=resolve_default_dbc(SCRIPT_DIR),
        help="DBC 檔案路徑（例如：python example/sim_live.py my_vehicle.dbc）",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    # 1. 載入 DBC、物理模型與 AUTOSAR E2E Profile 11 綁定
    ctx = load_dbc_context(args.dbc)
    thermal = create_thermal_model_if_applicable(ctx)
    e2e = detect_e2e_p11_binding(ctx)

    print(f"[DBC] Loaded   : {ctx.dbc_path}")
    print(
        f"[SIM] Selected : {ctx.message.name} (0x{ctx.message.frame_id:03X}, "
        f"DLC={ctx.message.length}, cycle={ctx.cycle_ms:.1f} ms, "
        f"{ctx.senders_str} -> {ctx.receivers_str})"
    )
    print(f"[SIM] Signals  : {', '.join(sp.ylabel for sp in ctx.specs)}")
    if thermal is not None:
        print(
            f"[PHYS] Thermal coupling enabled: {thermal.rpm_signal} -> {thermal.temp_signal} "
            "(Thermostat 82~92 degC, Fan ON>=96 / OFF<=91 degC)"
        )
    if e2e is not None:
        print(
            f"[E2E]  Profile 11 enabled: DataID=0x{e2e.data_id:04X} (NIBBLE), "
            f"CRC@{e2e.crc_offset}, Counter@{e2e.counter_offset}"
        )

    # 2. 初始化多格式 Logger（CSV + ASC + BLF）、共享狀態與 CAN Worker
    logger = CanDataLogger(ctx, channel_name=BUS_CHANNEL)
    state = SimState(ctx, thermal=thermal, max_points=MAX_POINTS)
    worker = CanSimWorker(
        ctx=ctx,
        state=state,
        logger=logger,
        thermal=thermal,
        e2e=e2e,
        interface=BUS_INTERFACE,
        channel=BUS_CHANNEL,
    )

    # 3. 啟動模擬並開啟即時視覺化視窗
    plotter = LiveCanPlotter(
        ctx=ctx,
        state=state,
        thermal=thermal,
        e2e=e2e,
        max_points=MAX_POINTS,
    )

    print("[START] Live CAN simulation started! Close the plot window to stop.")
    worker.start()
    try:
        plotter.show()
    finally:
        worker.stop()
        print("[STOP] Simulation stopped. Logs saved to:")
        print(f"       CSV : {logger.csv_path}")
        print(f"       ASC : {logger.asc_path}")
        print(f"       BLF : {logger.blf_path}")


if __name__ == "__main__":
    main()
