# Build the ringbuf test for a QNX 8.0 target with qcc (source qnxsdp-env.sh first).
#   make                 normal build
#   make COVERAGE=1      instrumented build for `qtk cov run` / `qtk cov report`
#   make GTEST=1         also the GoogleTest version, for `qtk test`
#   make SAN=1           AddressSanitizer + UBSan build, for `qtk sanitize`
#                        (run scripts/fetch-test-frameworks.sh first)
#   make VARIANT=gcc_ntoaarch64le   another target CPU (untested here)
QCC     ?= qcc
VARIANT ?= gcc_ntox86_64
BUILD   ?= build
CFLAGS  ?= -O0 -g
CFLAGS  += -V$(VARIANT) -Wall -Wextra
LDFLAGS += -V$(VARIANT)

ifeq ($(COVERAGE),1)
# qcc rejects gcc's --coverage driver flag; these two are what it means.
CFLAGS  += -fprofile-arcs -ftest-coverage
LDFLAGS += -fprofile-arcs
endif

ifeq ($(SAN),1)
# qcc does not add the sanitizer runtimes by itself.
CFLAGS  += -fsanitize=address,undefined -fno-omit-frame-pointer
LDFLAGS += -fsanitize=address,undefined -lasan -lubsan
endif

TARGETS := $(BUILD)/test_ringbuf
ifeq ($(GTEST),1)
QPP        ?= q++
GTEST_DIR  ?= $(HOME)/.cache/qtk/googletest
TARGETS    += $(BUILD)/gtest_ringbuf
endif

all: $(TARGETS)

$(BUILD)/%.o: %.c ringbuf.h | $(BUILD)
	$(QCC) $(CFLAGS) -c $< -o $@

$(BUILD)/test_ringbuf: $(BUILD)/ringbuf.o $(BUILD)/test_ringbuf.o
	$(QCC) $(LDFLAGS) -o $@ $^

$(BUILD)/gtest_ringbuf: gtest_ringbuf.cpp $(BUILD)/ringbuf.o
	$(QPP) $(CFLAGS) -std=gnu++17 -I$(GTEST_DIR)/googletest/include -o $@ $^ \
		$(LDFLAGS) -L$(GTEST_DIR)/qnx-$(VARIANT) -lgtest_main -lgtest -lregex

$(BUILD):
	mkdir -p $@

clean:
	rm -rf $(BUILD)

.PHONY: all clean
