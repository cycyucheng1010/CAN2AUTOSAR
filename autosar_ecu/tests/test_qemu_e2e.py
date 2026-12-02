"""Automated End-to-End Integration Test for QEMU Classic AUTOSAR AMSC_Cluster ECU.

Boots `autosar_ecu/build/amsc_cluster_qemu.elf` in `qemu-system-arm -M versatilepb`,
streams E2E Profile 11 CAN frames derived from `example/my_vehicle.dbc`, and verifies:
  1. Normal telemetry loop + E2E Profile 11 CRC/Counter/Nibble verification on 0x200
  2. Overheat lamp escalation (WARNING >= 100 C, CRITICAL >= 108 C) and hysteresis recovery
  3. E2E Profile 11 CRC corruption rejection -> deterministic DEGRADED_SAFE fail-safe
  4. Recovery back to NORMAL on valid E2E frames
  5. Bus silence timeout (>150 ms) -> DEGRADED_SAFE fail-safe and recovery
  6. ISO-TP / UDS diagnostics on 0x7E0/0x7E8: 0x10, 0x3E, multi-frame 0x22 0xF190 (VIN),
     0x22 0x0100 (live telemetry), and 0x22 0x0101 (Rx/Timeout counters)
"""

from __future__ import annotations

import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import cantools

ECU_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = ECU_ROOT.parent
EXAMPLE_DIR = REPO_ROOT / "example"
DBC_PATH = EXAMPLE_DIR / "my_vehicle.dbc"
ELF_PATH = ECU_ROOT / "build" / "amsc_cluster_qemu.elf"

sys.path.insert(0, str(EXAMPLE_DIR))
sys.path.insert(0, str(ECU_ROOT / "scripts"))

from sim_modules import detect_e2e_p11_binding, load_dbc_context  # type: ignore[import-not-found]
from qemu_can import QemuCanClient, verify_e2e_p11_nibble  # noqa: E402
from uds_tester import decode_did_response, isotp_request  # noqa: E402


def find_free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def encode_engine_frame(
    db: cantools.database.Database,
    e2e,
    rpm: float,
    temp_c: float,
    eng_state: int = 2,
    fan_req: int = 0,
    corrupt_crc: bool = False,
) -> bytes:
    msg = db.get_message_by_name("AMSC_EngineData")
    raw = bytearray(
        msg.encode(
            {
                "EngineRPM": rpm,
                "CoolantTemp": temp_c,
                "EngineState": eng_state,
                "CoolingFanReq": fan_req,
                "EngineData_CRC": 0,
                "EngineData_Counter": 0,
                "EngineData_DataIDNibble": 0,
            }
        )
    )
    raw, _, _ = e2e.protect(raw)
    if corrupt_crc:
        raw[6] ^= 0xFF
    return bytes(raw)


def pump_and_wait_cluster_status(
    client: QemuCanClient,
    db: cantools.database.Database,
    e2e,
    *,
    send_frames: bool,
    rpm: float = 2000.0,
    temp_c: float = 85.0,
    corrupt_crc: bool = False,
    expected_mode: int | None = None,
    expected_lamp: int | None = None,
    timeout_s: float = 2.0,
    min_valid_rx: int = 2,
) -> tuple[dict, list[int]]:
    """Pump 0x100 every 50 ms (if send_frames=True) until 0x200 matches expected state."""
    client.flush_rx()
    deadline = time.monotonic() + timeout_s
    next_tx = time.monotonic()
    counters: list[int] = []
    matched = 0
    last_decoded: dict = {}

    while time.monotonic() < deadline:
        now = time.monotonic()
        if send_frames and now >= next_tx:
            payload = encode_engine_frame(db, e2e, rpm=rpm, temp_c=temp_c, corrupt_crc=corrupt_crc)
            client.send(0x100, payload)
            next_tx = now + 0.05

        frame = client.recv(timeout=0.02)
        if frame is None or frame.can_id != 0x200:
            continue
        assert len(frame.data) == 8, f"Unexpected 0x200 DLC: {len(frame.data)}"

        ok, rx_crc, exp_crc, cnt = verify_e2e_p11_nibble(frame.data, data_id=0x0200)
        assert ok, f"0x200 E2E P11 check failed! rx_crc={rx_crc:#x}, expected={exp_crc:#x}, cnt={cnt}"
        counters.append(cnt)

        decoded = db.decode_message(0x200, frame.data, decode_choices=False)
        last_decoded = decoded
        mode = int(decoded["ClusterMode"])
        lamp = int(decoded["OverheatWarnLamp"])

        mode_ok = expected_mode is None or mode == expected_mode
        lamp_ok = expected_lamp is None or lamp == expected_lamp
        if mode_ok and lamp_ok:
            matched += 1
            if matched >= min_valid_rx:
                return decoded, counters

    raise AssertionError(
        f"Condition not met within {timeout_s}s: expected mode={expected_mode}, lamp={expected_lamp}; "
        f"last_decoded={last_decoded}, rx_count={len(counters)}"
    )


