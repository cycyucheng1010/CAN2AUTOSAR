"""DBC-driven Live CAN Simulator connected to the QEMU Classic AUTOSAR AMSC_Cluster ECU.

Strictly read-only with respect to `example/`:
- Loads `example/my_vehicle.dbc` and reuses `example/sim_modules` (`dbc_loader`, `physics`, `e2e_p11`).
- Acts as `AMSC_Engine` transmitting 50 ms cyclic E2E P11 `0x100 AMSC_EngineData` to QEMU.
- Receives and decodes 100 ms cyclic E2E P11 `0x200 AMSC_ClusterStatus` emitted by QEMU.
- Logs both TX and RX frames to `autosar_ecu/build/logs/` (.asc / .blf / .csv).
- Supports both interactive Matplotlib GUI and `--headless` CLI operation.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import threading
import time
from collections import deque
from pathlib import Path

import can
import cantools

ECU_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ECU_ROOT.parent
EXAMPLE_DIR = REPO_ROOT / "example"
DEFAULT_DBC = EXAMPLE_DIR / "my_vehicle.dbc"

# Read-only import of example/sim_modules without modifying example/
sys.path.insert(0, str(EXAMPLE_DIR))
from sim_modules import (  # type: ignore[import-not-found]
    create_thermal_model_if_applicable,
    detect_e2e_p11_binding,
    load_dbc_context,
)

from qemu_can import QemuCanClient, verify_e2e_p11_nibble  # noqa: E402

WARN_LAMP_LABELS = {0: "OFF", 1: "WARNING", 2: "CRITICAL", 3: "SNA"}
CLUSTER_MODE_LABELS = {0: "SLEEP", 1: "NORMAL", 2: "DEGRADED_SAFE", 3: "SNA"}


class QemuLiveSim:
    """Bidirectional AMSC_Engine (Python) <-> AMSC_Cluster (QEMU AUTOSAR) runner."""

    def __init__(
        self,
        dbc_path: Path,
        host: str = "127.0.0.1",
        port: int = 9000,
        target_rpm: float = 2000.0,
        ambient_temp: float = 25.0,
        max_points: int = 200,
    ) -> None:
        self.ctx = load_dbc_context(dbc_path)
        self.db: cantools.database.Database = self.ctx.db
        self.tx_msg = self.db.get_message_by_name("AMSC_EngineData")
        self.rx_msg = self.db.get_message_by_name("AMSC_ClusterStatus")
        self.thermal = create_thermal_model_if_applicable(self.ctx)
        self.e2e = detect_e2e_p11_binding(self.ctx)
        self.client = QemuCanClient(host=host, port=port)

        self.lock = threading.Lock()
        self.running = True
        self.inject_bad_crc = False
        self.target_rpm = target_rpm
        self.ambient_temp = ambient_temp

        self.times: deque[float] = deque(maxlen=max_points)
        self.rpm_hist: deque[float] = deque(maxlen=max_points)
        self.temp_hist: deque[float] = deque(maxlen=max_points)
        self.latest_cluster = {
            "OverheatWarnLamp": 0,
            "ClusterMode": 1,
            "AmbientTempExt": 25.0,
            "e2e_ok": True,
            "rx_count": 0,
            "e2e_err": 0,
        }
        self.latest_trace = "Connected to QEMU AMSC_Cluster, waiting for frames..."

        self._stop = threading.Event()
        self._t0_wall = time.time()
        self._t0_mono = time.perf_counter()

        # Setup log files in autosar_ecu/build/logs/
        log_dir = ECU_ROOT / "build" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        self.asc_path = log_dir / "qemu_autosar_sim.asc"
        self.blf_path = log_dir / "qemu_autosar_sim.blf"
        self.csv_path = log_dir / "qemu_autosar_sim.csv"
        self._asc = can.ASCWriter(str(self.asc_path))
        self._blf = can.BLFWriter(str(self.blf_path))
        self._csv_fp = open(self.csv_path, "w", newline="", encoding="utf-8")
        self._csv = csv.writer(self._csv_fp)
        self._csv.writerow(
            [
                "Time_s",
                "Direction",
                "CAN_ID",
                "Raw_Hex",
                "EngineRPM",
                "CoolantTemp_C",
                "OverheatWarnLamp",
                "ClusterMode",
                "E2E_OK",
            ]
        )

        self._tx_thread = threading.Thread(target=self._tx_loop, daemon=True)
        self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True)

    def start(self) -> None:
        self._t0_wall = time.time()
        self._t0_mono = time.perf_counter()
        self._tx_thread.start()
        self._rx_thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._tx_thread.join(timeout=1.0)
        self._rx_thread.join(timeout=1.0)
        self.client.close()
        self._asc.stop()
        self._blf.stop()
        self._csv_fp.close()

    def _log_frame(
        self,
        direction: str,
        can_id: int,
        data: bytes,
        elapsed: float,
        rpm: str = "",
        temp: str = "",
        lamp: str = "",
        mode: str = "",
        e2e_ok: str = "",
    ) -> None:
        msg = can.Message(
            arbitration_id=can_id,
            data=data,
            is_extended_id=False,
            timestamp=self._t0_wall + elapsed,
            is_rx=(direction == "RX"),
            channel=0,
        )
        self._asc.on_message_received(msg)
        self._blf.on_message_received(msg)
        self._csv.writerow(
            [f"{elapsed:.4f}", direction, f"0x{can_id:03X}", data.hex(" ").upper(), rpm, temp, lamp, mode, e2e_ok]
        )

    def _tx_loop(self) -> None:
        curr_rpm = 0.0
        last_t = time.perf_counter()
        next_tick = last_t
        tx_count = 0

        while not self._stop.is_set():
            now = time.perf_counter()
            dt = max(0.001, min(0.2, now - last_t))
            last_t = now
            elapsed = now - self._t0_mono

            with self.lock:
                is_running = self.running
                bad_crc = self.inject_bad_crc
                desired_rpm = self.target_rpm
                amb = self.ambient_temp

            if is_running:
                curr_rpm += (desired_rpm - curr_rpm) * 0.25
                curr_rpm = max(0.0, min(8000.0, curr_rpm))

                if self.thermal is not None:
                    temp_c = self.thermal.model.step(curr_rpm, dt, amb)
                    fan_req = 0 if not self.thermal.model.fan_on else (2 if temp_c >= 105.0 else 1)
                else:
                    temp_c = 85.0
                    fan_req = 0

                eng_state = 0 if curr_rpm < 50.0 else 2
                payload_dict = {
                    "EngineRPM": curr_rpm,
                    "CoolantTemp": temp_c,
                    "EngineState": eng_state,
                    "CoolingFanReq": fan_req,
                    "EngineData_CRC": 0,
                    "EngineData_Counter": 0,
                    "EngineData_DataIDNibble": 0,
                }
                raw = bytearray(self.tx_msg.encode(payload_dict))
                if self.e2e is not None:
                    raw, _, _ = self.e2e.protect(raw)
                if bad_crc:
                    raw[6] ^= 0xFF  # Corrupt CRC byte to trigger AUTOSAR E2E_P11Check failure

                self.client.send(self.tx_msg.frame_id, raw)
                tx_count += 1
                self._log_frame(
                    "TX",
                    self.tx_msg.frame_id,
                    bytes(raw),
                    elapsed,
                    rpm=f"{curr_rpm:.1f}",
                    temp=f"{temp_c:.1f}",
                    e2e_ok=str(not bad_crc),
                )

                with self.lock:
                    self.times.append(elapsed)
                    self.rpm_hist.append(curr_rpm)
                    self.temp_hist.append(temp_c)

            next_tick += 0.05  # 50 ms cycle
            sleep_for = next_tick - time.perf_counter()
            if sleep_for > 0:
                self._stop.wait(sleep_for)
            else:
                next_tick = time.perf_counter()

    def _rx_loop(self) -> None:
        while not self._stop.is_set():
            frame = self.client.recv(timeout=0.1)
            if frame is None:
                continue
            elapsed = max(0.0, time.perf_counter() - self._t0_mono)

            if frame.can_id == self.rx_msg.frame_id and len(frame.data) == 8:
                e2e_ok, rx_crc, exp_crc, cnt = verify_e2e_p11_nibble(frame.data, data_id=0x0200)
                decoded = self.db.decode_message(frame.can_id, frame.data, decode_choices=False)
                lamp = int(decoded["OverheatWarnLamp"])
                mode = int(decoded["ClusterMode"])
                amb = float(decoded["AmbientTempExt"])

                self._log_frame(
                    "RX",
                    frame.can_id,
                    frame.data,
                    elapsed,
                    lamp=WARN_LAMP_LABELS.get(lamp, str(lamp)),
                    mode=CLUSTER_MODE_LABELS.get(mode, str(mode)),
                    e2e_ok=str(e2e_ok),
                )

                with self.lock:
                    self.latest_cluster["OverheatWarnLamp"] = lamp
                    self.latest_cluster["ClusterMode"] = mode
                    self.latest_cluster["AmbientTempExt"] = amb
                    self.latest_cluster["e2e_ok"] = e2e_ok
                    self.latest_cluster["rx_count"] += 1
                    if not e2e_ok:
                        self.latest_cluster["e2e_err"] += 1
                    rx_n = self.latest_cluster["rx_count"]
                    rpm_now = self.rpm_hist[-1] if self.rpm_hist else 0.0
                    temp_now = self.temp_hist[-1] if self.temp_hist else 25.0
                    trace = (
                        f"t={elapsed:6.2f}s | TX 0x100(RPM={rpm_now:6.1f}, Temp={temp_now:5.1f}C) "
                        f"<-> QEMU RX 0x200(Lamp={WARN_LAMP_LABELS.get(lamp)}, "
                        f"Mode={CLUSTER_MODE_LABELS.get(mode)}, Amb={amb:.0f}C, "
                        f"E2E={'OK' if e2e_ok else f'ERR({rx_crc:#x}!={exp_crc:#x})'}, Cnt={cnt:2d})"
                    )
                    self.latest_trace = trace

                if rx_n % 5 == 0 or mode == 2 or lamp > 0 or not e2e_ok:
                    print(f"[QEMU-SIM] {trace}")


def run_gui(sim: QemuLiveSim) -> None:
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation
    from matplotlib.widgets import Button, Slider

    fig, (ax_rpm, ax_temp) = plt.subplots(2, 1, figsize=(10.5, 7.2), sharex=True)
    fig.subplots_adjust(left=0.10, right=0.95, top=0.88, bottom=0.24, hspace=0.28)
    fig.suptitle("CAN2AUTOSAR Live Bridge: Python AMSC_Engine <-> QEMU ARM AMSC_Cluster", fontsize=12)

    (line_rpm,) = ax_rpm.plot([], [], color="#1f77b4", lw=2, label="EngineRPM (TX 0x100)")
    ax_rpm.set_ylabel("EngineRPM (rpm)")
    ax_rpm.set_ylim(-200, 8200)
    ax_rpm.grid(True, alpha=0.3)
    ax_rpm.legend(loc="upper left")

    (line_temp,) = ax_temp.plot([], [], color="#d62728", lw=2, label="CoolantTemp (TX 0x100)")
    ax_temp.axhline(100, color="orange", ls="--", lw=1, label="WARNING (100 C)")
    ax_temp.axhline(108, color="red", ls="--", lw=1, label="CRITICAL (108 C)")
    ax_temp.set_ylabel("CoolantTemp (degC)")
    ax_temp.set_xlabel("Time (s)")
    ax_temp.set_ylim(15, 125)
    ax_temp.grid(True, alpha=0.3)
    ax_temp.legend(loc="upper left")

    status_txt = fig.text(0.5, 0.92, sim.latest_trace, ha="center", fontsize=9, family="monospace")

    ax_slider = fig.add_axes([0.15, 0.13, 0.70, 0.035])
    rpm_slider = Slider(ax_slider, "Target RPM", 0.0, 7500.0, valinit=sim.target_rpm, valstep=100.0)

    def on_rpm(val: float) -> None:
        with sim.lock:
            sim.target_rpm = float(val)

    rpm_slider.on_changed(on_rpm)

    ax_pause = fig.add_axes([0.15, 0.04, 0.22, 0.055])
    btn_pause = Button(ax_pause, "Pause TX (Timeout Test)")

    def on_pause(_event: object) -> None:
        with sim.lock:
            sim.running = not sim.running
            btn_pause.label.set_text("Pause TX (Timeout Test)" if sim.running else "Resume TX")

    btn_pause.on_clicked(on_pause)

    ax_crc = fig.add_axes([0.42, 0.04, 0.25, 0.055])
    btn_crc = Button(ax_crc, "Inject Bad E2E CRC: OFF")

    def on_crc(_event: object) -> None:
        with sim.lock:
            sim.inject_bad_crc = not sim.inject_bad_crc
            btn_crc.label.set_text(
                "Inject Bad E2E CRC: ON" if sim.inject_bad_crc else "Inject Bad E2E CRC: OFF"
            )

    btn_crc.on_clicked(on_crc)

    def update(_frame: int) -> list[object]:
        with sim.lock:
            ts = list(sim.times)
            rpms = list(sim.rpm_hist)
            temps = list(sim.temp_hist)
            trace = sim.latest_trace
        if ts:
            line_rpm.set_data(ts, rpms)
            line_temp.set_data(ts, temps)
            ax_temp.set_xlim(max(0.0, ts[-1] - 12.0), ts[-1] + 0.5)
        status_txt.set_text(trace)
        return [line_rpm, line_temp, status_txt]

    _anim = FuncAnimation(fig, update, interval=100, blit=False, cache_frame_data=False)
    plt.show()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Connect example/my_vehicle.dbc live simulation to QEMU AUTOSAR AMSC_Cluster"
    )
    parser.add_argument("--dbc", type=Path, default=DEFAULT_DBC, help="Path to DBC file (read-only)")
    parser.add_argument("--host", default="127.0.0.1", help="QEMU serial-CAN or Hub host")
    parser.add_argument("--port", type=int, default=9000, help="QEMU serial-CAN (9000) or Hub (9001) port")
    parser.add_argument("--rpm", type=float, default=2500.0, help="Initial target EngineRPM")
    parser.add_argument("--headless", action="store_true", help="Run without Matplotlib GUI window")
    parser.add_argument("--duration", type=float, default=10.0, help="Duration in seconds (headless mode)")
    args = parser.parse_args()

    headless = args.headless or (not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"))
    sim = QemuLiveSim(dbc_path=args.dbc, host=args.host, port=args.port, target_rpm=args.rpm)
    print(f"[QEMU-SIM] Loaded DBC (read-only): {args.dbc}")
    print(f"[QEMU-SIM] Connected to QEMU CAN : {args.host}:{args.port} (mode={'headless' if headless else 'GUI'})")

    sim.start()
    try:
        if headless:
            time.sleep(args.duration)
        else:
            run_gui(sim)
    except KeyboardInterrupt:
        pass
    finally:
        sim.stop()
        print("[QEMU-SIM] Stopped. Logs saved to:")
        print(f"           CSV : {sim.csv_path}")
        print(f"           ASC : {sim.asc_path}")
        print(f"           BLF : {sim.blf_path}")


if __name__ == "__main__":
    main()
