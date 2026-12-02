/**
 * ASPICE SWE.4 Software Unit Verification for App_Cluster.c.
 *
 * Isolates App_Cluster.c with lightweight Com/Log stubs on host GCC (--coverage)
 * to verify boundary values, hysteresis, SNA/plausibility checks, timeout/recovery,
 * and UDS DCM callbacks (including NULL pointer and length guards).
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* Host log stubs required by Std_Debug.h when compiled under linux */
int std_get_log_level(void) {
  return 99; /* Suppress noisy ASLOG output during unit test runs */
}

int std_get_as_log_level(const char *name, int dft) {
  (void)name;
  return dft;
}

#include "Com.h"
#include "Com_Cfg.h"
#include "Dcm.h"
#include "Dcm_Cfg.h"

/* ================================ [ COM MOCKS ] ============================================== */
static uint16_t mock_rx_rpm = 0U;
static uint8_t mock_rx_coolant = 65U;
static uint8_t mock_rx_engine_state = 0U;
static uint8_t mock_rx_fan_req = 0U;

static uint8_t mock_tx_warn_lamp = 0xFFU;
static uint8_t mock_tx_cluster_mode = 0xFFU;
static uint8_t mock_tx_ambient = 0xFFU;
static uint32_t mock_send_count = 0U;

Std_ReturnType Com_ReceiveSignal(Com_SignalIdType SignalId, void *SignalDataPtr) {
  if (NULL == SignalDataPtr) {
    return E_NOT_OK;
  }
  switch (SignalId) {
  case COM_SID_EngineRPM:
    *(uint16_t *)SignalDataPtr = mock_rx_rpm;
    return E_OK;
  case COM_SID_CoolantTemp:
    *(uint8_t *)SignalDataPtr = mock_rx_coolant;
    return E_OK;
  case COM_SID_EngineState:
    *(uint8_t *)SignalDataPtr = mock_rx_engine_state;
    return E_OK;
  case COM_SID_CoolingFanReq:
    *(uint8_t *)SignalDataPtr = mock_rx_fan_req;
    return E_OK;
  default:
    return E_NOT_OK;
  }
}

Std_ReturnType Com_SendSignal(Com_SignalIdType SignalId, const void *SignalDataPtr) {
  if (NULL == SignalDataPtr) {
    return E_NOT_OK;
  }
  mock_send_count++;
  switch (SignalId) {
  case COM_SID_OverheatWarnLamp:
    mock_tx_warn_lamp = *(const uint8_t *)SignalDataPtr;
    return E_OK;
  case COM_SID_ClusterMode:
    mock_tx_cluster_mode = *(const uint8_t *)SignalDataPtr;
    return E_OK;
  case COM_SID_AmbientTempExt:
    mock_tx_ambient = *(const uint8_t *)SignalDataPtr;
    return E_OK;
  default:
    return E_NOT_OK;
  }
}

/* Include Unit Under Test directly for white-box static function coverage */
#include "../../src/App_Cluster.c"

/* ================================ [ TEST HELPERS ] =========================================== */
static uint32_t g_tests_passed = 0U;

