/**
 * AUTOSAR Classic MCAL CAN Driver for QEMU VersatilePB over PL011 UART1.
 *
 * Wire format is 100% compatible with submodules/autoas-as/tools/libraries/Can/src/qemu_serial_vcan.cpp:
 *   - Bytes  0..63 : CAN payload (zero-padded to 64 bytes)
 *   - Bytes 64..67 : 32-bit CAN ID (big-endian)
 *   - Byte  68     : DLC (0..64)
 *   Total: 69 bytes per CAN frame.
 */
#include "Can.h"
#include "CanIf_Can.h"
#include "Std_Debug.h"
#include "versatilepb_bsp.h"

#include <string.h>

#define QEMU_CAN_MAX_DLEN        (64U)
#define QEMU_CAN_WIRE_SIZE       (QEMU_CAN_MAX_DLEN + 5U)
#define CAN_RX_MAX_BYTES_PER_RUN (512U)
#define CAN_TX_CONFIRM_Q_SIZE    (16U)

static boolean lCanInitialized = FALSE;
static boolean lCanStarted = FALSE;
static uint8_t lRxWireBuf[QEMU_CAN_WIRE_SIZE];
static uint32_t lRxWireIdx = 0U;
static PduIdType lTxConfirmQueue[CAN_TX_CONFIRM_Q_SIZE];
static uint8_t lTxConfirmHead = 0U;
static uint8_t lTxConfirmTail = 0U;
static uint8_t lTxConfirmCount = 0U;

void Can_Init(const Can_ConfigType *Config) {
  (void)Config;
  lRxWireIdx = 0U;
  lTxConfirmHead = 0U;
  lTxConfirmTail = 0U;
  lTxConfirmCount = 0U;
  lCanStarted = FALSE;
  lCanInitialized = TRUE;
}

void Can_DeInit(void) {
  lCanStarted = FALSE;
  lCanInitialized = FALSE;
  lRxWireIdx = 0U;
  lTxConfirmHead = 0U;
  lTxConfirmTail = 0U;
  lTxConfirmCount = 0U;
}

Std_ReturnType Can_SetControllerMode(uint8_t Controller, Can_ControllerStateType Transition) {
  if ((Controller != 0U) || (FALSE == lCanInitialized)) {
    return E_NOT_OK;
  }

  if (CAN_CS_STARTED == Transition) {
    lCanStarted = TRUE;
    return E_OK;
  }
  if ((CAN_CS_STOPPED == Transition) || (CAN_CS_SLEEP == Transition)) {
    lCanStarted = FALSE;
    return E_OK;
  }
  return E_NOT_OK;
}

Std_ReturnType Can_Write(Can_HwHandleType Hth, const Can_PduType *PduInfo) {
  uint8_t wire[QEMU_CAN_WIRE_SIZE];
  uint8_t dlc;

  (void)Hth;
  if ((FALSE == lCanStarted) || (NULL == PduInfo) || (NULL == PduInfo->sdu)) {
    return E_NOT_OK;
  }
  if (PduInfo->length > QEMU_CAN_MAX_DLEN) {
    return E_NOT_OK;
  }

  dlc = PduInfo->length;
  (void)memset(wire, 0, sizeof(wire));
  if (dlc > 0U) {
    (void)memcpy(wire, PduInfo->sdu, (size_t)dlc);
  }

  /* Big-endian 32-bit CAN ID at offset 64..67 */
  wire[QEMU_CAN_MAX_DLEN + 0U] = (uint8_t)((PduInfo->id >> 24U) & 0xFFUL);
  wire[QEMU_CAN_MAX_DLEN + 1U] = (uint8_t)((PduInfo->id >> 16U) & 0xFFUL);
  wire[QEMU_CAN_MAX_DLEN + 2U] = (uint8_t)((PduInfo->id >> 8U) & 0xFFUL);
  wire[QEMU_CAN_MAX_DLEN + 3U] = (uint8_t)(PduInfo->id & 0xFFUL);
  wire[QEMU_CAN_MAX_DLEN + 4U] = dlc;

  Bsp_CanUartWrite(wire, QEMU_CAN_WIRE_SIZE);

  /* Defer CanIf_TxConfirmation to Can_MainFunction_Write() per AUTOSAR Can/CanTp contract */
  if (lTxConfirmCount < CAN_TX_CONFIRM_Q_SIZE) {
    lTxConfirmQueue[lTxConfirmTail] = PduInfo->swPduHandle;
    lTxConfirmTail = (uint8_t)((lTxConfirmTail + 1U) % CAN_TX_CONFIRM_Q_SIZE);
    lTxConfirmCount++;
  }

  return E_OK;
}

void Can_MainFunction_Write(void) {
  uint8_t processed = 0U;
  while ((lTxConfirmCount > 0U) && (processed < CAN_TX_CONFIRM_Q_SIZE)) {
    PduIdType handle = lTxConfirmQueue[lTxConfirmHead];
    lTxConfirmHead = (uint8_t)((lTxConfirmHead + 1U) % CAN_TX_CONFIRM_Q_SIZE);
    lTxConfirmCount--;
    processed++;
    CanIf_TxConfirmation(handle);
  }
}

void Can_MainFunction_Read(void) {
  uint32_t processed = 0U;
  uint8_t rx_byte = 0U;

  if (FALSE == lCanStarted) {
    return;
  }

  while ((processed < CAN_RX_MAX_BYTES_PER_RUN) && Bsp_CanUartTryReadByte(&rx_byte)) {
    processed++;
    lRxWireBuf[lRxWireIdx] = rx_byte;
    lRxWireIdx++;

    if (lRxWireIdx >= QEMU_CAN_WIRE_SIZE) {
      Can_HwType mailbox;
      PduInfoType pduInfo;
      uint32_t can_id =
          ((uint32_t)lRxWireBuf[QEMU_CAN_MAX_DLEN + 0U] << 24U) |
          ((uint32_t)lRxWireBuf[QEMU_CAN_MAX_DLEN + 1U] << 16U) |
          ((uint32_t)lRxWireBuf[QEMU_CAN_MAX_DLEN + 2U] << 8U) |
          ((uint32_t)lRxWireBuf[QEMU_CAN_MAX_DLEN + 3U]);
      uint8_t dlc = lRxWireBuf[QEMU_CAN_MAX_DLEN + 4U];

      lRxWireIdx = 0U;

      if (dlc <= QEMU_CAN_MAX_DLEN) {
        mailbox.CanId = (Can_IdType)can_id;
        mailbox.Hoh = 0U;
        mailbox.ControllerId = 0U;
        pduInfo.SduDataPtr = lRxWireBuf;
        pduInfo.MetaDataPtr = NULL;
        pduInfo.SduLength = (PduLengthType)dlc;

        CanIf_RxIndication(&mailbox, &pduInfo);
      }
    }
  }
}

void Can_MainFunction_BusOff(void) {
}

void Can_MainFunction_Wakeup(void) {
}

void Can_MainFunction_Mode(void) {
}
