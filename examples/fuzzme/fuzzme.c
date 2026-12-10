/*
 * fuzzme: a small record parser with one planted bug, for trying `qtk fuzz`.
 *
 * An input is 'R', a kind byte, a length byte and that many name bytes. Records of kind 'n'
 * copy the name without checking it fits: a stack buffer overflow that AFL++ finds within
 * seconds and AddressSanitizer reports.
 */
#include <stddef.h>
#include <stdint.h>
#include <string.h>

struct record {
    char name[16];
    uint8_t kind;
};

static int parse(const uint8_t *data, size_t size, struct record *out) {
    if (size < 3 || data[0] != 'R')
        return -1;
    out->kind = data[1];
    size_t len = data[2];
    if (len > size - 3)
        return -1;
    if (out->kind != 'n' && len > sizeof out->name)
        return -1;
    memcpy(out->name, data + 3, len); /* BUG: kind 'n' skips the size check above */
    return 0;
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
    struct record r;
    return parse(data, size, &r) < 0 ? 0 : 0;
}
