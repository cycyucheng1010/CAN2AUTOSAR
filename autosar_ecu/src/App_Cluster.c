/**
 * Classic AUTOSAR SWC: AMSC_Cluster Application Logic & UDS Diagnostics.
 *
 * Compliant with ISO 26262 & MISRA C:2012:
 * - No dynamic heap allocation, no recursion, bounded execution.
 * - Explicit fixed-width types with U suffixes, braces on all control flow.
 * - Input range/SNA validation and deterministic fail-safe transition (DEGRADED_SAFE).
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

/* Overheat Lamp Thresholds (raw = degC + 40, with hysteresis) */
#define TEMP_WARN_ON_RAW            (140U)   /* >= 100 degC -> WARNING */
#define TEMP_WARN_OFF_RAW           (135U)   /* <=  95 degC -> OFF */
#define TEMP_CRIT_ON_RAW            (148U)   /* >= 108 degC -> CRITICAL */
#define TEMP_CRIT_OFF_RAW           (144U)   /* <= 104 degC -> drop from CRITICAL to WARNING */

/* OverheatWarnLamp Enum Values */
#define WARN_LAMP_OFF               (0U)
#define WARN_LAMP_WARNING           (1U)
#define WARN_LAMP_CRITICAL          (2U)
#define WARN_LAMP_SNA               (3U)

/* ClusterMode Enum Values */
#define CLUSTER_MODE_SLEEP          (0U)
#define CLUSTER_MODE_NORMAL         (1U)
#define CLUSTER_MODE_DEGRADED_SAFE  (2U)
#define CLUSTER_MODE_SNA            (3U)

/* Periodic Status Logging Interval (100 * 10 ms = 1000 ms) */
#define LOG_INTERVAL_TICKS          (100U)

typedef struct {
  uint16_t engine_rpm_raw;
  uint8_t coolant_temp_raw;
  uint8_t engine_state;
  uint8_t cooling_fan_req;
  uint8_t warn_lamp;
  uint8_t cluster_mode;
  uint8_t ambient_temp_raw;
  boolean rx_ever_received;
  boolean rx_timed_out;
  uint32_t valid_rx_count;
  uint32_t timeout_count;
  uint32_t tick_counter;
} App_ClusterStateType;

static App_ClusterStateType lClusterState;

static void enter_safe_state(void) {
  if (lClusterState.cluster_mode != CLUSTER_MODE_DEGRADED_SAFE) {
    ASLOG(WARN, ("AMSC_Cluster entering DEGRADED_SAFE (timeout/E2E/SNA fault)\n"));
  }
  lClusterState.cluster_mode = CLUSTER_MODE_DEGRADED_SAFE;
  lClusterState.warn_lamp = WARN_LAMP_SNA;
}

static void publish_cluster_signals(void) {
  (void)Com_SendSignal(COM_SID_OverheatWarnLamp, &lClusterState.warn_lamp);
  (void)Com_SendSignal(COM_SID_ClusterMode, &lClusterState.cluster_mode);
  (void)Com_SendSignal(COM_SID_AmbientTempExt, &lClusterState.ambient_temp_raw);
}

static uint8_t evaluate_overheat_lamp(uint8_t coolant_raw, uint8_t prev_lamp) {
  uint8_t next_lamp = prev_lamp;

  if (coolant_raw == COOLANT_TEMP_SNA_RAW) {
    return WARN_LAMP_SNA;
  }

  if (coolant_raw >= TEMP_CRIT_ON_RAW) {
    next_lamp = WARN_LAMP_CRITICAL;
  } else if (prev_lamp == WARN_LAMP_CRITICAL) {
    if (coolant_raw <= TEMP_CRIT_OFF_RAW) {
      if (coolant_raw <= TEMP_WARN_OFF_RAW) {
        next_lamp = WARN_LAMP_OFF;
      } else {
        next_lamp = WARN_LAMP_WARNING;
      }
    }
  } else if (coolant_raw >= TEMP_WARN_ON_RAW) {
    next_lamp = WARN_LAMP_WARNING;
  } else if (prev_lamp == WARN_LAMP_WARNING) {
    if (coolant_raw <= TEMP_WARN_OFF_RAW) {
      next_lamp = WARN_LAMP_OFF;
    }
  } else {
    next_lamp = WARN_LAMP_OFF;
  }

  return next_lamp;
}

void App_Cluster_Init(void) {
  (void)memset(&lClusterState, 0, sizeof(lClusterState));
  lClusterState.coolant_temp_raw = AMBIENT_TEMP_DEFAULT_RAW;
  lClusterState.ambient_temp_raw = AMBIENT_TEMP_DEFAULT_RAW;
  lClusterState.warn_lamp = WARN_LAMP_OFF;
  lClusterState.cluster_mode = CLUSTER_MODE_NORMAL;
  lClusterState.rx_ever_received = FALSE;
  lClusterState.rx_timed_out = FALSE;

  publish_cluster_signals();
  ASLOG(INFO, ("App_Cluster initialized (ClusterMode=NORMAL, AmbientTemp=25 degC)\n"));
}

