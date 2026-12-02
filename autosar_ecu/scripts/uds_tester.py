"""ISO 15765-2 (ISO-TP) & UDS (ISO 14229) Diagnostic Tester for QEMU AMSC_Cluster ECU.

Communicates over `Diag_PhysReq_Cluster` (0x7E0) / `Diag_PhysResp_Cluster` (0x7E8)
defined in `example/my_vehicle.dbc` using the autoas-as 69-byte QEMU serial-CAN socket.
"""

from __future__ import annotations

import argparse
import struct
import time
from typing import Optional

from qemu_can import QemuCanClient

REQ_CAN_ID = 0x7E0
RESP_CAN_ID = 0x7E8
PADDING_BYTE = 0x55

WARN_LAMP_NAMES = {0: "OFF", 1: "WARNING", 2: "CRITICAL", 3: "SNA"}
CLUSTER_MODE_NAMES = {0: "SLEEP", 1: "NORMAL", 2: "DEGRADED_SAFE", 3: "SNA"}


def _pad8(data: bytes) -> bytes:
    if len(data) >= 8:
        return data[:8]
    return data + bytes([PADDING_BYTE] * (8 - len(data)))


def isotp_request(
    client: QemuCanClient,
    payload: bytes,
    req_id: int = REQ_CAN_ID,
    resp_id: int = RESP_CAN_ID,
    timeout: float = 2.0,
) -> bytes:
    """Send a single-frame UDS request (<= 7 bytes) and reassemble SF or FF/CF response."""
    if len(payload) == 0 or len(payload) > 7:
        raise ValueError("This tester supports single-frame requests of 1..7 bytes")

    sf = _pad8(bytes([len(payload) & 0x0F]) + payload)
    client.send(req_id, sf)

    deadline = time.monotonic() + timeout
    expected_len: Optional[int] = None
    rx_buf = bytearray()
    next_sn = 1

    while time.monotonic() < deadline:
        remaining = max(0.02, deadline - time.monotonic())
        frame = client.recv(timeout=min(0.1, remaining))
        if frame is None or frame.can_id != resp_id or len(frame.data) == 0:
            continue

        pci_type = (frame.data[0] >> 4) & 0x0F
        if pci_type == 0x0:  # Single Frame
            sf_len = frame.data[0] & 0x0F
            return bytes(frame.data[1 : 1 + sf_len])

        if pci_type == 0x1:  # First Frame
            expected_len = ((frame.data[0] & 0x0F) << 8) | frame.data[1]
            rx_buf = bytearray(frame.data[2:])
            next_sn = 1
            # Send Flow Control (CTS, BS=0, STmin=0)
            fc = _pad8(bytes([0x30, 0x00, 0x00]))
            client.send(req_id, fc)
            if len(rx_buf) >= expected_len:
                return bytes(rx_buf[:expected_len])

        elif pci_type == 0x2 and expected_len is not None:  # Consecutive Frame
            sn = frame.data[0] & 0x0F
            if sn != (next_sn & 0x0F):
                raise RuntimeError(f"ISO-TP sequence mismatch: expected {next_sn & 0x0F}, got {sn}")
            next_sn = (next_sn + 1) & 0x0F
            rx_buf.extend(frame.data[1:])
            if len(rx_buf) >= expected_len:
                return bytes(rx_buf[:expected_len])

    raise TimeoutError(f"Timed out waiting for UDS response on 0x{resp_id:03X} for TX {payload.hex(' ').upper()}")


def decode_did_response(did: int, resp: bytes) -> str:
    if len(resp) < 3 or resp[0] != 0x62:
        return f"Unexpected/NRC response: {resp.hex(' ').upper()}"
    data = resp[3:]
    if did == 0x0100 and len(data) >= 8:
        rpm_raw = struct.unpack(">H", data[0:2])[0]
        temp_raw = data[2]
        eng_state = data[3]
        fan_req = data[4]
        lamp = data[5]
        mode = data[6]
        amb_raw = data[7]
        return (
            f"RPM={rpm_raw * 0.25:.2f} rpm, CoolantTemp={temp_raw - 40} degC, "
            f"EngineState={eng_state}, FanReq={fan_req}, "
            f"WarnLamp={WARN_LAMP_NAMES.get(lamp, lamp)}, "
            f"ClusterMode={CLUSTER_MODE_NAMES.get(mode, mode)}, "
            f"Ambient={amb_raw - 40} degC"
        )
    if did == 0x0101 and len(data) >= 8:
        valid_rx, timeout_cnt = struct.unpack(">II", data[0:8])
        return f"ValidRxCount={valid_rx}, TimeoutCount={timeout_cnt}"
    if did == 0xF190:
        return f"VIN='{data.decode('ascii', errors='replace')}'"
    return data.hex(" ").upper()


def main() -> None:
    parser = argparse.ArgumentParser(description="UDS Diagnostic Tester for QEMU AMSC_Cluster ECU")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000, help="QEMU port (9000) or Hub port (9001)")
    parser.add_argument("--session", choices=["default", "extended"], help="Send UDS 0x10 SessionControl")
    parser.add_argument("--tester-present", action="store_true", help="Send UDS 0x3E 00 TesterPresent")
    parser.add_argument("--read-did", type=lambda x: int(x, 0), action="append", help="Read DID (e.g. 0x0100)")
    parser.add_argument("--all", action="store_true", help="Run full UDS diagnostic sweep")
    args = parser.parse_args()

    run_all = args.all or not (args.session or args.tester_present or args.read_did)

    with QemuCanClient(host=args.host, port=args.port) as client:
        if run_all or args.session:
            sub = 0x03 if (args.session == "extended" or run_all) else 0x01
            req = bytes([0x10, sub])
            resp = isotp_request(client, req)
            print(f"[UDS 0x10] TX={req.hex(' ').upper()} -> RX={resp.hex(' ').upper()}")

        if run_all or args.tester_present:
            req = bytes([0x3E, 0x00])
            resp = isotp_request(client, req)
            print(f"[UDS 0x3E] TX={req.hex(' ').upper()} -> RX={resp.hex(' ').upper()}")

        dids = args.read_did if args.read_did else ([0xF190, 0x0100, 0x0101] if run_all else [])
        for did in dids:
            req = struct.pack(">BH", 0x22, did)
            resp = isotp_request(client, req)
            print(
                f"[UDS 0x22 DID=0x{did:04X}] TX={req.hex(' ').upper()} -> "
                f"RX={resp.hex(' ').upper()} | {decode_did_response(did, resp)}"
            )


if __name__ == "__main__":
    main()
