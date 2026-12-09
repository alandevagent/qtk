// A CppUTest program with a pass, a failure and an ignored test, used to capture CppUTest's
// real JUnit and console output on QNX (tests/fixtures/cpputest_*).
#include "CppUTest/CommandLineTestRunner.h"
#include "CppUTest/TestHarness.h"

static int add(int a, int b) { return a + b; }

TEST_GROUP(Math){};

TEST(Math, AddsSmallNumbers) { LONGS_EQUAL(5, add(2, 3)); }

TEST(Math, CatchesAWrongExpectation) { LONGS_EQUAL(6, add(2, 3)); }

IGNORE_TEST(Math, NotReadyYet) { FAIL("not run"); }

int main(int argc, char** argv) { return CommandLineTestRunner::RunAllTests(argc, argv); }
