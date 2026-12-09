/* Crashes on purpose: a NULL packet is dereferenced three calls deep.
 * Used to show `qtk test`, `qtk bugreport --binary` and `qtk backtrace`. */
#include <stdio.h>

#define NOINLINE __attribute__((noinline))

NOINLINE static int parse_header(const char *packet) {
    return packet[0] == 'Q'; /* packet is NULL when no argument is given */
}

NOINLINE static int handle_packet(const char *packet) {
    return parse_header(packet) ? 0 : 1;
}

int main(int argc, char **argv) {
    const char *packet = argc > 1 ? argv[1] : NULL;

    puts("handling packet");
    fflush(stdout);
    return handle_packet(packet);
}
