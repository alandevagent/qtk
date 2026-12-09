/* A byte ring buffer: the small C library qtk's coverage demo measures on QNX. */
#ifndef RINGBUF_H
#define RINGBUF_H

#include <stdbool.h>
#include <stddef.h>

typedef struct {
    unsigned char *data;
    size_t capacity;
    size_t head;  /* next byte to read */
    size_t count; /* bytes stored */
} ringbuf_t;

/* 0 on success; -1 if capacity is 0 or memory is short. */
int rb_init(ringbuf_t *rb, size_t capacity);
void rb_free(ringbuf_t *rb);

/* Bytes actually written/read; less than n when the buffer fills/empties. */
size_t rb_write(ringbuf_t *rb, const void *src, size_t n);
size_t rb_read(ringbuf_t *rb, void *dst, size_t n);
/* Like rb_read but leaves the bytes in the buffer. */
size_t rb_peek(const ringbuf_t *rb, void *dst, size_t n);
/* Drops up to n bytes; returns how many were dropped. */
size_t rb_skip(ringbuf_t *rb, size_t n);

size_t rb_size(const ringbuf_t *rb);
size_t rb_space(const ringbuf_t *rb);
bool rb_empty(const ringbuf_t *rb);
bool rb_full(const ringbuf_t *rb);
void rb_clear(ringbuf_t *rb);

/* Changes capacity keeping the stored bytes; -1 if they would not fit or memory is short. */
int rb_resize(ringbuf_t *rb, size_t capacity);

#endif
