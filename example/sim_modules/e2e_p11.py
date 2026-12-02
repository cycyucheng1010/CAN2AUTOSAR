"""AUTOSAR R23-11 E2E Profile 11 protector (bit-compatible with submodules/autoas-as E2E.c)."""

from __future__ import annotations

from dataclasses import dataclass

from .dbc_loader import DbcContext


def crc_calculate_crc8_sae_j1850(
    data: bytes | bytearray,
    start_value: int = 0xFF,
    is_first_call: bool = True,
) -> int:
    """AUTOSAR SWS_Crc Crc_CalculateCRC8 (SAE J1850: poly=0x1D, init=0xFF, xorout=0xFF)."""
    crc = 0xFF if is_first_call else (start_value ^ 0xFF)
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x1D) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc ^ 0xFF


@dataclass
class E2EP11Binding:
    """自動對應 DBC 中符合 E2E Profile 11 命名的欄位。"""

    crc_signal: str
    counter_signal: str
    data_id_nibble_signal: str | None
    data_id: int
    crc_offset: int
    counter_offset: int
    data_id_nibble_offset: int | None
    counter: int = 0

    @property
    def signal_names(self) -> set[str]:
        names = {self.crc_signal, self.counter_signal}
        if self.data_id_nibble_signal:
            names.add(self.data_id_nibble_signal)
        return names

    def protect(self, raw_payload: bytearray) -> tuple[bytearray, int, int]:
        """就地寫入 4-bit Alive Counter、DataID High Nibble 與 CRC-8 SAE J1850。

        實作完全對齊 submodules/autoas-as/infras/communication/E2E/E2E.c (@PRS_E2E_00634)
        的 NIBBLE 模式，使 Python 送出的 CAN Frame 可直接通過 Classic AUTOSAR E2E_P11Check。
        """
        data = bytearray(raw_payload)
        cnt = self.counter & 0x0F

        # 寫入 4-bit Counter (0..14)
        cnt_byte = self.counter_offset >> 3
        cnt_shift = self.counter_offset & 0x07
        data[cnt_byte] = (data[cnt_byte] & ~(0x0F << cnt_shift)) | (cnt << cnt_shift)

        # 寫入 4-bit DataID High Nibble (NIBBLE 模式)
        if self.data_id_nibble_offset is not None:
            nib_byte = self.data_id_nibble_offset >> 3
            nib_shift = self.data_id_nibble_offset & 0x07
            data_id_nibble = (self.data_id >> 8) & 0x0F
            data[nib_byte] = (data[nib_byte] & ~(0x0F << nib_shift)) | (
                data_id_nibble << nib_shift
            )

        # 依 AUTOSAR P11 NIBBLE 模式計算 CRC-8（與 autoas-as E2E_ComputeP11Crc 一致）
        crc = 0xFF
        crc = crc_calculate_crc8_sae_j1850(bytes([self.data_id & 0xFF]), crc, False)
        crc = crc_calculate_crc8_sae_j1850(b"\x00", crc, False)

        crc_byte = self.crc_offset >> 3
        if self.crc_offset >= 8:
            crc = crc_calculate_crc8_sae_j1850(data[:crc_byte], crc, False)
        if crc_byte < len(data) - 1:
            crc = crc_calculate_crc8_sae_j1850(data[crc_byte + 1 :], crc, False)
        crc ^= 0xFF

        data[crc_byte] = crc

        # 下次發報 Counter 0..14 循環（15 保留為 INVALID）
        self.counter = (self.counter + 1) % 15
        return data, crc, cnt


def detect_e2e_p11_binding(ctx: DbcContext) -> E2EP11Binding | None:
    """若報文包含 *_CRC 與 *_Counter 欄位，自動啟用 AUTOSAR E2E Profile 11 計算。"""
    crc_sp = next((sp for sp in ctx.specs if sp.name.lower().endswith("_crc")), None)
    cnt_sp = next((sp for sp in ctx.specs if sp.name.lower().endswith("_counter")), None)
    if crc_sp is None or cnt_sp is None:
        return None

    nib_sp = next(
        (sp for sp in ctx.specs if sp.name.lower().endswith("_dataidnibble")),
        None,
    )
    return E2EP11Binding(
        crc_signal=crc_sp.name,
        counter_signal=cnt_sp.name,
        data_id_nibble_signal=nib_sp.name if nib_sp else None,
        data_id=ctx.message.frame_id & 0x0FFF,
        crc_offset=crc_sp.signal.start,
        counter_offset=cnt_sp.signal.start,
        data_id_nibble_offset=nib_sp.signal.start if nib_sp else None,
    )