def run_tests() -> None:
    assert ELF_PATH.is_file(), f"ELF not built: {ELF_PATH}"
    assert DBC_PATH.is_file(), f"DBC not found: {DBC_PATH}"

    ctx = load_dbc_context(DBC_PATH)
    e2e = detect_e2e_p11_binding(ctx)
    assert e2e is not None, "E2E Profile 11 signals not detected in DBC"
    db = ctx.db

    port = find_free_tcp_port()
    qemu_cmd = [
        "qemu-system-arm",
        "-M",
        "versatilepb",
        "-m",
        "128M",
        "-nographic",
        "-monitor",
        "none",
        "-audio",
        "none",
        "-kernel",
        str(ELF_PATH),
        "-serial",
        "stdio",
        "-serial",
        f"tcp:127.0.0.1:{port},server,nowait",
    ]
    print(f"[TEST] Starting QEMU on TCP CAN port {port}...")
    proc = subprocess.Popen(
        qemu_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    try:
        time.sleep(0.35)
        with QemuCanClient(host="127.0.0.1", port=port, connect_timeout=5.0) as client:
            # 1. Normal telemetry + E2E P11 alive counter progression
            print("[TEST 1/6] Normal telemetry (RPM=2400, Temp=85 C) & E2E P11 check...")
            dec, cnts = pump_and_wait_cluster_status(
                client, db, e2e, send_frames=True, rpm=2400.0, temp_c=85.0,
                expected_mode=1, expected_lamp=0, min_valid_rx=3
            )
            assert int(dec["AmbientTempExt"]) == 25, f"Unexpected AmbientTempExt: {dec}"
            assert len(set(cnts)) >= 2, f"Expected advancing E2E Alive Counter, got {cnts}"
            print(f"          PASS: Mode=NORMAL, Lamp=OFF, Ambient=25C, Counters={cnts}")

            # 2. Overheat escalation (WARNING -> CRITICAL -> hysteresis OFF)
            print("[TEST 2/6] Overheat warning (102 C) -> critical (110 C) -> recovery (90 C)...")
            pump_and_wait_cluster_status(
                client, db, e2e, send_frames=True, rpm=5500.0, temp_c=102.0,
                expected_mode=1, expected_lamp=1, min_valid_rx=2
            )
            print("          PASS: 102 C -> OverheatWarnLamp=WARNING")

            pump_and_wait_cluster_status(
                client, db, e2e, send_frames=True, rpm=6500.0, temp_c=110.0,
                expected_mode=1, expected_lamp=2, min_valid_rx=2
            )
            print("          PASS: 110 C -> OverheatWarnLamp=CRITICAL")

            pump_and_wait_cluster_status(
                client, db, e2e, send_frames=True, rpm=1500.0, temp_c=90.0,
                expected_mode=1, expected_lamp=0, min_valid_rx=2
            )
            print("          PASS:  90 C -> OverheatWarnLamp=OFF")

            # 3. E2E P11 CRC corruption -> DEGRADED_SAFE
            print("[TEST 3/6] E2E P11 bad CRC injection -> DEGRADED_SAFE fail-safe...")
            pump_and_wait_cluster_status(
                client, db, e2e, send_frames=True, rpm=2000.0, temp_c=85.0,
                corrupt_crc=True, expected_mode=2, expected_lamp=3, min_valid_rx=2
            )
            print("          PASS: Bad E2E CRC rejected -> Mode=DEGRADED_SAFE, Lamp=SNA")

            # 4. Recovery on valid E2E frames
            print("[TEST 4/6] Recovery on valid E2E P11 frames...")
            pump_and_wait_cluster_status(
                client, db, e2e, send_frames=True, rpm=1800.0, temp_c=82.0,
                expected_mode=1, expected_lamp=0, min_valid_rx=2
            )
            print("          PASS: Recovered -> Mode=NORMAL, Lamp=OFF")

            # 5. Bus silence timeout (>150 ms) -> DEGRADED_SAFE -> Recovery
            print("[TEST 5/6] Bus silence timeout (>150 ms) -> DEGRADED_SAFE & recovery...")
            pump_and_wait_cluster_status(
                client, db, e2e, send_frames=False,
                expected_mode=2, expected_lamp=3, min_valid_rx=2
            )
            print("          PASS: Silence timeout -> Mode=DEGRADED_SAFE, Lamp=SNA")

            pump_and_wait_cluster_status(
                client, db, e2e, send_frames=True, rpm=3200.0, temp_c=88.0,
                expected_mode=1, expected_lamp=0, min_valid_rx=2
            )
            print("          PASS: Resumed 3200 RPM / 88 C -> Mode=NORMAL")

            # 6. UDS ISO-TP Diagnostics (0x7E0 / 0x7E8)
            print("[TEST 6/6] UDS ISO-TP diagnostics (0x10, 0x3E, 0x22 multi-frame & live DIDs)...")
            # Keep 0x100 fresh right before UDS calls
            client.send(0x100, encode_engine_frame(db, e2e, rpm=3200.0, temp_c=88.0))

            resp_10 = isotp_request(client, bytes([0x10, 0x03]))
            assert resp_10[:2] == bytes([0x50, 0x03]), f"Bad 0x10 response: {resp_10.hex()}"
            print(f"          PASS: UDS 0x10 03 -> {resp_10.hex(' ').upper()}")

            client.send(0x100, encode_engine_frame(db, e2e, rpm=3200.0, temp_c=88.0))
            resp_3e = isotp_request(client, bytes([0x3E, 0x00]))
            assert resp_3e == bytes([0x7E, 0x00]), f"Bad 0x3E response: {resp_3e.hex()}"
            print(f"          PASS: UDS 0x3E 00 -> {resp_3e.hex(' ').upper()}")

            client.send(0x100, encode_engine_frame(db, e2e, rpm=3200.0, temp_c=88.0))
            resp_vin = isotp_request(client, bytes([0x22, 0xF1, 0x90]))
            assert resp_vin[:3] == bytes([0x62, 0xF1, 0x90]), f"Bad VIN response: {resp_vin.hex()}"
            vin = resp_vin[3:].decode("ascii")
            assert vin == "CAN2AUTOSARQEMU01", f"Unexpected VIN: {vin!r}"
            print(f"          PASS: UDS 0x22 F190 (multi-frame ISO-TP) -> {decode_did_response(0xF190, resp_vin)}")

            client.send(0x100, encode_engine_frame(db, e2e, rpm=3200.0, temp_c=88.0))
            resp_tel = isotp_request(client, bytes([0x22, 0x01, 0x00]))
            assert resp_tel[:3] == bytes([0x62, 0x01, 0x00]) and len(resp_tel) == 11
            rpm_raw = struct.unpack(">H", resp_tel[3:5])[0]
            temp_c = resp_tel[5] - 40
            lamp = resp_tel[8]
            mode = resp_tel[9]
            assert rpm_raw == int(3200.0 * 4), f"DID 0x0100 RPM mismatch: {rpm_raw * 0.25}"
            assert temp_c == 88, f"DID 0x0100 Temp mismatch: {temp_c}"
            assert lamp == 0 and mode == 1, f"DID 0x0100 Lamp/Mode mismatch: {lamp}/{mode}"
            print(f"          PASS: UDS 0x22 0100 -> {decode_did_response(0x0100, resp_tel)}")

            resp_cnt = isotp_request(client, bytes([0x22, 0x01, 0x01]))
            assert resp_cnt[:3] == bytes([0x62, 0x01, 0x01]) and len(resp_cnt) == 11
            valid_rx, tout_cnt = struct.unpack(">II", resp_cnt[3:11])
            assert valid_rx >= 10, f"Expected valid_rx >= 10, got {valid_rx}"
            assert tout_cnt >= 2, f"Expected timeout_cnt >= 2, got {tout_cnt}"
            print(f"          PASS: UDS 0x22 0101 -> {decode_did_response(0x0101, resp_cnt)}")

        print("\n[ALL PASS] QEMU Classic AUTOSAR AMSC_Cluster End-to-End Verification Succeeded!")
    finally:
        proc.terminate()
        try:
            out, _ = proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
        print("\n--- QEMU ECU UART0 Console Log ---")
        print(out.strip())


if __name__ == "__main__":
    run_tests()
