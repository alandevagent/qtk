/* Never finishes: for testing qtk's on-target timeout. */
#include <stdio.h>
#include <unistd.h>

int main(void) {
    puts("hanging");
    fflush(stdout);
    for (;;) {
        sleep(1);
    }
}
