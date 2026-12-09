// Catch2 (v2, single header) program with one passing and one failing test, for `qtk test`.
#define CATCH_CONFIG_MAIN
#include <catch2/catch.hpp>

TEST_CASE("passes", "[mixed]") { REQUIRE(2 + 2 == 4); }

TEST_CASE("fails", "[mixed]") { REQUIRE(2 + 2 == 5); }
