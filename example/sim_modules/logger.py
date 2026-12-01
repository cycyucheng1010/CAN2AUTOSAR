"""Multi-format CAN logger outputting CSV (headered), Vector ASC, and Vector BLF."""

from __future__ import annotations

import csv
from pathlib import Path

import can

from .dbc_loader import DbcContext


def _format_num(val: float) -> str:
    if abs(val) < 1e-12:
        return "0"
    return f"{val:.4f}".rstrip("0").rstrip(".") or "0"


class CanDataLogger:
    """同步輸出三種格式的紀錄檔：
    1. <MessageName>_sim.csv : 帶標頭 CSV（含解碼後物理訊號，方便 Excel / pandas 分析）
    2. <MessageName>_sim.asc : Vector ASCII CAN Log（SavvyCAN / CANoe 原生支援）
    3. <MessageName>_sim.blf : Vector Binary Logging Format（SavvyCAN / CANoe 原生支援）
    """

    def __init__(self, ctx: DbcContext, channel_name: str = "vcan0") -> None:
        self._ctx = ctx
        self._channel_name = channel_name
        out_dir = ctx.dbc_path.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        base_stem = f"{ctx.message.name}_sim"

        self.csv_path: Path = out_dir / f"{base_stem}.csv"
        self.asc_path: Path = out_dir / f"{base_stem}.asc"
        self.blf_path: Path = out_dir / f"{base_stem}.blf"

        # 1. CSV Writer (utf-8-sig 方便 Windows Excel 直接開啟)
        self._csv_file = open(self.csv_path, mode="w", newline="", encoding="utf-8-sig")
        self._csv_writer = csv.writer(self._csv_file)
        self._csv_writer.writerow(
            [
                "timestamp_s",
                "channel",
                "can_id",
                "message_name",
                "senders",
                "dlc",
                "raw_hex",
                *[sp.csv_col for sp in ctx.specs],
            ]
        )

        # 2. Vector ASC & BLF Writers（呼叫 submodules/python-can 內建實作）
        self._asc_writer = can.ASCWriter(
            str(self.asc_path), channel=1, timestamps_format="absolute"
        )
        self._blf_writer = can.BLFWriter(str(self.blf_path), channel=1)
        self._closed = False

    def write(
        self,
        msg: can.Message,
        elapsed_s: float,
        raw_hex: str,
        decoded_vals: list[float],
    ) -> None:
        """同步將一筆 CAN Frame 寫入 CSV、ASC 與 BLF。"""
        if self._closed:
            return

        # 寫入 ASC 與 BLF（使用 msg 內的實際 Unix epoch 時間戳以確保工具相容）
        self._asc_writer.on_message_received(msg)
        self._blf_writer.on_message_received(msg)

        # 寫入 CSV（使用相對時間 elapsed_s 與解碼後的物理數值）
        self._csv_writer.writerow(
            [
                f"{elapsed_s:.6f}",
                self._channel_name,
                f"0x{msg.arbitration_id:03X}",
                self._ctx.message.name,
                self._ctx.senders_str,
                msg.dlc,
                raw_hex,
                *[_format_num(v) for v in decoded_vals],
            ]
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._asc_writer.stop()
        self._blf_writer.stop()
        self._csv_file.close()
