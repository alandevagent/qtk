/* Leaks on purpose: one of three labels is never freed.
 * Used to show `qtk memcheck --fail-on-leak`. */
#include <stdio.h>
#include <stdlib.h>

#define NOINLINE __attribute__((noinline))

NOINLINE static char *make_label(int id) {
    char *label = malloc(32);

    if (label != NULL) {
        snprintf(label, 32, "sensor-%d", id);
    }
    return label;
}

int main(void) {
    for (int id = 0; id < 3; id++) {
        char *label = make_label(id);

        if (label == NULL) {
            return 1;
        }
        printf("%s\n", label);
        if (id != 1) {
            free(label); /* the label for id 1 is leaked */
        }
    }
    return 0;
}
