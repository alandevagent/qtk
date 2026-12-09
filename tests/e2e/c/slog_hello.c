/* Writes one WARNING entry to the QNX system log (slog2) so tests can watch `qtk logs -f`.
 * Build: qcc -Vgcc_ntox86_64 -o slog_hello slog_hello.c -lslog2
 * Usage: slog_hello <message>
 */
#include <stdio.h>
#include <sys/slog2.h>
#include <unistd.h>

int main(int argc, char **argv) {
    slog2_buffer_set_config_t config = {0};
    slog2_buffer_t buffer;

    config.num_buffers = 1;
    config.buffer_set_name = "qtk_test";
    config.verbosity_level = SLOG2_DEBUG2;
    config.buffer_config[0].buffer_name = "main";
    config.buffer_config[0].num_pages = 1;
    if (slog2_register(&config, &buffer, 0) == -1) {
        perror("slog2_register");
        return 1;
    }
    slog2f(buffer, 0, SLOG2_WARNING, "%s", argc > 1 ? argv[1] : "hello from qtk");
    /* Exiting at once sometimes left no entry on our QNX 8.0 VM (seen with plain slog2info,
     * not only through qtk); staying alive briefly made every entry appear. */
    sleep(1);
    return 0;
}
