# Classic AUTOSAR ECU (AMSC_Cluster) Build & QEMU Simulation Makefile
# Zero modifications to submodules/ or example/

ROOT_DIR     := $(abspath ..)
ECU_DIR      := $(abspath .)
AUTOAS_DIR   := $(ROOT_DIR)/submodules/autoas-as
INFRAS_DIR   := $(AUTOAS_DIR)/infras
PYTHON       := $(ROOT_DIR)/env/bin/python3

BUILD_DIR    := $(ECU_DIR)/build
OBJ_DIR      := $(BUILD_DIR)/obj
GEN_DIR      := $(BUILD_DIR)/cfg/GEN
TARGET_ELF   := $(BUILD_DIR)/amsc_cluster_qemu.elf

# Auto-detect arm-none-eabi-gcc in PATH, else fallback to local downloaded toolchain
LOCAL_TC_BIN := $(wildcard $(ECU_DIR)/.toolchains/arm-gnu-toolchain-*/bin)
SYSTEM_CC    := $(shell command -v arm-none-eabi-gcc 2>/dev/null)
ifneq ($(SYSTEM_CC),)
  CROSS_PREFIX := arm-none-eabi-
else ifneq ($(LOCAL_TC_BIN),)
  CROSS_PREFIX := $(firstword $(LOCAL_TC_BIN))/arm-none-eabi-
else
  $(error arm-none-eabi-gcc not found in PATH or $(ECU_DIR)/.toolchains/)
endif

CC      := $(CROSS_PREFIX)gcc
AS      := $(CROSS_PREFIX)gcc
OBJCOPY := $(CROSS_PREFIX)objcopy
SIZE    := $(CROSS_PREFIX)size
QEMU    ?= qemu-system-arm
QEMU_CAN_PORT ?= 9000

HOST_CC   ?= $(shell command -v gcc 2>/dev/null || command -v gcc-15 2>/dev/null)
HOST_GCOV ?= $(shell command -v gcov 2>/dev/null || command -v gcov-15 2>/dev/null)
UNIT_DIR  := $(BUILD_DIR)/unit

CFLAGS := \
	-mcpu=arm926ej-s \
	-marm \
	-O2 \
	-g \
	-ffreestanding \
	-fdata-sections \
	-ffunction-sections \
	-Wall \
	-Wextra \
	-Wno-unused-parameter \
	-Wno-sign-compare \
	-std=gnu11

DEFINES := \
	-DUSE_STD_DEBUG \
	-DUSE_STD_PRINTF \
	-DAS_LOG_DEFAULT=1 \
	-DUSE_STD_TIME_32 \
	-DUSE_CAN \
	-DUSE_CANIF \
	-DUSE_PDUR \
	-DUSE_COM \
	-DUSE_E2E \
	-DUSE_CANTP \
	-DUSE_DCM \
	-DCANTP_LINK_LAYER_DATA_LENGTH=8 \
	-DDCM_P2A_PDU=DCM_P2P_PDU

INCLUDES := \
	-I$(GEN_DIR) \
	-I$(ECU_DIR)/platform/versatilepb \
	-I$(ECU_DIR)/src \
	-I$(INFRAS_DIR)/include \
	-I$(INFRAS_DIR)/communication/CanIf \
	-I$(INFRAS_DIR)/communication/CanTp \
	-I$(INFRAS_DIR)/communication/Com \
	-I$(INFRAS_DIR)/communication/E2E \
	-I$(INFRAS_DIR)/communication/PduR \
	-I$(INFRAS_DIR)/diagnostic/Dcm \
	-I$(INFRAS_DIR)/libraries/mempool \
	-I$(INFRAS_DIR)/libraries/crc/src/crc8 \
	-I$(INFRAS_DIR)/libraries/crc/src/crc8h2f \
	-I$(INFRAS_DIR)/libraries/crc/src/crc16 \
	-I$(INFRAS_DIR)/libraries/crc/src/crc32 \
	-I$(INFRAS_DIR)/libraries/crc/src/crc32p4