#define RUN_TEST(fn)                                                                               \
  do {                                                                                             \
    fn();                                                                                          \
    g_tests_passed++;                                                                              \
    printf("  [PASS] %s\n", #fn);                                                                  \
  } while (0)

static void reset_mocks(void) {
  mock_rx_rpm = 0U;
  mock_rx_coolant = 65U;
  mock_rx_engine_state = 0U;
  mock_rx_fan_req = 0U;
  mock_tx_warn_lamp = 0xFFU;
  mock_tx_cluster_mode = 0xFFU;
  mock_tx_ambient = 0xFFU;
  mock_send_count = 0U;
}

/* ================================ [ SWE.4 TESTS ] ============================================ */
static void test_overheat_lamp_thresholds_and_hysteresis(void) {
  /* Normal low and just-below-warning temperatures */
  assert(evaluate_overheat_lamp(0U, WARN_LAMP_OFF) == WARN_LAMP_OFF);     /* -40 degC */
  assert(evaluate_overheat_lamp(139U, WARN_LAMP_OFF) == WARN_LAMP_OFF);   /*  99 degC */

  /* Rising into WARNING (>= 100 degC, raw >= 140) */
  assert(evaluate_overheat_lamp(140U, WARN_LAMP_OFF) == WARN_LAMP_WARNING); /* 100 degC */

  /* WARNING hysteresis band (96..99 degC holds WARNING; <= 95 degC drops to OFF) */
  assert(evaluate_overheat_lamp(136U, WARN_LAMP_WARNING) == WARN_LAMP_WARNING); /* 96 degC */
  assert(evaluate_overheat_lamp(135U, WARN_LAMP_WARNING) == WARN_LAMP_OFF);     /* 95 degC */

  /* Rising into CRITICAL (>= 108 degC, raw >= 148) */
  assert(evaluate_overheat_lamp(148U, WARN_LAMP_WARNING) == WARN_LAMP_CRITICAL); /* 108 degC */
  assert(evaluate_overheat_lamp(148U, WARN_LAMP_OFF) == WARN_LAMP_CRITICAL);

  /* CRITICAL hysteresis band (> 104 degC holds CRITICAL; 96..104 -> WARNING; <= 95 -> OFF) */
  assert(evaluate_overheat_lamp(145U, WARN_LAMP_CRITICAL) == WARN_LAMP_CRITICAL); /* 105 degC */
  assert(evaluate_overheat_lamp(144U, WARN_LAMP_CRITICAL) == WARN_LAMP_WARNING);  /* 104 degC */
  assert(evaluate_overheat_lamp(135U, WARN_LAMP_CRITICAL) == WARN_LAMP_OFF);      /*  95 degC */

  /* SNA invalid raw value (0xFF) */
  assert(evaluate_overheat_lamp(COOLANT_TEMP_SNA_RAW, WARN_LAMP_OFF) == WARN_LAMP_SNA);
  assert(evaluate_overheat_lamp(COOLANT_TEMP_SNA_RAW, WARN_LAMP_CRITICAL) == WARN_LAMP_SNA);
}

static void test_init_and_wait_for_initial_rx(void) {
  uint32_t i;
  reset_mocks();
  App_Cluster_Init();

  assert(mock_tx_warn_lamp == WARN_LAMP_OFF);
  assert(mock_tx_cluster_mode == CLUSTER_MODE_NORMAL);
  assert(mock_tx_ambient == AMBIENT_TEMP_DEFAULT_RAW);

  /* Run 100 ticks without RX (verifies initial waiting path & 1-second log branch) */
  for (i = 0U; i < LOG_INTERVAL_TICKS; i++) {
    App_Cluster_MainFunction_10ms();
  }
  assert(mock_tx_cluster_mode == CLUSTER_MODE_NORMAL);
  assert(mock_tx_warn_lamp == WARN_LAMP_OFF);
}

static void test_normal_operation_and_plausibility_guards(void) {
  reset_mocks();
  App_Cluster_Init();
  CAN0_AMSC_EngineData_RX_RxNotification();

  /* Plausible normal telemetry: 2500 rpm (raw 10000), 102 degC (raw 142) -> WARNING */
  mock_rx_rpm = 10000U;
  mock_rx_coolant = 142U;
  mock_rx_engine_state = 2U;
  mock_rx_fan_req = 1U;
  App_Cluster_MainFunction_10ms();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_NORMAL);
  assert(mock_tx_warn_lamp == WARN_LAMP_WARNING);

  /* Out-of-range RPM (> 8000 rpm, raw 32001) -> DEGRADED_SAFE */
  mock_rx_rpm = ENGINE_RPM_MAX_VALID_RAW + 1U;
  App_Cluster_MainFunction_10ms();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_DEGRADED_SAFE);
  assert(mock_tx_warn_lamp == WARN_LAMP_SNA);

  /* RPM SNA (0xFFFF) -> DEGRADED_SAFE */
  mock_rx_rpm = ENGINE_RPM_SNA_RAW;
  App_Cluster_MainFunction_10ms();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_DEGRADED_SAFE);

  /* CoolantTemp SNA (0xFF) -> DEGRADED_SAFE */
  mock_rx_rpm = 8000U;
  mock_rx_coolant = COOLANT_TEMP_SNA_RAW;
  App_Cluster_MainFunction_10ms();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_DEGRADED_SAFE);

  /* EngineState FAULT_SNA (3) -> DEGRADED_SAFE */
  mock_rx_coolant = 125U;
  mock_rx_engine_state = 3U;
  App_Cluster_MainFunction_10ms();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_DEGRADED_SAFE);

  /* Plausible signals restored -> NORMAL */
  mock_rx_engine_state = 2U;
  App_Cluster_MainFunction_10ms();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_NORMAL);
  assert(mock_tx_warn_lamp == WARN_LAMP_OFF);
}

static void test_timeout_failsafe_and_recovery(void) {
  reset_mocks();
  App_Cluster_Init();

  /* Timeout callback transitions immediately to DEGRADED_SAFE */
  CAN0_AMSC_EngineData_RX_RxTimeout();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_DEGRADED_SAFE);
  assert(mock_tx_warn_lamp == WARN_LAMP_SNA);

  /* MainFunction keeps ECU in DEGRADED_SAFE while timed out */
  App_Cluster_MainFunction_10ms();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_DEGRADED_SAFE);
  assert(mock_tx_warn_lamp == WARN_LAMP_SNA);

  /* Valid E2E notification clears timeout and recovers to NORMAL */
  mock_rx_rpm = 6400U;   /* 1600 rpm */
  mock_rx_coolant = 120U; /* 80 degC */
  mock_rx_engine_state = 2U;
  CAN0_AMSC_EngineData_RX_RxNotification();
  App_Cluster_MainFunction_10ms();
  assert(mock_tx_cluster_mode == CLUSTER_MODE_NORMAL);
  assert(mock_tx_warn_lamp == WARN_LAMP_OFF);
}

