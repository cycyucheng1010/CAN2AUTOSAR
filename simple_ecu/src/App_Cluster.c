/**
 * AMSC_Cluster Application Logic & UDS Diagnostics (Automotive Finite State Machine).
 *
 * Architecture:
 * - Main Operating FSM :
 *     INIT -> WAIT_RX <-> NORMAL <-> DEGRADED_PLAUSIBILITY
 *                  \         \              /
 *                   \---------> DEGRADED_TIMEOUT (recovers only on fresh E2E RX)
 * - Overheat Lamp Sub-FSM :
 *     OFF <-> WARNING <-> CRITICAL (with hysteresis & SNA)
 *
 * Compliant with ISO 26262 & MISRA C:2012:
 * - No dynamic heap allocation, no recursion, bounded deterministic execution.
 * - Explicit fixed-width types with U suffixes, braces on all control flow.
 * - Mandatory default fail-safe branches (MISRA 16.4) protecting against invalid states.
 */
#include "App_Cluster.h"

#include "Com.h"
#include "Com_Cfg.h"
#include "Dcm.h"
#include "Dcm_Cfg.h"
#include "Std_Debug.h"

#include <string.h>

/* DBC Signal Raw Encoding Constants (from example/my_vehicle.dbc) */
#define ENGINE_RPM_MAX_VALID_RAW    (32000U) /* 8000.0 rpm * 4 */
#define ENGINE_RPM_SNA_RAW          (0xFFFFU)
#define COOLANT_TEMP_OFFSET         (40U)    /* phys = raw - 40 degC */
#define COOLANT_TEMP_SNA_RAW        (0xFFU)
#define AMBIENT_TEMP_DEFAULT_RAW    (65U)    /* 65 - 40 = 25 degC */
#define ENGINE_STATE_FAULT_SNA      (3U)

/* Overheat Lamp Thresholds (raw = degC + 40, with hysteresis) */
#define TEMP_WARN_ON_RAW            (140U)   /* >= 100 degC -> WARNING */
#define TEMP_WARN_OFF_RAW           (135U)   /* <=  95 degC -> OFF */
#define TEMP_CRIT_ON_RAW            (148U)   /* >= 108 degC -> CRITICAL */
#define TEMP_CRIT_OFF_RAW           (144U)   /* <= 104 degC -> drop from CRITICAL to WARNING */

/* ClusterMode Enum Values (DBC AMSC_ClusterStatus::ClusterMode) */
#define CLUSTER_MODE_SLEEP          (0U)
#define CLUSTER_MODE_NORMAL         (1U)
#define CLUSTER_MODE_DEGRADED_SAFE  (2U)
#define CLUSTER_MODE_SNA            (3U)

/* DBC OverheatWarnLamp Enum Aliases (mapped to Overheat Lamp Sub-FSM states) */
#define WARN_LAMP_OFF               ((uint8_t)LAMP_STATE_OFF)
#define WARN_LAMP_WARNING           ((uint8_t)LAMP_STATE_WARNING)
#define WARN_LAMP_CRITICAL          ((uint8_t)LAMP_STATE_CRITICAL)
#define WARN_LAMP_SNA               ((uint8_t)LAMP_STATE_SNA)

/* Periodic Status Logging Interval (100 * 10 ms = 1000 ms) */
#define LOG_INTERVAL_TICKS          (100U)

typedef enum {
  CLUSTER_EV_INIT_DONE = 0U,
  CLUSTER_EV_RX_VALID = 1U,
  CLUSTER_EV_RX_IMPLAUSIBLE = 2U,
  CLUSTER_EV_RX_TIMEOUT = 3U
} App_ClusterEventType;

typedef struct {
  App_ClusterFsmStateType fsm_state;
  App_LampFsmStateType lamp_state;
  uint8_t cluster_mode;
  uint16_t engine_rpm_raw;
  uint8_t coolant_temp_raw;
  uint8_t engine_state;
  uint8_t cooling_fan_req;
  uint8_t ambient_temp_raw;
  boolean rx_indication_pending;
  uint32_t valid_rx_count;
  uint32_t timeout_count;
  uint32_t tick_counter;
} App_ClusterContextType;

static App_ClusterContextType lClusterCtx;

