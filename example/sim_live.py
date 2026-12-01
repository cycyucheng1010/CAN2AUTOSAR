"""Generic DBC-Driven Live CAN Simulation + Interactive Panel + Real-Time Plotter.

完全由 DBC 動態驅動（不寫死 Message / Signal / Node 名稱），
直接呼叫 submodules/python-can 與 submodules/cantools 實現：
- 自動從 DBC 讀取 Message、Nodes (Senders/Receivers)、Signals、位元範圍、單位與發送週期
- 動態產生對應數量的即時波形子圖（Subplots）與互動滑桿（Sliders）
- 動態產生帶標頭的 CSV Log（包含 CAN 原始欄位與所有解碼後的 Signal 欄位）

使用方式：
    python sim_live.py my_vehicle.dbc
"""

from __future__ import annotations

import argparse
import csv
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import can
import cantools
from cantools.database.can import Message, Signal
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from matplotlib.widgets import Button, Slider


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_MAX_POINTS = 200  # 圖表視窗保留最近 200 筆資料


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


def resolve_default_dbc() -> Path:
    """依序尋找 example/my_vehicle.dbc 或根目錄 my_vehicle.dbc。"""
    candidates = [
        SCRIPT_DIR / "my_vehicle.dbc",
        SCRIPT_DIR.parent / "my_vehicle.dbc",
    ]
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


def select_message(db: cantools.database.Database) -> Message:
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

    # 依解析度與範圍決定合適的滑桿步進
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


BUS_INTERFACE = "virtual"
BUS_CHANNEL = "vcan0"


class EngineThermalModel:
    """基於集中參數熱力學微分方程的引擎冷卻水溫物理模型。

    dT/dt = Q_gen(RPM) - Q_amb(T) - Q_rad(T) - Q_fan(T)
      - Q_gen(RPM): 燃燒產熱 + 摩擦損耗（含線性與二次項，RPM=0 時為 0）
      - Q_amb(T)  : 牛頓冷卻定律自然散熱，k_amb * (T - T_amb)
      - Q_rad(T)  : 節溫器（水龜）於 82~92 degC 線性開啟，控制水箱大循環散熱
      - Q_fan(T)  : 電子冷卻風扇遲滯控制（>=96 degC 啟動、<=91 degC 關閉）
    時間尺度經縮放以利即時互動觀察暖機、風扇啟停循環與高轉過熱。
    """

    def __init__(
        self,
        rpm_max: float = 8000.0,
        init_temp: float = 70.0,
        ambient_temp: float = 25.0,
        t_min: float = -40.0,
        t_max: float = 215.0,
    ) -> None:
        self.rpm_max = max(1.0, rpm_max)
        self.temp = init_temp
        self.ambient_temp = ambient_temp
        self.t_min = t_min
        self.t_max = t_max
        self.thermostat_open = 0.0
        self.fan_on = False

    def step(self, rpm: float, dt: float, ambient_temp: float) -> float:
        self.ambient_temp = ambient_temp
        u = max(0.0, rpm) / self.rpm_max

        # 1. 引擎產熱率 (degC/s)：熄火為 0；運轉時隨轉速呈線性 + 二次成長
        q_gen = 0.0 if rpm < 50.0 else (1.6 + 6.5 * u + 14.0 * (u ** 2))

        # 2. 節溫器（水龜）開度：82 degC 開始開啟、92 degC 全開
        self.thermostat_open = max(0.0, min(1.0, (self.temp - 82.0) / (92.0 - 82.0)))

        # 3. 電子風扇遲滯控制（Hysteresis）：>=96 degC 開、<=91 degC 關
        if self.temp >= 96.0:
            self.fan_on = True
        elif self.temp <= 91.0:
            self.fan_on = False

        # 4. 散熱率 (degC/s)：自然散熱 + 水箱散熱 + 風扇強制散熱
        delta_t = self.temp - self.ambient_temp
        k_amb = 0.035
        k_rad = 0.110 * self.thermostat_open
        k_fan = 0.085 if self.fan_on else 0.0
        q_cool = (k_amb + k_rad + k_fan) * delta_t

        # 5. 歐拉積分更新水溫並限制於 DBC 合法範圍
        self.temp += (q_gen - q_cool) * dt
        self.temp = max(self.t_min, min(self.t_max, self.temp))
        return self.temp