LDFLAGS := \
	-mcpu=arm926ej-s \
	-marm \
	-nostartfiles \
	-Wl,--gc-sections \
	-Wl,--no-warn-rwx-segments \
	-Wl,-Map=$(BUILD_DIR)/amsc_cluster_qemu.map \
	-T$(ECU_DIR)/platform/versatilepb/versatilepb.ld

# Sources: Platform BSP + Application SWC + Generated BSW Cfg + Unmodified autoas-as BSW
ASM_SRCS := \
	$(ECU_DIR)/platform/versatilepb/startup.S

APP_SRCS := \
	$(ECU_DIR)/platform/versatilepb/uart_pl011.c \
	$(ECU_DIR)/platform/versatilepb/timer_sp804.c \
	$(ECU_DIR)/platform/versatilepb/Can_Qemu.c \
	$(ECU_DIR)/src/App_Cluster.c \
	$(ECU_DIR)/src/main.c

GEN_SRCS := \
	$(GEN_DIR)/E2E_Cfg.c \
	$(GEN_DIR)/Com_Cfg.c \
	$(GEN_DIR)/CanIf_Cfg.c \
	$(GEN_DIR)/PduR_Cfg.c \
	$(GEN_DIR)/CanTp_Cfg.c \
	$(GEN_DIR)/Dcm_Cfg.c

BSW_SRCS := \
	$(INFRAS_DIR)/communication/CanIf/CanIf.c \
	$(INFRAS_DIR)/communication/CanTp/CanTp.c \
	$(INFRAS_DIR)/communication/Com/Com.c \
	$(INFRAS_DIR)/communication/E2E/E2E.c \
	$(INFRAS_DIR)/communication/PduR/PduR.c \
	$(INFRAS_DIR)/communication/PduR/PduR_CanIf.c \
	$(INFRAS_DIR)/communication/PduR/PduR_CanTp.c \
	$(INFRAS_DIR)/communication/PduR/PduR_Com.c \
	$(INFRAS_DIR)/communication/PduR/PduR_Dcm.c \
	$(INFRAS_DIR)/diagnostic/Dcm/Dcm.c \
	$(INFRAS_DIR)/diagnostic/Dcm/Dcm_Dsd.c \
	$(INFRAS_DIR)/diagnostic/Dcm/Dcm_Dsl.c \
	$(INFRAS_DIR)/diagnostic/Dcm/Dcm_Dsp.c \
	$(INFRAS_DIR)/libraries/crc/src/Crc_8.c \
	$(INFRAS_DIR)/libraries/crc/src/Crc_8H2F.c \
	$(INFRAS_DIR)/libraries/crc/src/Crc_16.c \
	$(INFRAS_DIR)/libraries/crc/src/Crc_32.c \
	$(INFRAS_DIR)/libraries/crc/src/Crc_32P4.c \
	$(INFRAS_DIR)/libraries/stdbit/src/std_bit.c \
	$(INFRAS_DIR)/libraries/stdbit/src/std_bit64.c \
	$(INFRAS_DIR)/libraries/mempool/mempool.c \
	$(INFRAS_DIR)/libraries/libc/stdio_printf.c \
	$(INFRAS_DIR)/libraries/libc/stdio_putc.c \
	$(INFRAS_DIR)/system/timer/std_timer.c

ALL_C_SRCS := $(APP_SRCS) $(GEN_SRCS) $(BSW_SRCS)
ASM_OBJS   := $(patsubst %.S,$(OBJ_DIR)/%.o,$(notdir $(ASM_SRCS)))
C_OBJS     := $(patsubst %.c,$(OBJ_DIR)/%.o,$(notdir $(ALL_C_SRCS)))
VPATH      := $(sort $(dir $(ASM_SRCS) $(ALL_C_SRCS)))

.PHONY: all gen build run-qemu run-qemu-gdb test test-unit test-all clean

all: build

gen: $(GEN_DIR)/Com_Cfg.c

