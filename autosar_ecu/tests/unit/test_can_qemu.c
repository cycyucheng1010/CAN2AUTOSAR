/**
 * ASPICE SWE.4 Software Unit Verification for Can_Qemu.c (MCAL CAN Driver).
 *
 * Isolates Can_Qemu.c with UART1 and CanIf mocks to verify:
 * - State transitions (Init/DeInit/Started/Stopped/Sleep/Invalid)
 * - 69-byte autoas-as serial-CAN wire format encoding/decoding
 * - Deferred CanIf_TxConfirmation queue (preventing synchronous CanTp re-entrancy bugs)
 * - Bounds & NULL/DLC guards and ring-buffer wraparound
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

int std_get_log_level(void) {
  return 99;
}

int std_get_as_log_level(const char *name, int dft) {
  (void)name;
  return dft;
}

#include "Can.h"
#include "CanIf_Can.h"
#include "versatilepb_bsp.h"

/* ================================ [ BSP & CANIF MOCKS ] ====================================== */
static uint8_t mock_uart_tx_buf[256];
static uint32_t mock_uart_tx_len = 0U;
static uint32_t mock_uart_tx_calls = 0U;

static uint8_t mock_uart_rx_buf[256];
static uint32_t mock_uart_rx_len = 0U;
static uint32_t mock_uart_rx_pos = 0U;

static uint32_t mock_tx_confirm_calls = 0U;
static PduIdType mock_tx_confirm_handles[32];

static uint32_t mock_rx_ind_calls = 0U;
static Can_IdType mock_rx_ind_id = 0U;
static PduLengthType mock_rx_ind_dlc = 0U;
static uint8_t mock_rx_ind_data[64];

void Bsp_CanUartWrite(const uint8_t *data, uint32_t len) {
  mock_uart_tx_calls++;
  if ((data != NULL) && (len <= sizeof(mock_uart_tx_buf))) {
    (void)memcpy(mock_uart_tx_buf, data, (size_t)len);
    mock_uart_tx_len = len;
  }
}

bool Bsp_CanUartTryReadByte(uint8_t *out_byte) {
  if ((out_byte == NULL) || (mock_uart_rx_pos >= mock_uart_rx_len)) {
    return false;
  }
  *out_byte = mock_uart_rx_buf[mock_uart_rx_pos];
  mock_uart_rx_pos++;
  return true;
}

void CanIf_TxConfirmation(PduIdType CanTxPduId) {
  if (mock_tx_confirm_calls < 32U) {
    mock_tx_confirm_handles[mock_tx_confirm_calls] = CanTxPduId;
  }
  mock_tx_confirm_calls++;
}

void CanIf_RxIndication(const Can_HwType *Mailbox, const PduInfoType *PduInfoPtr) {
  mock_rx_ind_calls++;
  if ((Mailbox != NULL) && (PduInfoPtr != NULL)) {
    mock_rx_ind_id = Mailbox->CanId;
    mock_rx_ind_dlc = PduInfoPtr->SduLength;
    if ((PduInfoPtr->SduDataPtr != NULL) && (PduInfoPtr->SduLength <= sizeof(mock_rx_ind_data))) {
      (void)memcpy(mock_rx_ind_data, PduInfoPtr->SduDataPtr, (size_t)PduInfoPtr->SduLength);
    }
  }
}

/* Include Unit Under Test directly */
#include "../../platform/versatilepb/Can_Qemu.c"

/* ================================ [ TEST HELPERS ] =========================================== */
static uint32_t g_tests_passed = 0U;

