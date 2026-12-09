/* Memory and arithmetic bugs on purpose, picked by the first argument.
 * Build with SAN=1 and run with `qtk sanitize`:
 *   uaf       read from freed memory            (AddressSanitizer)
 *   overflow  write one byte past a heap block  (AddressSanitizer)
 *   signed    signed integer overflow           (UndefinedBehaviorSanitizer)
 *   ok        nothing wrong */
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NOINLINE __attribute__((noinline))

NOINLINE static char read_after_free(void) {
    char *buffer = malloc(16);

    strcpy(buffer, "hello");
    free(buffer);
    return buffer[0];
}

NOINLINE static void write_past_end(size_t size) {
    char *buffer = malloc(size);

    buffer[size] = 'x';
    free(buffer);
}

NOINLINE static int add_one(int value) {
    return value + 1;
}

int main(int argc, char **argv) {
    const char *mode = argc > 1 ? argv[1] : "ok";

    if (strcmp(mode, "uaf") == 0) {
        printf("read %c\n", read_after_free());
    } else if (strcmp(mode, "overflow") == 0) {
        write_past_end(8);
    } else if (strcmp(mode, "signed") == 0) {
        printf("%d\n", add_one(INT_MAX));
    }
    puts("done");
    return 0;
}
