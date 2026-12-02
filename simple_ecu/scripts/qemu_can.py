"""QEMU Serial-CAN TCP transport (autoas-as 69-byte wire format), E2E P11 check, and multi-client hub.

Wire format matches `submodules/autoas-as/tools/libraries/Can/src/qemu_serial_vcan.cpp`:
  - Bytes  0..63 : CAN payload (zero-padded to 64 bytes)
  - Bytes 64..67 : 32-bit CAN ID (big-endian)
  - Byte  68     : DLC (0..64)
"""

from __future__ import annotations

import argparse
import selectors
import socket
import struct
import threading
import time
from dataclasses import dataclass
from queue import Empty, Queue
from typing import Optional

CAN_MAX_DLEN = 64
WIRE_FRAME_SIZE = CAN_MAX_DLEN + 5  # 69 bytes


@dataclass(frozen=True)
class QemuCanFrame:
    can_id: int
    data: bytes
    timestamp: float


def encode_wire_frame(can_id: int, data: bytes | bytearray) -> bytes:
    """Encode a CAN frame into the 69-byte autoas-as QEMU serial-CAN wire format."""
    dlc = len(data)
    if dlc > CAN_MAX_DLEN:
        raise ValueError(f"CAN payload length {dlc} exceeds {CAN_MAX_DLEN}")
    padded = bytes(data) + b"\x00" * (CAN_MAX_DLEN - dlc)
    return padded + struct.pack(">IB", can_id & 0xFFFFFFFF, dlc)


def decode_wire_frame(raw: bytes) -> QemuCanFrame:
    """Decode a 69-byte wire buffer into a QemuCanFrame."""
    if len(raw) != WIRE_FRAME_SIZE:
        raise ValueError(f"Expected {WIRE_FRAME_SIZE} bytes, got {len(raw)}")
    can_id, dlc = struct.unpack(">IB", raw[CAN_MAX_DLEN:])
    if dlc > CAN_MAX_DLEN:
        dlc = CAN_MAX_DLEN
    return QemuCanFrame(can_id=can_id, data=bytes(raw[:dlc]), timestamp=time.time())


def crc8_sae_j1850(data: bytes | bytearray, start_value: int = 0xFF, is_first_call: bool = True) -> int:
    """AUTOSAR SWS_Crc Crc_CalculateCRC8 (SAE J1850: poly=0x1D, init=0xFF, xorout=0xFF)."""
    crc = 0xFF if is_first_call else (start_value ^ 0xFF)
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x1D) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc ^ 0xFF


def verify_e2e_p11_nibble(
    payload: bytes | bytearray,
    data_id: int,
    crc_offset: int = 48,
    counter_offset: int = 56,
    nibble_offset: int = 60,
) -> tuple[bool, int, int, int]:
    """Verify AUTOSAR E2E Profile 11 (NIBBLE mode) matching autoas-as E2E_P11Check.

    Returns (is_valid, rx_crc, expected_crc, counter).
    """
    data = bytes(payload)
    crc_byte = crc_offset >> 3
    cnt_byte = counter_offset >> 3
    cnt_shift = counter_offset & 0x07
    nib_byte = nibble_offset >> 3
    nib_shift = nibble_offset & 0x07

    rx_crc = data[crc_byte]
    rx_counter = (data[cnt_byte] >> cnt_shift) & 0x0F
    rx_nibble = (data[nib_byte] >> nib_shift) & 0x0F
    expected_nibble = (data_id >> 8) & 0x0F

    crc = 0xFF
    crc = crc8_sae_j1850(bytes([data_id & 0xFF]), crc, False)
    crc = crc8_sae_j1850(b"\x00", crc, False)
    if crc_offset >= 8:
        crc = crc8_sae_j1850(data[:crc_byte], crc, False)
    if crc_byte < len(data) - 1:
        crc = crc8_sae_j1850(data[crc_byte + 1 :], crc, False)
    expected_crc = crc ^ 0xFF

    is_valid = (rx_crc == expected_crc) and (rx_nibble == expected_nibble) and (rx_counter <= 14)
    return is_valid, rx_crc, expected_crc, rx_counter


