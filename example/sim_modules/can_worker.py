"""CAN bus TX/RX background worker threads and thread-safe simulation state."""

from __future__ import annotations

import threading
import time
from collections import deque

import can

from .dbc_loader import DbcContext
from .logger import CanDataLogger
from .physics import ThermalCoupling


class SimState:
    """跨執行緒共享的控制參數與即時波形資料緩衝區。"""

    def __init__(
        self,
        ctx: DbcContext,
        thermal: ThermalCoupling | None,
        max_points: int = 200,
    ) -> None:
        self.lock = threading.Lock()
        self.running: bool = True
        self.ambient_temp: float = 25.0
        self.targets: dict[str, float] = {sp.name: sp.init_val for sp in ctx.specs}

        if thermal is not None:
            rpm_sp = next(sp for sp in ctx.specs if sp.name == thermal.rpm_signal)
            self.targets[thermal.rpm_signal] = min(2000.0, rpm_sp.max_val)

        self.times: deque[float] = deque(maxlen=max_points)
        self.history: dict[str, deque[float]] = {
            sp.name: deque(maxlen=max_points) for sp in ctx.specs
        }
        self.latest_trace: str = "Waiting for CAN frames..."
        self.latest_phys_note: str = ""


class CanSimWorker:
    """負責啟動與關閉虛擬 CAN 匯流排的發送端（TX）與接收端（RX）執行緒。"""

    def __init__(
        self,
        ctx: DbcContext,
        state: SimState,
        logger: CanDataLogger,
        thermal: ThermalCoupling | None = None,
        interface: str = "virtual",
        channel: str = "vcan0",
    ) -> None:
        self._ctx = ctx
        self._state = state
        self._logger = logger
        self._thermal = thermal
        self._interface = interface
        self._channel = channel

        self._tx_bus = can.Bus(interface=interface, channel=channel)
        self._rx_bus = can.Bus(interface=interface, channel=channel)
        self._stop_event = threading.Event()
        self._t_wall_start = time.time()
        self._t_mono_start = time.perf_counter()

        self._tx_thread = threading.Thread(target=self._tx_loop, daemon=True)
        self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True)

    def start(self) -> None:
        self._t_wall_start = time.time()
        self._t_mono_start = time.perf_counter()
        self._tx_thread.start()
        self._rx_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._tx_thread.join(timeout=1.0)
        self._rx_thread.join(timeout=1.0)
        self._logger.close()
        self._tx_bus.shutdown()
        self._rx_bus.shutdown()

    def _tx_loop(self) -> None:
        ctx = self._ctx
        state = self._state
        thermal = self._thermal

        with state.lock:
            curr_vals = dict(state.targets)
        if thermal is not None:
            curr_vals[thermal.temp_signal] = thermal.model.temp

        last_step_t = time.perf_counter()
        next_tick = last_step_t

        while not self._stop_event.is_set():
            now = time.perf_counter()
            dt = max(0.001, min(0.2, now - last_step_t))
            last_step_t = now
            elapsed = now - self._t_mono_start

            with state.lock:
                is_running = state.running
                ambient_temp = state.ambient_temp
                targets = dict(state.targets)

            if is_running:
                payload_dict: dict[str, float] = {}
                for sp in ctx.specs:
                    if thermal is not None and sp.name == thermal.temp_signal:
                        continue
                    desired = targets[sp.name]
                    curr_vals[sp.name] += (desired - curr_vals[sp.name]) * 0.25
                    val = max(sp.min_val, min(sp.max_val, curr_vals[sp.name]))
                    payload_dict[sp.name] = val

                if thermal is not None:
                    curr_rpm = payload_dict[thermal.rpm_signal]
                    new_temp = thermal.model.step(curr_rpm, dt, ambient_temp)
                    curr_vals[thermal.temp_signal] = new_temp
                    payload_dict[thermal.temp_signal] = new_temp
                    phys_note = thermal.model.status_note()
                    with state.lock:
                        state.latest_phys_note = phys_note

                raw_payload = ctx.message.encode(payload_dict)
                frame = can.Message(
                    arbitration_id=ctx.message.frame_id,
                    data=raw_payload,
                    is_extended_id=ctx.message.is_extended_frame,
                    timestamp=self._t_wall_start + elapsed,
                    channel=self._channel,
                )
                self._tx_bus.send(frame)

            next_tick += ctx.cycle_s
            sleep_for = next_tick - time.perf_counter()
            if sleep_for > 0:
                self._stop_event.wait(sleep_for)
            else:
                next_tick = time.perf_counter()

    def _rx_loop(self) -> None:
        ctx = self._ctx
        state = self._state
        rx_count = 0

        while not self._stop_event.is_set():
            msg = self._rx_bus.recv(timeout=0.1)
            if msg is None or msg.arbitration_id != ctx.message.frame_id:
                continue

            rx_count += 1
            elapsed_s = max(0.0, msg.timestamp - self._t_wall_start)
            decoded = ctx.db.decode_message(
                msg.arbitration_id, msg.data, decode_choices=False
            )
            raw_hex = msg.data.hex(" ").upper()

            row_vals: list[float] = []
            sig_parts: list[str] = []
            for sp in ctx.specs:
                val = float(decoded[sp.name])
                row_vals.append(val)
                sig_parts.append(f"{sp.name}={val:.2f}{sp.unit}")

            self._logger.write(msg, elapsed_s, raw_hex, row_vals)

            with state.lock:
                phys_note = state.latest_phys_note
                trace_str = (
                    f"t={elapsed_s:6.2f}s | {ctx.message.name}(0x{msg.arbitration_id:03X}) "
                    f"| RAW=[{raw_hex}] | " + " | ".join(sig_parts) + phys_note
                )
                state.times.append(elapsed_s)
                for sp, val in zip(ctx.specs, row_vals):
                    state.history[sp.name].append(val)
                state.latest_trace = trace_str

            if rx_count % 10 == 0:
                print(f"[TRACE] {trace_str}")
