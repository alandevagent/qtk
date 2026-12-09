/* Tests for ringbuf. Exit code 0 when every check passes, 1 otherwise.
 * Usage: test_ringbuf [--quick]   (--quick skips the wrap-around and resize tests,
 * which is how the coverage demo shows `qtk cov report --fail-under` catching a drop.)
 */
#include <stdio.h>
#include <string.h>

#include "ringbuf.h"

static int failures;
static int checks;

#define CHECK(cond)                                                     \
    do {                                                                \
        checks++;                                                       \
        if (!(cond)) {                                                  \
            failures++;                                                 \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);      \
        }                                                               \
    } while (0)

static void test_init_rejects_zero(void) {
    ringbuf_t rb;
    CHECK(rb_init(&rb, 0) == -1);
}

static void test_write_then_read(void) {
    ringbuf_t rb;
    char out[8] = {0};
    CHECK(rb_init(&rb, 8) == 0);
    CHECK(rb_empty(&rb));
    CHECK(rb_write(&rb, "abc", 3) == 3);
    CHECK(rb_size(&rb) == 3 && rb_space(&rb) == 5);
    CHECK(rb_read(&rb, out, sizeof out) == 3);
    CHECK(memcmp(out, "abc", 3) == 0);
    CHECK(rb_empty(&rb));
    rb_free(&rb);
}

static void test_full_buffer_takes_partial_write(void) {
    ringbuf_t rb;
    CHECK(rb_init(&rb, 4) == 0);
    CHECK(rb_write(&rb, "abcdef", 6) == 4);
    CHECK(rb_full(&rb));
    CHECK(rb_write(&rb, "x", 1) == 0);
    rb_clear(&rb);
    CHECK(rb_empty(&rb));
    rb_free(&rb);
}

static void test_wrap_around(void) {
    ringbuf_t rb;
    char out[8] = {0};
    CHECK(rb_init(&rb, 5) == 0);
    CHECK(rb_write(&rb, "abcd", 4) == 4);
    CHECK(rb_skip(&rb, 3) == 3); /* head now at 3 */
    CHECK(rb_write(&rb, "efgh", 4) == 4); /* wraps */
    CHECK(rb_peek(&rb, out, 5) == 5);
    CHECK(memcmp(out, "defgh", 5) == 0);
    CHECK(rb_read(&rb, out, 2) == 2 && memcmp(out, "de", 2) == 0);
    CHECK(rb_size(&rb) == 3);
    rb_free(&rb);
}

static void test_resize_keeps_bytes(void) {
    ringbuf_t rb;
    char out[8] = {0};
    CHECK(rb_init(&rb, 4) == 0);
    CHECK(rb_write(&rb, "abcd", 4) == 4);
    CHECK(rb_skip(&rb, 2) == 2);
    CHECK(rb_write(&rb, "ef", 2) == 2); /* wrapped */
    CHECK(rb_resize(&rb, 2) == -1);     /* too small */
    CHECK(rb_resize(&rb, 0) == -1);
    CHECK(rb_resize(&rb, 8) == 0);
    CHECK(rb_space(&rb) == 4);
    CHECK(rb_read(&rb, out, 8) == 4 && memcmp(out, "cdef", 4) == 0);
    rb_free(&rb);
    CHECK(rb_write(&rb, "x", 1) == 0); /* freed buffer takes nothing */
    CHECK(rb_skip(&rb, 1) == 0);
}

int main(int argc, char **argv) {
    int quick = argc > 1 && strcmp(argv[1], "--quick") == 0;
    test_init_rejects_zero();
    test_write_then_read();
    test_full_buffer_takes_partial_write();
    if (!quick) {
        test_wrap_around();
        test_resize_keeps_bytes();
    }
    printf("%d checks, %d failed%s\n", checks, failures, quick ? " (quick)" : "");
    return failures ? 1 : 0;
}
