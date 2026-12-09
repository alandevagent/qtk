# Build the ringbuf test for a QNX 8.0 target with qcc (source qnxsdp-env.sh first).
#   make                 normal build
#   make COVERAGE=1      instrumented build for `qtk cov run` / `qtk cov report`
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

all: $(BUILD)/test_ringbuf

$(BUILD)/%.o: %.c ringbuf.h | $(BUILD)
	$(QCC) $(CFLAGS) -c $< -o $@

$(BUILD)/test_ringbuf: $(BUILD)/ringbuf.o $(BUILD)/test_ringbuf.o
	$(QCC) $(LDFLAGS) -o $@ $^

$(BUILD):
	mkdir -p $@

clean:
	rm -rf $(BUILD)

.PHONY: all clean
