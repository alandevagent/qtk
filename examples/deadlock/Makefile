# Programs that deadlock on purpose, for trying `qtk ps --blocked`.
#   make      builds deadlock_server, deadlock_client and mutex_abba in build/
# Needs QNX SDP 8.0: source qnxsdp-env.sh first.
VARIANT ?= gcc_ntox86_64
CC := qcc -V$(VARIANT)
CFLAGS := -Wall -Wextra -O0 -g
BUILD ?= build

PROGRAMS := deadlock_server deadlock_client mutex_abba

all: $(addprefix $(BUILD)/,$(PROGRAMS))

$(BUILD)/%: %.c
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) -o $@ $<

clean:
	rm -rf build

.PHONY: all clean