def find_signal_name(specs: list[SignalSpec], target_lower: str) -> str | None:
    """以不分大小寫方式搜尋特定 Signal 名稱。"""
    for sp in specs:
        if sp.name.lower() == target_lower:
            return sp.name
    return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generic DBC-driven Live CAN Simulator & Visualizer"
    )
    parser.add_argument(
        "dbc",
        type=Path,
        nargs="?",
        default=resolve_default_dbc(),
        help="DBC 檔案路徑（例如：python sim_live.py my_vehicle.dbc）",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dbc_path: Path = args.dbc
    if not dbc_path.exists():
        raise FileNotFoundError(
            f"找不到 DBC 檔案：{dbc_path}\n使用方式：python sim_live.py <your_file.dbc>"
        )

    # 1. 載入任意 DBC 與第一條含 Signal 的報文（呼叫 submodules/cantools）
    db = cantools.database.load_file(str(dbc_path))
    msg_def = select_message(db)
    specs = [build_signal_spec(sig) for sig in msg_def.signals]

    cycle_ms = float(msg_def.cycle_time or 50)
    cycle_s = max(0.005, cycle_ms / 1000.0)
    senders_str = ",".join(msg_def.senders) if msg_def.senders else "UnknownSender"
    all_receivers = sorted({r for s in msg_def.signals for r in s.receivers})
    receivers_str = ",".join(all_receivers) if all_receivers else "Broadcast"

    csv_path = dbc_path.with_name(f"{msg_def.name}_sim.csv")
    csv_headers = [
        "timestamp_s",
        "channel",
        "can_id",
        "message_name",
        "senders",
        "dlc",
        "raw_hex",
        *[sp.csv_col for sp in specs],
    ]

    print(f"[DBC] Loaded   : {dbc_path}")
    print(
        f"[DBC] Messages : "
        + ", ".join(f"{m.name}(0x{m.frame_id:X})" for m in db.messages if m.signals)
    )
    print(
        f"[SIM] Selected : {msg_def.name} (0x{msg_def.frame_id:03X}, "
        f"DLC={msg_def.length}, cycle={cycle_ms:.1f} ms, {senders_str} -> {receivers_str})"
    )
    print(f"[SIM] Signals  : {', '.join(sp.ylabel for sp in specs)}")

    # 2. 建立 CAN 匯流排（呼叫 submodules/python-can）
    tx_bus = can.Bus(interface=BUS_INTERFACE, channel=BUS_CHANNEL)
    rx_bus = can.Bus(interface=BUS_INTERFACE, channel=BUS_CHANNEL)

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_file = open(csv_path, mode="w", newline="", encoding="utf-8-sig")
    csv_writer = csv.writer(csv_file)
    csv_writer.writerow(csv_headers)

    # 檢查此 DBC 是否同時具備 EngineRPM 與 CoolantTemp，若是則自動啟用熱力學物理模型
    spec_by_name = {sp.name: sp for sp in specs}
    rpm_sig_name = find_signal_name(specs, "enginerpm")
    temp_sig_name = find_signal_name(specs, "coolanttemp")
    thermal_model: EngineThermalModel | None = None
    if rpm_sig_name and temp_sig_name:
        rpm_sp = spec_by_name[rpm_sig_name]
        temp_sp = spec_by_name[temp_sig_name]
        thermal_model = EngineThermalModel(
            rpm_max=rpm_sp.max_val,
            init_temp=70.0,
            ambient_temp=25.0,
            t_min=temp_sp.min_val,
            t_max=temp_sp.max_val,
        )
        print(
            f"[PHYS] Thermal coupling enabled: {rpm_sig_name} -> {temp_sig_name} "
            "(Thermostat 82~92 degC, Fan ON>=96 / OFF<=91 degC)"
        )

    # 3. 動態共享控制狀態與訊號量測緩衝區
    lock = threading.Lock()
    ctrl = {
        "running": True,
        "ambient_temp": 25.0,
        "targets": {sp.name: sp.init_val for sp in specs},
    }
    if rpm_sig_name and thermal_model is not None:
        ctrl["targets"][rpm_sig_name] = min(2000.0, spec_by_name[rpm_sig_name].max_val)

    t_start = time.perf_counter()
    times: deque[float] = deque(maxlen=DEFAULT_MAX_POINTS)
    history: dict[str, deque[float]] = {
        sp.name: deque(maxlen=DEFAULT_MAX_POINTS) for sp in specs
    }
    latest_text = {"trace": "Waiting for CAN frames...", "phys": ""}
    stop_event = threading.Event()

    # 4. 模擬發送執行緒（依 DBC cycle_time 動態編碼所有 Signal）
    def tx_node_loop() -> None:
        curr_vals = dict(ctrl["targets"])
        if temp_sig_name and thermal_model is not None:
            curr_vals[temp_sig_name] = thermal_model.temp
        last_step_t = time.perf_counter()
        next_tick = last_step_t

        while not stop_event.is_set():
            now = time.perf_counter()
            dt = max(0.001, min(0.2, now - last_step_t))
            last_step_t = now
            elapsed = now - t_start

            with lock:
                is_running = ctrl["running"]
                ambient_temp = ctrl["ambient_temp"]
                targets = dict(ctrl["targets"])

            if is_running:
                payload_dict: dict[str, float] = {}
                for sp in specs:
                    # CoolantTemp 交由熱力學模型依真實物理計算，不走獨立目標滑桿
                    if thermal_model is not None and sp.name == temp_sig_name:
                        continue

                    desired = targets[sp.name]
                    # 平滑逼近目標值並限制在 DBC 合法範圍內
                    curr_vals[sp.name] += (desired - curr_vals[sp.name]) * 0.25
                    val = max(sp.min_val, min(sp.max_val, curr_vals[sp.name]))
                    payload_dict[sp.name] = val

                # 若啟用引擎熱力學模型，以當前 EngineRPM 與環境溫度積分更新 CoolantTemp
                if thermal_model is not None and rpm_sig_name and temp_sig_name:
                    curr_rpm = payload_dict[rpm_sig_name]
                    new_temp = thermal_model.step(curr_rpm, dt, ambient_temp)
                    curr_vals[temp_sig_name] = new_temp
                    payload_dict[temp_sig_name] = new_temp
                    phys_note = (
                        f" | T_amb={ambient_temp:.0f}C"
                        f" | Therm={thermal_model.thermostat_open * 100:3.0f}%"
                        f" | Fan={'ON' if thermal_model.fan_on else 'OFF'}"
                    )
                    with lock:
                        latest_text["phys"] = phys_note

                raw_payload = msg_def.encode(payload_dict)
                frame = can.Message(
                    arbitration_id=msg_def.frame_id,
                    data=raw_payload,
                    is_extended_id=msg_def.is_extended_frame,
                    timestamp=elapsed,
                    channel=BUS_CHANNEL,
                )
                tx_bus.send(frame)

            next_tick += cycle_s
            sleep_for = next_tick - time.perf_counter()
            if sleep_for > 0:
                stop_event.wait(sleep_for)
            else:
                next_tick = time.perf_counter()

    # 5. 模擬接收執行緒（接收 Raw Frame → DBC 解碼 → 寫入 CSV 與即時顯示）
    def rx_node_loop() -> None:
        rx_count = 0
        while not stop_event.is_set():
            msg = rx_bus.recv(timeout=0.1)
            if msg is None or msg.arbitration_id != msg_def.frame_id:
                continue

            rx_count += 1
            decoded = db.decode_message(
                msg.arbitration_id, msg.data, decode_choices=False
            )
            raw_hex = msg.data.hex(" ").upper()

            row_vals: list[float] = []
            sig_summary_parts: list[str] = []
            for sp in specs:
                val = float(decoded[sp.name])
                row_vals.append(val)
                sig_summary_parts.append(f"{sp.name}={val:.2f}{sp.unit}")

            csv_writer.writerow(
                [
                    f"{msg.timestamp:.6f}",
                    BUS_CHANNEL,
                    f"0x{msg.arbitration_id:03X}",
                    msg_def.name,
                    senders_str,
                    msg.dlc,
                    raw_hex,
                    *[
                        (f"{0.0 if abs(v) < 1e-12 else v:.4f}".rstrip("0").rstrip(".") or "0")
                        for v in row_vals
                    ],
                ]
            )

            with lock:
                phys_note = latest_text["phys"]
                trace_str = (
                    f"t={msg.timestamp:6.2f}s | {msg_def.name}(0x{msg.arbitration_id:03X}) "
                    f"| RAW=[{raw_hex}] | " + " | ".join(sig_summary_parts) + phys_note
                )
                times.append(msg.timestamp)
                for sp, val in zip(specs, row_vals):
                    history[sp.name].append(val)
                latest_text["trace"] = trace_str

            if rx_count % 10 == 0:
                print(f"[TRACE] {trace_str}")

    tx_thread = threading.Thread(target=tx_node_loop, daemon=True)
    rx_thread = threading.Thread(target=rx_node_loop, daemon=True)
    tx_thread.start()
    rx_thread.start()

    # 6. 動態建立 N 個 Signal 子圖 + N 個互動滑桿 Panel
    n_sigs = len(specs)
    panel_bottom = 0.03
    panel_top = min(0.42, 0.07 + 0.06 * n_sigs)
    fig_height = max(6.8, 2.3 * n_sigs + 2.4)

    fig, axes_2d = plt.subplots(
        n_sigs, 1, sharex=True, squeeze=False, figsize=(11, fig_height)
    )
    axes = [axes_2d[i, 0] for i in range(n_sigs)]
    fig.canvas.manager.set_window_title(
        f"AUTOSAR-open | {msg_def.name} (0x{msg_def.frame_id:03X}) | {senders_str} -> {receivers_str}"
    )
    plt.subplots_adjust(
        left=0.11, right=0.96, top=0.91, bottom=panel_top + 0.09, hspace=0.25
    )

    colors = plt.rcParams["axes.prop_cycle"].by_key()["color"]
    lines: dict[str, plt.Line2D] = {}
    for idx, (ax, sp) in enumerate(zip(axes, specs)):
        color = colors[idx % len(colors)]
        (line,) = ax.plot([], [], color=color, linewidth=2, label=sp.ylabel)
        lines[sp.name] = line
        pad = (sp.max_val - sp.min_val) * 0.05 or 1.0
        ax.set_ylabel(sp.ylabel)
        ax.set_ylim(sp.min_val - pad, sp.max_val + pad)
        if thermal_model is not None and sp.name == temp_sig_name:
            ax.axhline(82.0, color="#ff7f0e", linestyle=":", linewidth=1.2, label="Thermostat Open (82C)")
            ax.axhline(96.0, color="#d62728", linestyle="--", linewidth=1.2, label="Fan ON (96C)")
        ax.grid(True, linestyle="--", alpha=0.5)
        ax.legend(loc="upper right")
    axes[-1].set_xlabel("Simulation Time (s)")

    trace_banner = fig.text(
        0.5,
        0.955,
        latest_text["trace"],
        ha="center",
        va="center",
        fontsize=9.0,
        family="monospace",
        bbox={"boxstyle": "round,pad=0.3", "facecolor": "#f0f4f8", "edgecolor": "#999"},
    )

    # 動態產生每個 Signal 的 Slider（右側預留空間顯示數值，不與按鈕重疊）
    sliders: list[Slider] = []
    panel_h = panel_top - panel_bottom
    slot_h = panel_h / max(n_sigs, 1)
    bar_h = min(0.032, slot_h * 0.60)
    for idx, sp in enumerate(specs):
        y_pos = panel_top - (idx + 1) * slot_h + (slot_h - bar_h) / 2
        ax_sl = fig.add_axes([0.17, y_pos, 0.50, bar_h])

        if thermal_model is not None and sp.name == temp_sig_name:
            slider = Slider(
                ax_sl,
                "AmbientTemp",
                -20.0,
                50.0,
                valinit=ctrl["ambient_temp"],
                valstep=1.0,
            )

            def _cb_amb(val: float) -> None:
                with lock:
                    ctrl["ambient_temp"] = float(val)

            slider.on_changed(_cb_amb)
        else:
            slider = Slider(
                ax_sl,
                sp.name,
                sp.min_val,
                sp.max_val,
                valinit=ctrl["targets"][sp.name],
                valstep=sp.step,
            )

            def make_cb(sig_name: str):
                def _cb(val: float) -> None:
                    with lock:
                        ctrl["targets"][sig_name] = float(val)
                return _cb

            slider.on_changed(make_cb(sp.name))
        sliders.append(slider)

    # Start/Pause 按鈕：置於滑桿數值右側獨立欄位，垂直置中並對齊圖表右緣 (right=0.96)
    btn_h = min(0.055, panel_h * 0.65)
    btn_y = panel_bottom + (panel_h - btn_h) / 2
    ax_btn_run = fig.add_axes([0.81, btn_y, 0.15, btn_h])
    btn_run = Button(ax_btn_run, "Pause Sim")

    def on_toggle_run(_event) -> None:
        with lock:
            ctrl["running"] = not ctrl["running"]
            is_running = ctrl["running"]
        btn_run.label.set_text("Pause Sim" if is_running else "Start Sim")

    btn_run.on_clicked(on_toggle_run)

    window_s = max(5.0, cycle_s * DEFAULT_MAX_POINTS)

    def update_plot(_frame_idx: int):
        with lock:
            t_list = list(times)
            snap = {sp.name: list(history[sp.name]) for sp in specs}
            banner_str = latest_text["trace"]

        if t_list:
            for sp in specs:
                lines[sp.name].set_data(t_list, snap[sp.name])
            t_max = t_list[-1]
            t_min = max(0.0, t_max - window_s)
            axes[0].set_xlim(t_min, max(window_s, t_max + cycle_s * 4))
            trace_banner.set_text(banner_str)

        return [*lines.values(), trace_banner]

    def on_close(_event) -> None:
        stop_event.set()

    fig.canvas.mpl_connect("close_event", on_close)

    # 保留參考避免 FuncAnimation 被 GC 回收
    _anim = FuncAnimation(fig, update_plot, interval=50, blit=False, cache_frame_data=False)

    print("[START] Live CAN simulation started! Close the plot window to stop.")
    try:
        plt.show()
    finally:
        stop_event.set()
        tx_thread.join(timeout=1.0)
        rx_thread.join(timeout=1.0)
        csv_file.close()
        tx_bus.shutdown()
        rx_bus.shutdown()
        print(f"[STOP] Simulation stopped. CSV log saved to: {csv_path}")


if __name__ == "__main__":
    main()
