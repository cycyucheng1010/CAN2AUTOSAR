#ifndef APP_CLUSTER_H
#define APP_CLUSTER_H

#include "Std_Types.h"

/**
 * Top-level operating states of the AMSC_Cluster Finite State Machine (FSM).
 */
typedef enum {
  CLUSTER_FSM_INIT = 0U,
  CLUSTER_FSM_WAIT_RX = 1U,
  CLUSTER_FSM_NORMAL = 2U,
  CLUSTER_FSM_DEGRADED_PLAUSIBILITY = 3U,
  CLUSTER_FSM_DEGRADED_TIMEOUT = 4U
} App_ClusterFsmStateType;

/**
 * Overheat warning lamp Sub-FSM states (aligned with DBC OverheatWarnLamp enum).
 */
typedef enum {
  LAMP_STATE_OFF = 0U,
  LAMP_STATE_WARNING = 1U,
  LAMP_STATE_CRITICAL = 2U,
  LAMP_STATE_SNA = 3U
} App_LampFsmStateType;

void App_Cluster_Init(void);
void App_Cluster_MainFunction_10ms(void);
App_ClusterFsmStateType App_Cluster_GetFsmState(void);

#endif /* APP_CLUSTER_H */