static const char *fsm_state_name(App_ClusterFsmStateType st) {
  switch (st) {
  case CLUSTER_FSM_INIT:
    return "INIT";
  case CLUSTER_FSM_WAIT_RX:
    return "WAIT_RX";
  case CLUSTER_FSM_NORMAL:
    return "NORMAL";
  case CLUSTER_FSM_DEGRADED_PLAUSIBILITY:
    return "DEGRADED_PLAUS";
  case CLUSTER_FSM_DEGRADED_TIMEOUT:
    return "DEGRADED_TOUT";
  default:
    return "UNKNOWN";
  }
}

static void publish_cluster_signals(void) {
  uint8_t lamp_val = (uint8_t)lClusterCtx.lamp_state;
  (void)Com_SendSignal(COM_SID_OverheatWarnLamp, &lamp_val);
  (void)Com_SendSignal(COM_SID_ClusterMode, &lClusterCtx.cluster_mode);
  (void)Com_SendSignal(COM_SID_AmbientTempExt, &lClusterCtx.ambient_temp_raw);
}

static void enter_safe_state(void) {
  lClusterCtx.cluster_mode = CLUSTER_MODE_DEGRADED_SAFE;
  lClusterCtx.lamp_state = LAMP_STATE_SNA;
}

static void App_Cluster_TransitionTo(App_ClusterFsmStateType next_state) {
  App_ClusterFsmStateType prev_state = lClusterCtx.fsm_state;
  if (prev_state != next_state) {
    ASLOG(INFO, ("FSM Transition: %s -> %s\n", fsm_state_name(prev_state), fsm_state_name(next_state)));
    lClusterCtx.fsm_state = next_state;

    /* State Entry Actions */
    switch (next_state) {
    case CLUSTER_FSM_WAIT_RX:
      lClusterCtx.cluster_mode = CLUSTER_MODE_NORMAL;
      lClusterCtx.lamp_state = LAMP_STATE_OFF;
      break;
    case CLUSTER_FSM_NORMAL:
      lClusterCtx.cluster_mode = CLUSTER_MODE_NORMAL;
      break;
    case CLUSTER_FSM_DEGRADED_PLAUSIBILITY:
    case CLUSTER_FSM_DEGRADED_TIMEOUT:
      ASLOG(WARN, ("AMSC_Cluster entering DEGRADED_SAFE (%s)\n", fsm_state_name(next_state)));
      enter_safe_state();
      break;
    case CLUSTER_FSM_INIT:
    default:
      lClusterCtx.fsm_state = CLUSTER_FSM_DEGRADED_TIMEOUT;
      enter_safe_state();
      break;
    }
  }
}

/**
 * Overheat Warning Lamp Sub-FSM (with hysteresis & SNA guard).
 */
static App_LampFsmStateType App_LampFsm_Step(App_LampFsmStateType current_state, uint8_t coolant_raw) {
  App_LampFsmStateType next_state = current_state;

  if (COOLANT_TEMP_SNA_RAW == coolant_raw) {
    return LAMP_STATE_SNA;
  }

  switch (current_state) {
  case LAMP_STATE_OFF:
    if (coolant_raw >= TEMP_CRIT_ON_RAW) {
      next_state = LAMP_STATE_CRITICAL;
    } else if (coolant_raw >= TEMP_WARN_ON_RAW) {
      next_state = LAMP_STATE_WARNING;
    } else {
      next_state = LAMP_STATE_OFF;
    }
    break;

  case LAMP_STATE_WARNING:
    if (coolant_raw >= TEMP_CRIT_ON_RAW) {
      next_state = LAMP_STATE_CRITICAL;
    } else if (coolant_raw <= TEMP_WARN_OFF_RAW) {
      next_state = LAMP_STATE_OFF;
    } else {
      next_state = LAMP_STATE_WARNING;
    }
    break;

  case LAMP_STATE_CRITICAL:
    if (coolant_raw <= TEMP_WARN_OFF_RAW) {
      next_state = LAMP_STATE_OFF;
    } else if (coolant_raw <= TEMP_CRIT_OFF_RAW) {
      next_state = LAMP_STATE_WARNING;
    } else {
      next_state = LAMP_STATE_CRITICAL;
    }
    break;

  case LAMP_STATE_SNA:
    if (coolant_raw >= TEMP_CRIT_ON_RAW) {
      next_state = LAMP_STATE_CRITICAL;
    } else if (coolant_raw >= TEMP_WARN_ON_RAW) {
      next_state = LAMP_STATE_WARNING;
    } else {
      next_state = LAMP_STATE_OFF;
    }
    break;

  default:
    next_state = LAMP_STATE_SNA;
    break;
  }

  return next_state;
}

