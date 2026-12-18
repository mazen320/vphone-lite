#pragma once

// All times in seconds. Lane 0 is outside. Gates cross the player at twelve o'clock.
enum { GateCount = 20, GateSpacing = 12, RingSlots = 4, LastBin = 2000 };
typedef struct {
    double elapsed, from, switched;
    int lane, passed, score;
} OrbitRound;

static inline int goldLane(int index) {
    static const unsigned char sequence[GateCount] = {
        0, 1, 1, 0, 1, 0, 0, 1, 0, 1, 1, 1, 0, 0, 1, 0, 1, 0, 0, 1
    };
    return sequence[index];
}

static inline double crossing(int index) {
    return (index + 1) * GateSpacing / 10.0;
}

static inline double playerAt(const OrbitRound *game, double at) {
    double t = (at - game->switched) / 0.16;
    if (t >= 1.0) return game->lane;
    double eased = t * t * (3.0 - 2.0 * t);
    return game->from + (game->lane - game->from) * eased;
}

static inline void advanceRound(OrbitRound *game, double at) {
    if (at < game->elapsed) return;
    const double end = crossing(GateCount - 1);
    game->elapsed = at > end ? end : at;
    while (game->passed < GateCount && crossing(game->passed) <= game->elapsed) {
        int i = game->passed++;
        game->score += (playerAt(game, crossing(i)) >= 0.5) == goldLane(i);
    }
}

static inline void switchLane(OrbitRound *game, double at) {
    // Score past crossings before applying this input, even between slow callbacks.
    advanceRound(game, at);
    if (game->passed == GateCount) return;
    game->from = playerAt(game, game->elapsed);
    game->switched = game->elapsed;
    game->lane ^= 1;
}

typedef struct {
    double seconds;
    unsigned bins[LastBin + 1], samples, slow;
} OrbitStats;

static inline void recordGap(OrbitStats *stats, double seconds) {
    if (seconds <= 0) return;
    unsigned bin = seconds >= LastBin / 1000.0 ? LastBin : (unsigned)(seconds * 1000.0);
    if (bin < LastBin && bin < seconds * 1000.0) ++bin;
    ++stats->bins[bin];
    ++stats->samples;
    stats->seconds += seconds;
    if (seconds > 0.05) ++stats->slow;
}

static inline unsigned p95ms(const OrbitStats *stats) {
    unsigned n = 0;
    for (unsigned i = 0; i < LastBin; ++i) {
        n += stats->bins[i];
        if (n * 20 >= stats->samples * 19) return i;
    }
    return LastBin;
}
