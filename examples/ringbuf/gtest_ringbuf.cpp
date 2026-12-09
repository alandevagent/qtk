// GoogleTest version of the ring buffer tests, for `qtk test` (make GTEST=1).
#include <gtest/gtest.h>

#include <cstring>

extern "C" {
#include "ringbuf.h"
}

class RingBuf : public ::testing::Test {
protected:
    void SetUp() override { ASSERT_EQ(rb_init(&rb, 8), 0); }
    void TearDown() override { rb_free(&rb); }
    ringbuf_t rb{};
};

TEST_F(RingBuf, StartsEmpty) {
    EXPECT_EQ(rb_size(&rb), 0u);
    EXPECT_EQ(rb_space(&rb), 8u);
}

TEST_F(RingBuf, WritesAndReadsBack) {
    char out[8] = {};
    EXPECT_EQ(rb_write(&rb, "abc", 3), 3u);
    EXPECT_EQ(rb_read(&rb, out, sizeof out), 3u);
    EXPECT_EQ(std::memcmp(out, "abc", 3), 0);
}

TEST_F(RingBuf, StopsWhenFull) {
    EXPECT_EQ(rb_write(&rb, "0123456789", 10), 8u);
    EXPECT_EQ(rb_space(&rb), 0u);
}

TEST_F(RingBuf, WrapsAround) {
    char out[8] = {};
    rb_write(&rb, "012345", 6);
    rb_read(&rb, out, 4);
    EXPECT_EQ(rb_write(&rb, "6789ab", 6), 6u);
    EXPECT_EQ(rb_read(&rb, out, 8), 8u);
    EXPECT_EQ(std::memcmp(out, "456789ab", 8), 0);
}