static inline uint8_t evaluate_overheat_lamp(uint8_t coolant_raw, uint8_t prev_lamp) {
  return (uint8_t)App_LampFsm_Step((App_LampFsmStateType)prev_lamp, coolant_raw);
}

/**
 * Centralized event dispatcher for the AMSC_Cluster Main FSM.
 */
static void App_Cluster_DispatchEvent(App_ClusterEventType event) {
  switch (lClusterCtx.fsm_state) {
  case CLUSTER_FSM_INIT:
    if (CLUSTER_EV_INIT_DONE == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_WAIT_RX);
    } else {
      App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_TIMEOUT);
    }
    break;

  case CLUSTER_FSM_WAIT_RX:
    if (CLUSTER_EV_RX_VALID == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_NORMAL);
      lClusterCtx.lamp_state = App_LampFsm_Step(lClusterCtx.lamp_state, lClusterCtx.coolant_temp_raw);
    } else if (CLUSTER_EV_RX_IMPLAUSIBLE == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_PLAUSIBILITY);
    } else if (CLUSTER_EV_RX_TIMEOUT == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_TIMEOUT);
    } else {
      /* Stay in WAIT_RX */
    }
    break;

  case CLUSTER_FSM_NORMAL:
    if (CLUSTER_EV_RX_VALID == event) {
      lClusterCtx.cluster_mode = CLUSTER_MODE_NORMAL;
      lClusterCtx.lamp_state = App_LampFsm_Step(lClusterCtx.lamp_state, lClusterCtx.coolant_temp_raw);
    } else if (CLUSTER_EV_RX_IMPLAUSIBLE == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_PLAUSIBILITY);
    } else if (CLUSTER_EV_RX_TIMEOUT == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_TIMEOUT);
    } else {
      /* Stay in NORMAL */
    }
    break;

  case CLUSTER_FSM_DEGRADED_PLAUSIBILITY:
    if (CLUSTER_EV_RX_VALID == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_NORMAL);
      lClusterCtx.lamp_state = App_LampFsm_Step(lClusterCtx.lamp_state, lClusterCtx.coolant_temp_raw);
    } else if (CLUSTER_EV_RX_TIMEOUT == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_TIMEOUT);
    } else {
      enter_safe_state();
    }
    break;

  case CLUSTER_FSM_DEGRADED_TIMEOUT:
    if (CLUSTER_EV_RX_VALID == event) {
      ASLOG(INFO, ("AMSC_EngineData valid E2E frame recovered -> exiting DEGRADED_SAFE\n"));
      App_Cluster_TransitionTo(CLUSTER_FSM_NORMAL);
      lClusterCtx.lamp_state = App_LampFsm_Step(lClusterCtx.lamp_state, lClusterCtx.coolant_temp_raw);
    } else if (CLUSTER_EV_RX_IMPLAUSIBLE == event) {
      App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_PLAUSIBILITY);
    } else {
      enter_safe_state();
    }
    break;

  default:
    /* Defensive fail-safe against corrupted state variable (ISO 26262) */
    App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_TIMEOUT);
    break;
  }
}

static boolean is_engine_telemetry_plausible(uint16_t rpm_raw, uint8_t temp_raw, uint8_t eng_state) {
  if ((ENGINE_RPM_SNA_RAW == rpm_raw) || (rpm_raw > ENGINE_RPM_MAX_VALID_RAW)) {
    return FALSE;
  }
  if ((COOLANT_TEMP_SNA_RAW == temp_raw) || (ENGINE_STATE_FAULT_SNA == eng_state)) {
    return FALSE;
  }
  return TRUE;
}