#define RUN_TEST(fn)                                                                               \
  do {                                                                                             \
    fn();                                                                                          \
    g_tests_passed++;                                                                              \
    printf("  [PASS] %s\n", #fn);                                                                  \
  } while (0)

static void reset_mocks(void) {
  (void)memset(mock_uart_tx_buf, 0, sizeof(mock_uart_tx_buf));
  mock_uart_tx_len = 0U;
  mock_uart_tx_calls = 0U;
  (void)memset(mock_uart_rx_buf, 0, sizeof(mock_uart_rx_buf));
  mock_uart_rx_len = 0U;
  mock_uart_rx_pos = 0U;
  mock_tx_confirm_calls = 0U;
  (void)memset(mock_tx_confirm_handles, 0, sizeof(mock_tx_confirm_handles));
  mock_rx_ind_calls = 0U;
  mock_rx_ind_id = 0U;
  mock_rx_ind_dlc = 0U;
  (void)memset(mock_rx_ind_data, 0, sizeof(mock_rx_ind_data));
}

/* ================================ [ SWE.4 TESTS ] ============================================ */
static void test_init_deinit_and_controller_modes(void) {
  reset_mocks();
  Can_DeInit();

  /* Uninitialized controller rejects mode transition */
  assert(Can_SetControllerMode(0U, CAN_CS_STARTED) == E_NOT_OK);

  Can_Init(NULL);
  /* Non-zero controller index rejected */
  assert(Can_SetControllerMode(1U, CAN_CS_STARTED) == E_NOT_OK);
  /* Valid transitions */
  assert(Can_SetControllerMode(0U, CAN_CS_STARTED) == E_OK);
  assert(Can_SetControllerMode(0U, CAN_CS_STOPPED) == E_OK);
  assert(Can_SetControllerMode(0U, CAN_CS_SLEEP) == E_OK);
  /* Invalid enum transition */
  assert(Can_SetControllerMode(0U, (Can_ControllerStateType)99) == E_NOT_OK);

  /* Stubbed cyclic hooks are safe to call */
  Can_MainFunction_BusOff();
  Can_MainFunction_Wakeup();
  Can_MainFunction_Mode();
}

static void test_write_69byte_wire_format_and_deferred_confirm(void) {
  uint8_t payload[8] = {0x11U, 0x22U, 0x33U, 0x44U, 0x55U, 0x66U, 0x77U, 0x88U};
  Can_PduType pdu;

  reset_mocks();
  Can_Init(NULL);
  assert(Can_SetControllerMode(0U, CAN_CS_STARTED) == E_OK);

  pdu.swPduHandle = 7U;
  pdu.length = 8U;
  pdu.id = 0x200UL;
  pdu.sdu = payload;

  assert(Can_Write(0U, &pdu) == E_OK);
  assert(mock_uart_tx_calls == 1U);
  assert(mock_uart_tx_len == 69U);
  assert(memcmp(mock_uart_tx_buf, payload, 8U) == 0);
  /* Zero-padding verified */
  assert(mock_uart_tx_buf[8] == 0U && mock_uart_tx_buf[63] == 0U);
  /* Big-endian CAN ID 0x00000200 at offset 64..67 + DLC 8 at offset 68 */
  assert(mock_uart_tx_buf[64] == 0x00U);
  assert(mock_uart_tx_buf[65] == 0x00U);
  assert(mock_uart_tx_buf[66] == 0x02U);
  assert(mock_uart_tx_buf[67] == 0x00U);
  assert(mock_uart_tx_buf[68] == 0x08U);

  /* CRITICAL AUTOSAR CONTRACT: TxConfirmation MUST NOT fire synchronously inside Can_Write */
  assert(mock_tx_confirm_calls == 0U);

  /* Fires on Can_MainFunction_Write() */
  Can_MainFunction_Write();
  assert(mock_tx_confirm_calls == 1U);
  assert(mock_tx_confirm_handles[0] == 7U);
}

static void test_write_guards_and_confirm_queue_overflow_wrap(void) {
  uint8_t payload[4] = {1U, 2U, 3U, 4U};
  Can_PduType pdu;
  uint8_t i;

  reset_mocks();
  Can_Init(NULL);

  /* Stopped controller rejects write */
  pdu.swPduHandle = 0U;
  pdu.length = 4U;
  pdu.id = 0x7E8UL;
  pdu.sdu = payload;
  assert(Can_Write(0U, &pdu) == E_NOT_OK);

  assert(Can_SetControllerMode(0U, CAN_CS_STARTED) == E_OK);

  /* NULL / oversized DLC guards */
  assert(Can_Write(0U, NULL) == E_NOT_OK);
  pdu.sdu = NULL;
  assert(Can_Write(0U, &pdu) == E_NOT_OK);
  pdu.sdu = payload;
  pdu.length = 65U;
  assert(Can_Write(0U, &pdu) == E_NOT_OK);

  /* Zero-length frame allowed */
  pdu.length = 0U;
  assert(Can_Write(0U, &pdu) == E_OK);
  Can_MainFunction_Write();
  assert(mock_tx_confirm_calls == 1U);

  /* Fill beyond 16-entry confirmation queue safely (no memory corruption) */
  mock_tx_confirm_calls = 0U;
  pdu.length = 4U;
  for (i = 0U; i < 18U; i++) {
    pdu.swPduHandle = (PduIdType)i;
    assert(Can_Write(0U, &pdu) == E_OK);
  }
  Can_MainFunction_Write();
  assert(mock_tx_confirm_calls == CAN_TX_CONFIRM_Q_SIZE);
  assert(mock_tx_confirm_handles[0] == 0U);
  assert(mock_tx_confirm_handles[15] == 15U);
}

static void test_read_valid_and_invalid_dlc_frames(void) {
  uint8_t wire[69];

  reset_mocks();
  Can_Init(NULL);

  /* Stopped controller does not read UART */
  mock_uart_rx_len = 69U;
  Can_MainFunction_Read();
  assert(mock_rx_ind_calls == 0U);

  assert(Can_SetControllerMode(0U, CAN_CS_STARTED) == E_OK);

  /* Valid 69-byte frame for CAN ID 0x100, DLC 8 */
  (void)memset(wire, 0, sizeof(wire));
  wire[0] = 0xAAU;
  wire[1] = 0xBBU;
  wire[7] = 0xCCU;
  wire[66] = 0x01U;
  wire[67] = 0x00U;
  wire[68] = 0x08U;
  (void)memcpy(mock_uart_rx_buf, wire, 69U);
  mock_uart_rx_len = 69U;
  mock_uart_rx_pos = 0U;

  Can_MainFunction_Read();
  assert(mock_rx_ind_calls == 1U);
  assert(mock_rx_ind_id == 0x100UL);
  assert(mock_rx_ind_dlc == 8U);
  assert((mock_rx_ind_data[0] == 0xAAU) && (mock_rx_ind_data[1] == 0xBBU) && (mock_rx_ind_data[7] == 0xCCU));

  /* Corrupted DLC (> 64) must be silently dropped */
  wire[68] = 99U;
  (void)memcpy(mock_uart_rx_buf, wire, 69U);
  mock_uart_rx_len = 69U;
  mock_uart_rx_pos = 0U;
  Can_MainFunction_Read();
  assert(mock_rx_ind_calls == 1U);
}

int main(void) {
  printf("[SWE.4] Running Can_Qemu MCAL unit tests...\n");
  RUN_TEST(test_init_deinit_and_controller_modes);
  RUN_TEST(test_write_69byte_wire_format_and_deferred_confirm);
  RUN_TEST(test_write_guards_and_confirm_queue_overflow_wrap);
  RUN_TEST(test_read_valid_and_invalid_dlc_frames);
  printf("[SWE.4] Can_Qemu: %u/%u tests PASSED\n", g_tests_passed, g_tests_passed);
  return 0;
}