static void test_dcm_callbacks_and_guards(void) {
  uint8_t buf[20];
  Dcm_NegativeResponseCodeType nrc = 0U;

  reset_mocks();
  App_Cluster_Init();
  mock_rx_rpm = 12800U;   /* 3200.0 rpm (0x3200) */
  mock_rx_coolant = 128U; /* 88 degC */
  mock_rx_engine_state = 2U;
  mock_rx_fan_req = 1U;
  CAN0_AMSC_EngineData_RX_RxTimeout();
  CAN0_AMSC_EngineData_RX_RxNotification();
  App_Cluster_MainFunction_10ms();

  /* Session change permission */
  assert(App_GetSessionChangePermission(DCM_DEFAULT_SESSION, DCM_DEFAULT_SESSION, &nrc) == E_OK);
  assert(App_GetSessionChangePermission(DCM_DEFAULT_SESSION, DCM_EXTENDED_SESSION, &nrc) == E_OK);
  assert(App_GetSessionChangePermission(DCM_DEFAULT_SESSION, 0x02U, &nrc) == E_NOT_OK);
  assert(nrc == DCM_E_SUB_FUNCTION_NOT_SUPPORTED);
  assert(App_GetSessionChangePermission(DCM_DEFAULT_SESSION, DCM_DEFAULT_SESSION, NULL) == E_NOT_OK);
  Dcm_SessionChangeIndication(DCM_DEFAULT_SESSION, DCM_EXTENDED_SESSION, FALSE);

  /* DID 0x0100 Telemetry */
  (void)memset(buf, 0, sizeof(buf));
  assert(App_ReadDid_0100_Telemetry(0U, buf, 8U, &nrc) == E_OK);
  assert((buf[0] == 0x32U) && (buf[1] == 0x00U));
  assert(buf[2] == 128U);
  assert(buf[3] == 2U);
  assert(buf[4] == 1U);
  assert(buf[5] == WARN_LAMP_OFF);
  assert(buf[6] == CLUSTER_MODE_NORMAL);
  assert(buf[7] == AMBIENT_TEMP_DEFAULT_RAW);
  assert(App_ReadDid_0100_Telemetry(0U, buf, 7U, &nrc) == E_NOT_OK);
  assert(nrc == DCM_E_INCORRECT_MESSAGE_LENGTH_OR_INVALID_FORMAT);
  assert(App_ReadDid_0100_Telemetry(0U, NULL, 8U, &nrc) == E_NOT_OK);
  assert(App_ReadDid_0100_Telemetry(0U, buf, 8U, NULL) == E_NOT_OK);

  /* DID 0x0101 Counters (valid_rx=1, timeout=1) */
  (void)memset(buf, 0, sizeof(buf));
  assert(App_ReadDid_0101_Counters(0U, buf, 8U, &nrc) == E_OK);
  assert((buf[0] == 0U) && (buf[1] == 0U) && (buf[2] == 0U) && (buf[3] == 1U));
  assert((buf[4] == 0U) && (buf[5] == 0U) && (buf[6] == 0U) && (buf[7] == 1U));
  assert(App_ReadDid_0101_Counters(0U, buf, 4U, &nrc) == E_NOT_OK);
  assert(nrc == DCM_E_INCORRECT_MESSAGE_LENGTH_OR_INVALID_FORMAT);
  assert(App_ReadDid_0101_Counters(0U, NULL, 8U, NULL) == E_NOT_OK);

  /* DID 0xF190 VIN */
  (void)memset(buf, 0, sizeof(buf));
  assert(App_ReadDid_F190_VIN(0U, buf, 17U, &nrc) == E_OK);
  assert(memcmp(buf, "CAN2AUTOSARQEMU01", 17U) == 0);
  assert(App_ReadDid_F190_VIN(0U, buf, 16U, &nrc) == E_NOT_OK);
  assert(nrc == DCM_E_INCORRECT_MESSAGE_LENGTH_OR_INVALID_FORMAT);
  assert(App_ReadDid_F190_VIN(0U, NULL, 17U, NULL) == E_NOT_OK);
}

int main(void) {
  printf("[SWE.4] Running App_Cluster unit tests...\n");
  RUN_TEST(test_overheat_lamp_thresholds_and_hysteresis);
  RUN_TEST(test_init_and_wait_for_initial_rx);
  RUN_TEST(test_normal_operation_and_plausibility_guards);
  RUN_TEST(test_timeout_failsafe_and_recovery);
  RUN_TEST(test_dcm_callbacks_and_guards);
  printf("[SWE.4] App_Cluster: %u/%u tests PASSED\n", g_tests_passed, g_tests_passed);
  return 0;
}