static void sample_engine_signals_and_dispatch(void) {
  uint16_t rpm_raw = 0U;
  uint8_t temp_raw = AMBIENT_TEMP_DEFAULT_RAW;
  uint8_t eng_state = 0U;
  uint8_t fan_req = 0U;

  (void)Com_ReceiveSignal(COM_SID_EngineRPM, &rpm_raw);
  (void)Com_ReceiveSignal(COM_SID_CoolantTemp, &temp_raw);
  (void)Com_ReceiveSignal(COM_SID_EngineState, &eng_state);
  (void)Com_ReceiveSignal(COM_SID_CoolingFanReq, &fan_req);

  lClusterCtx.engine_rpm_raw = rpm_raw;
  lClusterCtx.coolant_temp_raw = temp_raw;
  lClusterCtx.engine_state = eng_state;
  lClusterCtx.cooling_fan_req = fan_req;

  if (TRUE == is_engine_telemetry_plausible(rpm_raw, temp_raw, eng_state)) {
    App_Cluster_DispatchEvent(CLUSTER_EV_RX_VALID);
  } else {
    App_Cluster_DispatchEvent(CLUSTER_EV_RX_IMPLAUSIBLE);
  }
}

/* ================================ [ PUBLIC API ] ============================================= */
void App_Cluster_Init(void) {
  (void)memset(&lClusterCtx, 0, sizeof(lClusterCtx));
  lClusterCtx.fsm_state = CLUSTER_FSM_INIT;
  lClusterCtx.coolant_temp_raw = AMBIENT_TEMP_DEFAULT_RAW;
  lClusterCtx.ambient_temp_raw = AMBIENT_TEMP_DEFAULT_RAW;

  App_Cluster_DispatchEvent(CLUSTER_EV_INIT_DONE);
  publish_cluster_signals();
  ASLOG(INFO, ("App_Cluster initialized (FSM=%s, AmbientTemp=25 degC)\n",
               fsm_state_name(lClusterCtx.fsm_state)));
}

App_ClusterFsmStateType App_Cluster_GetFsmState(void) {
  return lClusterCtx.fsm_state;
}

void App_Cluster_MainFunction_10ms(void) {
  lClusterCtx.tick_counter++;

  /* Cyclic Do-Activity per current FSM state */
  switch (lClusterCtx.fsm_state) {
  case CLUSTER_FSM_WAIT_RX:
    if (TRUE == lClusterCtx.rx_indication_pending) {
      lClusterCtx.rx_indication_pending = FALSE;
      sample_engine_signals_and_dispatch();
    }
    break;

  case CLUSTER_FSM_NORMAL:
  case CLUSTER_FSM_DEGRADED_PLAUSIBILITY:
    lClusterCtx.rx_indication_pending = FALSE;
    sample_engine_signals_and_dispatch();
    break;

  case CLUSTER_FSM_DEGRADED_TIMEOUT:
    if (TRUE == lClusterCtx.rx_indication_pending) {
      lClusterCtx.rx_indication_pending = FALSE;
      sample_engine_signals_and_dispatch();
    } else {
      enter_safe_state();
    }
    break;

  case CLUSTER_FSM_INIT:
  default:
    App_Cluster_TransitionTo(CLUSTER_FSM_DEGRADED_TIMEOUT);
    break;
  }

  publish_cluster_signals();

  if ((lClusterCtx.tick_counter % LOG_INTERVAL_TICKS) == 0U) {
    int32_t temp_c = (int32_t)lClusterCtx.coolant_temp_raw - (int32_t)COOLANT_TEMP_OFFSET;
    uint32_t rpm_int = (uint32_t)lClusterCtx.engine_rpm_raw / 4U;
    ASLOG(INFO, ("Cluster[%s]: RPM=%u Temp=%dC Lamp=%u Mode=%u RxOK=%u TOut=%u\n",
                 fsm_state_name(lClusterCtx.fsm_state), (unsigned int)rpm_int, (int)temp_c,
                 (unsigned int)lClusterCtx.lamp_state, (unsigned int)lClusterCtx.cluster_mode,
                 (unsigned int)lClusterCtx.valid_rx_count,
                 (unsigned int)lClusterCtx.timeout_count));
  }
}

/* ================================ [ COM CALLBACKS ] ========================================== */
void CAN0_AMSC_EngineData_RX_RxNotification(void) {
  lClusterCtx.rx_indication_pending = TRUE;
  lClusterCtx.valid_rx_count++;
}

void CAN0_AMSC_EngineData_RX_RxTimeout(void) {
  lClusterCtx.rx_indication_pending = FALSE;
  lClusterCtx.timeout_count++;
  App_Cluster_DispatchEvent(CLUSTER_EV_RX_TIMEOUT);
  publish_cluster_signals();
}

