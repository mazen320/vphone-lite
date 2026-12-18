#include "OrbitLogic.h"

#define CHECK(condition) do { if (!(condition)) return __LINE__; } while (0)
int main(void) {
    OrbitRound idle = {0};
    advanceRound(&idle, 100);
    CHECK(idle.elapsed == 24 && idle.passed == 20 && idle.score == 10);
    OrbitRound perfect = {0};
    for (int i = 0; i < GateCount; ++i) {
        if (perfect.lane != goldLane(i)) switchLane(&perfect, crossing(i) - 0.25);
        advanceRound(&perfect, crossing(i));
        CHECK(perfect.score == i + 1);
    }
    OrbitRound edge = {0};
    switchLane(&edge, 1.25);
    CHECK(edge.score == 1 && edge.passed == 1);
    switchLane(&edge, 1.33);
    CHECK(edge.from > 0.49 && edge.from < 0.51 && edge.lane == 0);
    advanceRound(&edge, 2.45);
    CHECK(edge.score == 1 && edge.passed == 2);
    advanceRound(&edge, 2);
    CHECK(edge.elapsed == 2.45);
    OrbitStats stats = {0};
    for (int i = 0; i < 19; ++i) recordGap(&stats, 1.0 / 60);
    recordGap(&stats, 0.08);
    CHECK(stats.slow == 1 && stats.samples == 20 && p95ms(&stats) == 17);
    recordGap(&stats, 2.55);
    CHECK(stats.slow == 2 && p95ms(&stats) == 80);
    return 0;
}
