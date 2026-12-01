"""DBC loading and dynamic Signal/Message metadata extraction."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cantools
from cantools.database.can import Database, Message, Signal


@dataclass(frozen=True)
class SignalSpec:
    """從 DBC 動態萃取的單一 Signal 規格。"""

    signal: Signal
    name: str
    unit: str
    min_val: float
    max_val: float
    init_val: float
    step: float
    csv_col: str
    ylabel: str


@dataclass(frozen=True)
class DbcContext:
    """載入 DBC 後整理出的模擬上下文。"""

    dbc_path: Path
    db: Database
    message: Message
    specs: list[SignalSpec]
    cycle_ms: float
    cycle_s: float
    senders_str: str
    receivers_str: str

    def find_signal_name(self, target_lower: str) -> str | None:
        """以不分大小寫方式搜尋特定 Signal 名稱。"""
        for sp in self.specs:
            if sp.name.lower() == target_lower:
                return sp.name
        return None


def resolve_default_dbc(script_dir: Path) -> Path:
    """依序尋找 example/my_vehicle.dbc 或根目錄 my_vehicle.dbc。"""
    candidates = [
        script_dir / "my_vehicle.dbc",
        script_dir.parent / "my_vehicle.dbc",
    ]
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


def select_first_message(db: Database) -> Message:
    """選取 DBC 中第一條包含 Signal 的報文。"""
    valid_msgs = [m for m in db.messages if m.signals]
    if not valid_msgs:
        raise ValueError("DBC 檔案中找不到任何包含 Signal 的報文。")
    return valid_msgs[0]


def build_signal_spec(sig: Signal) -> SignalSpec:
    """從 cantools.Signal 自動計算物理值上下限、初始值、滑桿步進與顯示名稱。"""
    scale = float(sig.conversion.scale)
    offset = float(sig.conversion.offset)
    is_float = bool(sig.conversion.is_float)

    # 依 bit 長度與有號/無號計算理論可編碼範圍，避免編碼溢位
    if sig.is_signed:
        raw_min = -(1 << (sig.length - 1))
        raw_max = (1 << (sig.length - 1)) - 1
    else:
        raw_min = 0
        raw_max = (1 << sig.length) - 1

    bit_min = raw_min * scale + offset
    bit_max = raw_max * scale + offset
    if bit_min > bit_max:
        bit_min, bit_max = bit_max, bit_min

    # 若 DBC 有定義 minimum / maximum，與位元理論範圍取交集
    min_val = max(bit_min, float(sig.minimum)) if sig.minimum is not None else bit_min
    max_val = min(bit_max, float(sig.maximum)) if sig.maximum is not None else bit_max
    if max_val <= min_val:
        min_val, max_val = bit_min, bit_max

    span = max_val - min_val
    if sig.initial is not None and isinstance(sig.initial, (int, float)):
        init_val = max(min_val, min(max_val, float(sig.initial)))
    else:
        init_val = min_val + span * 0.35

    abs_scale = abs(scale) if scale != 0 else 1.0
    if is_float or abs_scale < 1.0:
        step = max(abs_scale, span / 200.0)
        step = round(step / abs_scale) * abs_scale
    else:
        step = max(abs_scale, round((span / 200.0) / abs_scale) * abs_scale)
        step = max(1.0, step)

    unit = (sig.unit or "").strip()
    csv_col = f"{sig.name} ({unit})" if unit else sig.name
    ylabel = f"{sig.name} ({unit})" if unit else sig.name

    return SignalSpec(
        signal=sig,
        name=sig.name,
        unit=unit,
        min_val=min_val,
        max_val=max_val,
        init_val=init_val,
        step=step,
        csv_col=csv_col,
        ylabel=ylabel,
    )


def load_dbc_context(dbc_path: Path) -> DbcContext:
    """載入 DBC 檔案並建立完整 DbcContext。"""
    if not dbc_path.exists():
        raise FileNotFoundError(
            f"找不到 DBC 檔案：{dbc_path}\n使用方式：python sim_live.py <your_file.dbc>"
        )

    db = cantools.database.load_file(str(dbc_path))
    msg_def = select_first_message(db)
    specs = [build_signal_spec(sig) for sig in msg_def.signals]

    cycle_ms = float(msg_def.cycle_time or 50)
    cycle_s = max(0.005, cycle_ms / 1000.0)
    senders_str = ",".join(msg_def.senders) if msg_def.senders else "UnknownSender"
    all_receivers = sorted({r for s in msg_def.signals for r in s.receivers})
    receivers_str = ",".join(all_receivers) if all_receivers else "Broadcast"

    return DbcContext(
        dbc_path=dbc_path,
        db=db,
        message=msg_def,
        specs=specs,
        cycle_ms=cycle_ms,
        cycle_s=cycle_s,
        senders_str=senders_str,
        receivers_str=receivers_str,
    )