class QemuCanClient:
    """Thread-safe TCP client for QEMU serial-CAN (direct port 9000 or QemuCanHub)."""

    def __init__(self, host: str = "127.0.0.1", port: int = 9000, connect_timeout: float = 5.0) -> None:
        self.host = host
        self.port = port
        self._sock: Optional[socket.socket] = None
        self._tx_lock = threading.Lock()
        self._rx_queue: Queue[QemuCanFrame] = Queue()
        self._stop = threading.Event()
        self._rx_thread: Optional[threading.Thread] = None
        self.connect(timeout=connect_timeout)

    def connect(self, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=1.0)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.settimeout(0.1)
                self._sock = sock
                self._stop.clear()
                self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True)
                self._rx_thread.start()
                return
            except OSError as exc:
                last_err = exc
                time.sleep(0.05)
        raise ConnectionError(f"Unable to connect to QEMU CAN at {self.host}:{self.port}: {last_err}")

    def _rx_loop(self) -> None:
        buf = bytearray()
        while not self._stop.is_set() and self._sock is not None:
            try:
                chunk = self._sock.recv(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                while len(buf) >= WIRE_FRAME_SIZE:
                    raw = bytes(buf[:WIRE_FRAME_SIZE])
                    del buf[:WIRE_FRAME_SIZE]
                    self._rx_queue.put(decode_wire_frame(raw))
            except socket.timeout:
                continue
            except OSError:
                break

    def send(self, can_id: int, data: bytes | bytearray) -> None:
        if self._sock is None:
            raise ConnectionError("QEMU CAN socket is closed")
        wire = encode_wire_frame(can_id, data)
        with self._tx_lock:
            self._sock.sendall(wire)

    def recv(self, timeout: float = 0.1) -> Optional[QemuCanFrame]:
        try:
            return self._rx_queue.get(timeout=timeout)
        except Empty:
            return None

    def flush_rx(self) -> None:
        while True:
            try:
                self._rx_queue.get_nowait()
            except Empty:
                break

    def close(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._rx_thread is not None:
            self._rx_thread.join(timeout=1.0)
            self._rx_thread = None

    def __enter__(self) -> "QemuCanClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class QemuCanHub:
    """Broadcast hub connecting one QEMU serial-CAN socket (9000) to multiple host clients (9001).

    Allows running `sim_qemu_live.py` and `uds_tester.py` concurrently against the same QEMU ECU.
    """

    def __init__(self, qemu_host: str = "127.0.0.1", qemu_port: int = 9000, listen_port: int = 9001) -> None:
        self.qemu_host = qemu_host
        self.qemu_port = qemu_port
        self.listen_port = listen_port
        self._stop = threading.Event()
        self._clients: dict[socket.socket, bytearray] = {}
        self._qemu_sock: Optional[socket.socket] = None
        self._srv_sock: Optional[socket.socket] = None

    def serve_forever(self) -> None:
        sel = selectors.DefaultSelector()
        self._qemu_sock = socket.create_connection((self.qemu_host, self.qemu_port), timeout=5.0)
        self._qemu_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._qemu_sock.setblocking(False)
        sel.register(self._qemu_sock, selectors.EVENT_READ, data="qemu")

        self._srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv_sock.bind(("127.0.0.1", self.listen_port))
        self._srv_sock.listen(8)
        self._srv_sock.setblocking(False)
        sel.register(self._srv_sock, selectors.EVENT_READ, data="server")

        qemu_buf = bytearray()
        print(
            f"[HUB] Connected to QEMU {self.qemu_host}:{self.qemu_port}; "
            f"listening for host clients on 127.0.0.1:{self.listen_port}"
        )

        try:
            while not self._stop.is_set():
                for key, _ in sel.select(timeout=0.1):
                    if key.data == "server":
                        conn, addr = self._srv_sock.accept()
                        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        conn.setblocking(False)
                        self._clients[conn] = bytearray()
                        sel.register(conn, selectors.EVENT_READ, data="client")
                        print(f"[HUB] Client connected: {addr}")
                    elif key.data == "qemu":
                        try:
                            chunk = self._qemu_sock.recv(4096)
                        except OSError:
                            chunk = b""
                        if not chunk:
                            print("[HUB] QEMU disconnected.")
                            return
                        qemu_buf.extend(chunk)
                        while len(qemu_buf) >= WIRE_FRAME_SIZE:
                            frame = bytes(qemu_buf[:WIRE_FRAME_SIZE])
                            del qemu_buf[:WIRE_FRAME_SIZE]
                            self._broadcast_to_clients(frame, exclude=None, sel=sel)
                    else:
                        conn = key.fileobj  # type: ignore[assignment]
                        try:
                            chunk = conn.recv(4096)
                        except OSError:
                            chunk = b""
                        if not chunk:
                            sel.unregister(conn)
                            self._clients.pop(conn, None)
                            conn.close()
                            continue
                        cbuf = self._clients[conn]
                        cbuf.extend(chunk)
                        while len(cbuf) >= WIRE_FRAME_SIZE:
                            frame = bytes(cbuf[:WIRE_FRAME_SIZE])
                            del cbuf[:WIRE_FRAME_SIZE]
                            try:
                                self._qemu_sock.sendall(frame)
                            except OSError:
                                return
                            self._broadcast_to_clients(frame, exclude=conn, sel=sel)
        finally:
            sel.close()
            for c in list(self._clients):
                c.close()
            if self._srv_sock:
                self._srv_sock.close()
            if self._qemu_sock:
                self._qemu_sock.close()

    def _broadcast_to_clients(
        self, frame: bytes, exclude: Optional[socket.socket], sel: selectors.BaseSelector
    ) -> None:
        dead: list[socket.socket] = []
        for c in list(self._clients):
            if c is exclude:
                continue
            try:
                c.sendall(frame)
            except OSError:
                dead.append(c)
        for c in dead:
            try:
                sel.unregister(c)
            except KeyError:
                pass
            self._clients.pop(c, None)
            c.close()

    def stop(self) -> None:
        self._stop.set()


def main() -> None:
    parser = argparse.ArgumentParser(description="QEMU Serial-CAN Multi-Client Broadcast Hub")
    parser.add_argument("--qemu-host", default="127.0.0.1")
    parser.add_argument("--qemu-port", type=int, default=9000)
    parser.add_argument("--listen-port", type=int, default=9001)
    args = parser.parse_args()
    hub = QemuCanHub(args.qemu_host, args.qemu_port, args.listen_port)
    try:
        hub.serve_forever()
    except KeyboardInterrupt:
        hub.stop()


if __name__ == "__main__":
    main()