/* ================================ [ DCM CALLBACKS ] ========================================== */
Std_ReturnType App_GetSessionChangePermission(Dcm_SesCtrlType sesCtrlTypeActive,
                                              Dcm_SesCtrlType sesCtrlTypeNew,
                                              Dcm_NegativeResponseCodeType *nrc) {
  (void)sesCtrlTypeActive;
  if (NULL == nrc) {
    return E_NOT_OK;
  }
  if ((DCM_DEFAULT_SESSION == sesCtrlTypeNew) || (DCM_EXTENDED_SESSION == sesCtrlTypeNew)) {
    ASLOG(INFO, ("DCM Session Change -> 0x%02X\n", (unsigned int)sesCtrlTypeNew));
    return E_OK;
  }
  *nrc = DCM_E_SUB_FUNCTION_NOT_SUPPORTED;
  return E_NOT_OK;
}

void Dcm_SessionChangeIndication(Dcm_SesCtrlType sesCtrlTypeActive, Dcm_SesCtrlType sesCtrlTypeNew,
                                 boolean timeout) {
  ASLOG(INFO, ("DCM Session Changed: 0x%02X -> 0x%02X (timeout=%u)\n",
               (unsigned int)sesCtrlTypeActive, (unsigned int)sesCtrlTypeNew,
               (unsigned int)timeout));
}

Std_ReturnType App_ReadDid_0100_Telemetry(Dcm_OpStatusType opStatus, uint8_t *data,
                                          uint16_t length,
                                          Dcm_NegativeResponseCodeType *errorCode) {
  (void)opStatus;
  if ((NULL == data) || (NULL == errorCode) || (length < 8U)) {
    if (NULL != errorCode) {
      *errorCode = DCM_E_INCORRECT_MESSAGE_LENGTH_OR_INVALID_FORMAT;
    }
    return E_NOT_OK;
  }

  data[0] = (uint8_t)((lClusterCtx.engine_rpm_raw >> 8U) & 0xFFU);
  data[1] = (uint8_t)(lClusterCtx.engine_rpm_raw & 0xFFU);
  data[2] = lClusterCtx.coolant_temp_raw;
  data[3] = lClusterCtx.engine_state;
  data[4] = lClusterCtx.cooling_fan_req;
  data[5] = (uint8_t)lClusterCtx.lamp_state;
  data[6] = lClusterCtx.cluster_mode;
  data[7] = lClusterCtx.ambient_temp_raw;
  return E_OK;
}

Std_ReturnType App_ReadDid_0101_Counters(Dcm_OpStatusType opStatus, uint8_t *data,
                                         uint16_t length,
                                         Dcm_NegativeResponseCodeType *errorCode) {
  (void)opStatus;
  if ((NULL == data) || (NULL == errorCode) || (length < 8U)) {
    if (NULL != errorCode) {
      *errorCode = DCM_E_INCORRECT_MESSAGE_LENGTH_OR_INVALID_FORMAT;
    }
    return E_NOT_OK;
  }

  data[0] = (uint8_t)((lClusterCtx.valid_rx_count >> 24U) & 0xFFU);
  data[1] = (uint8_t)((lClusterCtx.valid_rx_count >> 16U) & 0xFFU);
  data[2] = (uint8_t)((lClusterCtx.valid_rx_count >> 8U) & 0xFFU);
  data[3] = (uint8_t)(lClusterCtx.valid_rx_count & 0xFFU);
  data[4] = (uint8_t)((lClusterCtx.timeout_count >> 24U) & 0xFFU);
  data[5] = (uint8_t)((lClusterCtx.timeout_count >> 16U) & 0xFFU);
  data[6] = (uint8_t)((lClusterCtx.timeout_count >> 8U) & 0xFFU);
  data[7] = (uint8_t)(lClusterCtx.timeout_count & 0xFFU);
  return E_OK;
}

Std_ReturnType App_ReadDid_F190_VIN(Dcm_OpStatusType opStatus, uint8_t *data, uint16_t length,
                                    Dcm_NegativeResponseCodeType *errorCode) {
  static const uint8_t kVin[18] = "CAN2AUTOSARQEMU01";
  (void)opStatus;
  if ((NULL == data) || (NULL == errorCode) || (length < 17U)) {
    if (NULL != errorCode) {
      *errorCode = DCM_E_INCORRECT_MESSAGE_LENGTH_OR_INVALID_FORMAT;
    }
    return E_NOT_OK;
  }
  (void)memcpy(data, kVin, 17U);
  return E_OK;
}
