#include "ringbuf.h"

#include <stdlib.h>
#include <string.h>

int rb_init(ringbuf_t *rb, size_t capacity) {
    if (capacity == 0) {
        return -1;
    }
    rb->data = malloc(capacity);
    if (rb->data == NULL) {
        return -1;
    }
    rb->capacity = capacity;
    rb->head = 0;
    rb->count = 0;
    return 0;
}

void rb_free(ringbuf_t *rb) {
    free(rb->data);
    rb->data = NULL;
    rb->capacity = rb->head = rb->count = 0;
}

static size_t min_size(size_t a, size_t b) { return a < b ? a : b; }

size_t rb_write(ringbuf_t *rb, const void *src, size_t n) {
    const unsigned char *in = src;
    if (rb->capacity == 0) { /* freed buffer */
        return 0;
    }
    n = min_size(n, rb_space(rb));
    size_t tail = (rb->head + rb->count) % rb->capacity;
    size_t first = min_size(n, rb->capacity - tail);
    memcpy(rb->data + tail, in, first);
    memcpy(rb->data, in + first, n - first); /* wrap-around part, may be 0 bytes */
    rb->count += n;
    return n;
}

size_t rb_peek(const ringbuf_t *rb, void *dst, size_t n) {
    unsigned char *out = dst;
    n = min_size(n, rb->count);
    size_t first = min_size(n, rb->capacity - rb->head);
    memcpy(out, rb->data + rb->head, first);
    memcpy(out + first, rb->data, n - first);
    return n;
}

size_t rb_skip(ringbuf_t *rb, size_t n) {
    n = min_size(n, rb->count);
    if (n == 0) { /* also avoids % 0 on a freed buffer */
        return 0;
    }
    rb->head = (rb->head + n) % rb->capacity;
    rb->count -= n;
    if (rb->count == 0) {
        rb->head = 0; /* keeps later writes contiguous */
    }
    return n;
}

size_t rb_read(ringbuf_t *rb, void *dst, size_t n) {
    n = rb_peek(rb, dst, n);
    return rb_skip(rb, n);
}

size_t rb_size(const ringbuf_t *rb) { return rb->count; }

size_t rb_space(const ringbuf_t *rb) { return rb->capacity - rb->count; }

bool rb_empty(const ringbuf_t *rb) { return rb->count == 0; }

bool rb_full(const ringbuf_t *rb) { return rb->count == rb->capacity; }

void rb_clear(ringbuf_t *rb) { rb->head = rb->count = 0; }

int rb_resize(ringbuf_t *rb, size_t capacity) {
    if (capacity == 0 || capacity < rb->count) {
        return -1;
    }
    unsigned char *data = malloc(capacity);
    if (data == NULL) {
        return -1;
    }
    size_t count = rb_peek(rb, data, rb->count);
    free(rb->data);
    rb->data = data;
    rb->capacity = capacity;
    rb->head = 0;
    rb->count = count;
    return 0;
}