$(GEN_DIR)/Com_Cfg.c: $(ROOT_DIR)/example/my_vehicle.dbc $(wildcard $(ECU_DIR)/config/*.json) $(ECU_DIR)/scripts/gen_bsw.py
	$(PYTHON) $(ECU_DIR)/scripts/gen_bsw.py

build: gen
	$(MAKE) --no-print-directory $(TARGET_ELF)

$(OBJ_DIR):
	@mkdir -p $(OBJ_DIR)

$(OBJ_DIR)/%.o: %.S | $(OBJ_DIR)
	@echo "AS  $<"
	@$(AS) -mcpu=arm926ej-s -marm -g -c $< -o $@

$(OBJ_DIR)/%.o: %.c | $(OBJ_DIR)
	@echo "CC  $<"
	@$(CC) $(CFLAGS) $(DEFINES) $(INCLUDES) -c $< -o $@

$(TARGET_ELF): $(ASM_OBJS) $(C_OBJS) $(ECU_DIR)/platform/versatilepb/versatilepb.ld
	@echo "LD  $@"
	@$(CC) $(LDFLAGS) $(ASM_OBJS) $(C_OBJS) -lc -lgcc -o $@
	@$(SIZE) $@

run-qemu: build
	$(QEMU) -M versatilepb -m 128M -nographic -monitor none -audio none \
		-kernel $(TARGET_ELF) \
		-serial stdio \
		-serial tcp:127.0.0.1:$(QEMU_CAN_PORT),server,nowait

run-qemu-gdb: build
	$(QEMU) -M versatilepb -m 128M -nographic -monitor none -audio none \
		-kernel $(TARGET_ELF) \
		-serial stdio \
		-serial tcp:127.0.0.1:$(QEMU_CAN_PORT),server,nowait \
		-gdb tcp::1234 -S

test: build
	$(PYTHON) $(ECU_DIR)/tests/test_qemu_e2e.py

test-unit: gen
	@mkdir -p $(UNIT_DIR)
	@rm -f $(UNIT_DIR)/*.gcda $(UNIT_DIR)/*.gcno $(UNIT_DIR)/*.gcov
	$(HOST_CC) -O0 -g --coverage -Wall -Wextra -Wno-unused-parameter -std=gnu11 \
		-DUSE_STD_DEBUG -DAS_LOG_DEFAULT=99 -DUSE_COM -DUSE_DCM \
		-I$(GEN_DIR) -I$(ECU_DIR)/src -I$(INFRAS_DIR)/include \
		$(ECU_DIR)/tests/unit/test_app_cluster.c -o $(UNIT_DIR)/test_app_cluster
	$(HOST_CC) -O0 -g --coverage -Wall -Wextra -Wno-unused-parameter -std=gnu11 \
		-DUSE_STD_DEBUG -DAS_LOG_DEFAULT=99 -DUSE_CAN -DUSE_CANIF \
		-I$(GEN_DIR) -I$(ECU_DIR)/platform/versatilepb -I$(INFRAS_DIR)/include \
		$(ECU_DIR)/tests/unit/test_can_qemu.c -o $(UNIT_DIR)/test_can_qemu
	$(UNIT_DIR)/test_app_cluster
	$(UNIT_DIR)/test_can_qemu
	@echo "[SWE.4] Generating gcov line & branch coverage summary:"
	@cd $(UNIT_DIR) && $(HOST_GCOV) -b -o . test_app_cluster-test_app_cluster.gcno 2>/dev/null | grep -A 3 -E "App_Cluster\.c" || \
		(cd $(UNIT_DIR) && $(HOST_GCOV) -b test_app_cluster.c | grep -A 3 -E "App_Cluster\.c")
	@cd $(UNIT_DIR) && $(HOST_GCOV) -b -o . test_can_qemu-test_can_qemu.gcno 2>/dev/null | grep -A 3 -E "Can_Qemu\.c" || \
		(cd $(UNIT_DIR) && $(HOST_GCOV) -b test_can_qemu.c | grep -A 3 -E "Can_Qemu\.c")

test-all: test-unit test

clean:
	rm -rf $(BUILD_DIR)
