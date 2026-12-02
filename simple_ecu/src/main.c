/**
 * Simple ECU Entry Point for QEMU VersatilePB (AMSC_Cluster, BSW-only FSM Lifecycle).
 *
 * Uses an explicit automotive ECU Lifecycle State Machine:
 *   ECU_STATE_STARTUP -> ECU_STATE_RUN (with defensive ECU_STATE_SAFE_HALT fallback).
 */
#include "App_Cluster.h"
#include "versatilepb_bsp.h"

#include "Can.h"
#include "CanIf.h"
#include "CanTp.h"
#include "Com.h"
#include "Com_Cfg.h"
#include "Dcm.h"
#include "E2E.h"
#include "PduR.h"
#include "Std_Debug.h"
#include "Std_Timer.h"

#define TICK_1MS_US        ((std_time_t)1000U)
#define TICKS_PER_10MS     (10U)

typedef enum {
  ECU_STATE_STARTUP = 0U,
  ECU_STATE_RUN = 1U,
  ECU_STATE_SAFE_HALT = 2U
} Ecu_LifecycleStateType;

static void Bsw_InitStack(void) {
  Can_Init(NULL);
  CanIf_Init(NULL);
  PduR_Init(NULL);
  E2E_Init(NULL);
  Com_Init(NULL);
  CanTp_Init(NULL);
  Dcm_Init(NULL);

  (void)CanIf_SetControllerMode(0U, CAN_CS_STARTED);
  (void)CanIf_SetPduMode(0U, CANIF_ONLINE);
  Com_IpduGroupStart(COM_GROUP_ID_CAN0, TRUE);
}

int main(void) {
  Ecu_LifecycleStateType ecu_state = ECU_STATE_STARTUP;
  Std_TimerType timer_1ms;
  uint8_t sub_tick_10ms = 0U;

  for (;;) {
    switch (ecu_state) {
    case ECU_STATE_STARTUP:
      Bsp_UartInit();
      Bsp_TimerInit();

      ASLOG(INFO, ("==================================================\n"));
      ASLOG(INFO, ("CAN2AUTOSAR AMSC_Cluster Simple ECU (BSW + FSM)\n"));
      ASLOG(INFO, ("Target: QEMU VersatilePB (ARM926EJ-S) | BSW: autoas-as\n"));
      ASLOG(INFO, ("==================================================\n"));

      Bsw_InitStack();
      App_Cluster_Init();
      Std_TimerInit(&timer_1ms, TICK_1MS_US);
      sub_tick_10ms = 0U;
      ecu_state = ECU_STATE_RUN;
      break;

    case ECU_STATE_RUN:
      /* Poll UART1 CAN RX and dispatch deferred TX confirmations continuously */
      Can_MainFunction_Read();
      Can_MainFunction_Write();

      if (true == Std_IsTimerTimeout(&timer_1ms)) {
        Std_TimerSet(&timer_1ms, TICK_1MS_US);
        Com_MainFunction_Fast();

        sub_tick_10ms++;
        if (sub_tick_10ms >= TICKS_PER_10MS) {
          sub_tick_10ms = 0U;
          Com_MainFunction();
          CanTp_MainFunction();
          Dcm_MainFunction();
          App_Cluster_MainFunction_10ms();
        }
      }
      break;

    case ECU_STATE_SAFE_HALT:
    default:
      /* Defensive safe fallback: stop CAN output and hold safe state */
      (void)CanIf_SetControllerMode(0U, CAN_CS_STOPPED);
      ecu_state = ECU_STATE_SAFE_HALT;
      break;
    }
  }
}
