/**
 * VersatilePB SP804 Dual-Timer Driver providing 1 MHz (1 us) monotonic Std_GetTime().
 */
#include "versatilepb_bsp.h"
#include "Std_Timer.h"

#define SYSCTRL0_BASE        (0x10000000UL)
#define SYSCTRL0_TIMCLK0_BIT (1UL << 15U) /* Select 1 MHz TIMCLK for Timer0 */

#define SP804_TIMER0_BASE    (0x101E2000UL)
#define SP804_LOAD_OFF       (0x00UL)
#define SP804_VALUE_OFF      (0x04UL)
#define SP804_CTRL_OFF       (0x08UL)

#define SP804_CTRL_32BIT     (1UL << 1U)
#define SP804_CTRL_ENABLE    (1UL << 7U)

static volatile uint32_t *timer_reg(uint32_t base, uint32_t offset) {
  return (volatile uint32_t *)(uintptr_t)(base + offset);
}

void Bsp_TimerInit(void) {
  /* Route 1 MHz clock to SP804 Timer0 on VersatilePB */
  volatile uint32_t *sysctrl0 = timer_reg(SYSCTRL0_BASE, 0x00UL);
  *sysctrl0 |= SYSCTRL0_TIMCLK0_BIT;

  /* Configure Timer0 as 32-bit free-running down-counter at 1 MHz (1 us per tick) */
  *timer_reg(SP804_TIMER0_BASE, SP804_CTRL_OFF) = 0UL;
  *timer_reg(SP804_TIMER0_BASE, SP804_LOAD_OFF) = 0xFFFFFFFFUL;
  *timer_reg(SP804_TIMER0_BASE, SP804_CTRL_OFF) = (SP804_CTRL_ENABLE | SP804_CTRL_32BIT);
}

std_time_t Std_GetTime(void) {
  uint32_t down_val = *timer_reg(SP804_TIMER0_BASE, SP804_VALUE_OFF);
  return (std_time_t)(0xFFFFFFFFUL - down_val);
}

void Std_Sleep(std_time_t time_us) {
  Std_TimerType t;
  Std_TimerInit(&t, time_us);
  while (false == Std_IsTimerTimeout(&t)) {
    /* Busy-wait bounded by hardware monotonic clock */
  }
}
