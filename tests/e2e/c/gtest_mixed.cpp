// GoogleTest program with one passing, one failing and one skipped test, for `qtk test`.
#include <gtest/gtest.h>

TEST(Mixed, Passes) { EXPECT_EQ(2 + 2, 4); }

TEST(Mixed, Fails) { EXPECT_EQ(2 + 2, 5) << "arithmetic on QNX"; }

TEST(Mixed, Skipped) { GTEST_SKIP() << "not on this target"; }
