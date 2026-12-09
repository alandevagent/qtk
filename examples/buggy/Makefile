# Programs with deliberate bugs, for trying qtk's test, memcheck, sanitize and backtrace commands.
#   make            plain debug builds in build/
#   make SAN=1      AddressSanitizer + UndefinedBehaviorSanitizer builds in build-san/
# Needs QNX SDP 8.0: source qnxsdp-env.sh first.
VARIANT ?= gcc_ntox86_64
CC := qcc -V$(VARIANT)
CFLAGS := -Wall -Wextra -O0 -g

ifeq ($(SAN),1)
BUILD ?= build-san
CFLAGS += -fsanitize=address,undefined -fno-omit-frame-pointer
LDFLAGS += -fsanitize=address,undefined -lasan -lubsan
else
BUILD ?= build
endif

PROGRAMS := crashy leaky overflow

all: $(addprefix $(BUILD)/,$(PROGRAMS))

$(BUILD)/%: %.c
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)

clean:
	rm -rf build build-san

.PHONY: all clean