void App_Cluster_MainFunction_10ms(void) {
  uint16_t rpm_raw = 0U;
  uint8_t temp_raw = AMBIENT_TEMP_DEFAULT_RAW;
  uint8_t eng_state = 0U;
  uint8_t fan_req = 0U;

  lClusterState.tick_counter++;

  if (TRUE == lClusterState.rx_timed_out) {
    enter_safe_state();
  } else if (TRUE == lClusterState.rx_ever_received) {
    (void)Com_ReceiveSignal(COM_SID_EngineRPM, &rpm_raw);
    (void)Com_ReceiveSignal(COM_SID_CoolantTemp, &temp_raw);
    (void)Com_ReceiveSignal(COM_SID_EngineState, &eng_state);
    (void)Com_ReceiveSignal(COM_SID_CoolingFanReq, &fan_req);

    lClusterState.engine_rpm_raw = rpm_raw;
    lClusterState.coolant_temp_raw = temp_raw;
    lClusterState.engine_state = eng_state;
    lClusterState.cooling_fan_req = fan_req;

    /* Range and SNA plausibility check (ISO 26262 input validation) */
    if ((rpm_raw == ENGINE_RPM_SNA_RAW) || (rpm_raw > ENGINE_RPM_MAX_VALID_RAW) ||
        (temp_raw == COOLANT_TEMP_SNA_RAW) || (eng_state == 3U)) {
      enter_safe_state();
    } else {
      lClusterState.cluster_mode = CLUSTER_MODE_NORMAL;
      lClusterState.warn_lamp = evaluate_overheat_lamp(temp_raw, lClusterState.warn_lamp);
    }
  } else {
    /* Waiting for initial EngineData frame after power-on */
    lClusterState.cluster_mode = CLUSTER_MODE_NORMAL;
    lClusterState.warn_lamp = WARN_LAMP_OFF;
  }

  publish_cluster_signals();

  if ((lClusterState.tick_counter % LOG_INTERVAL_TICKS) == 0U) {
    int32_t temp_c = (int32_t)lClusterState.coolant_temp_raw - (int32_t)COOLANT_TEMP_OFFSET;
    uint32_t rpm_int = (uint32_t)lClusterState.engine_rpm_raw / 4U;
    ASLOG(INFO, ("Cluster: RPM=%u Temp=%dC Lamp=%u Mode=%u RxOK=%u TOut=%u\n",
                 (unsigned int)rpm_int, (int)temp_c, (unsigned int)lClusterState.warn_lamp,
                 (unsigned int)lClusterState.cluster_mode,
                 (unsigned int)lClusterState.valid_rx_count,
                 (unsigned int)lClusterState.timeout_count));
  }
}

/* ================================ [ COM CALLBACKS ] ========================================== */
void CAN0_AMSC_EngineData_RX_RxNotification(void) {
  lClusterState.rx_ever_received = TRUE;
  if (TRUE == lClusterState.rx_timed_out) {
    ASLOG(INFO, ("AMSC_EngineData valid E2E frame recovered -> exiting DEGRADED_SAFE\n"));
  }
  lClusterState.rx_timed_out = FALSE;
  lClusterState.valid_rx_count++;
}

void CAN0_AMSC_EngineData_RX_RxTimeout(void) {
  lClusterState.rx_timed_out = TRUE;
  lClusterState.timeout_count++;
  enter_safe_state();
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

  data[0] = (uint8_t)((lClusterState.engine_rpm_raw >> 8U) & 0xFFU);
  data[1] = (uint8_t)(lClusterState.engine_rpm_raw & 0xFFU);
  data[2] = lClusterState.coolant_temp_raw;
  data[3] = lClusterState.engine_state;
  data[4] = lClusterState.cooling_fan_req;
  data[5] = lClusterState.warn_lamp;
  data[6] = lClusterState.cluster_mode;
  data[7] = lClusterState.ambient_temp_raw;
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

  data[0] = (uint8_t)((lClusterState.valid_rx_count >> 24U) & 0xFFU);
  data[1] = (uint8_t)((lClusterState.valid_rx_count >> 16U) & 0xFFU);
  data[2] = (uint8_t)((lClusterState.valid_rx_count >> 8U) & 0xFFU);
  data[3] = (uint8_t)(lClusterState.valid_rx_count & 0xFFU);
  data[4] = (uint8_t)((lClusterState.timeout_count >> 24U) & 0xFFU);
  data[5] = (uint8_t)((lClusterState.timeout_count >> 16U) & 0xFFU);
  data[6] = (uint8_t)((lClusterState.timeout_count >> 8U) & 0xFFU);
  data[7] = (uint8_t)(lClusterState.timeout_count & 0xFFU);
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
