/**
 * VersatilePB PL011 UART0 (Console Log) & UART1 (69-byte QEMU Serial-CAN) Driver.
 * MISRA C:2012 & ISO 26262 compliant (no dynamic allocation, bounded loops).
 */
#include "versatilepb_bsp.h"

#define PL011_UART0_BASE (0x101F1000UL)
#define PL011_UART1_BASE (0x101F2000UL)

#define PL011_DR_OFF     (0x00UL)
#define PL011_FR_OFF     (0x18UL)
#define PL011_CR_OFF     (0x30UL)

#define PL011_FR_RXFE    (1UL << 4U)
#define PL011_FR_TXFF    (1UL << 5U)

#define PL011_CR_UARTEN  (1UL << 0U)
#define PL011_CR_TXE     (1UL << 8U)
#define PL011_CR_RXE     (1UL << 9U)

#define UART_TX_WAIT_MAX (100000U)

static volatile uint32_t *uart_reg(uint32_t base, uint32_t offset) {
  return (volatile uint32_t *)(uintptr_t)(base + offset);
}

void Bsp_UartInit(void) {
  *uart_reg(PL011_UART0_BASE, PL011_CR_OFF) = (PL011_CR_UARTEN | PL011_CR_TXE | PL011_CR_RXE);
  *uart_reg(PL011_UART1_BASE, PL011_CR_OFF) = (PL011_CR_UARTEN | PL011_CR_TXE | PL011_CR_RXE);
}

static void uart_put_byte(uint32_t base, uint8_t byte) {
  uint32_t guard = 0U;
  while (((*uart_reg(base, PL011_FR_OFF) & PL011_FR_TXFF) != 0UL) &&
         (guard < UART_TX_WAIT_MAX)) {
    guard++;
  }
  *uart_reg(base, PL011_DR_OFF) = (uint32_t)byte;
}

void Bsp_ConsolePutChar(char ch) {
  uart_put_byte(PL011_UART0_BASE, (uint8_t)ch);
}

void __putchar(char chr) {
  Bsp_ConsolePutChar(chr);
}

void Bsp_CanUartWrite(const uint8_t *data, uint32_t len) {
  uint32_t i;
  if (data == NULL) {
    return;
  }
  for (i = 0U; i < len; i++) {
    uart_put_byte(PL011_UART1_BASE, data[i]);
  }
}

bool Bsp_CanUartTryReadByte(uint8_t *out_byte) {
  if (out_byte == NULL) {
    return false;
  }
  if ((*uart_reg(PL011_UART1_BASE, PL011_FR_OFF) & PL011_FR_RXFE) != 0UL) {
    return false;
  }
  *out_byte = (uint8_t)(*uart_reg(PL011_UART1_BASE, PL011_DR_OFF) & 0xFFUL);
  return true;
}
