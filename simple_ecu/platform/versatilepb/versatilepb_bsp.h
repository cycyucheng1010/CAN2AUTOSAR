#ifndef VERSATILEPB_BSP_H
#define VERSATILEPB_BSP_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

void Bsp_UartInit(void);
void Bsp_TimerInit(void);
void Bsp_ConsolePutChar(char ch);
void Bsp_CanUartWrite(const uint8_t *data, uint32_t len);
bool Bsp_CanUartTryReadByte(uint8_t *out_byte);

#endif /* VERSATILEPB_BSP_H */
