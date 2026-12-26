/** @file
 * Matrix games: what to play when both sides choose at once.
 *
 * `u[r * cols + c]` is what the row player gets when it plays row r against
 * column c; the column player wants it small. Neither sees the other's
 * choice, so the best either can do is a mix: probabilities over its rows
 * (or columns) that promise the most whatever the other does. The search
 * tree (engine.c, "tree=") solves one at each pair of hidden choices, and
 * "engine solve" (tools/melee_engine/chase.py) the one above it.
 *
 * Regret matching, the "plus" form with alternating updates and an average
 * weighted by the round: each side keeps, for every choice, how much better
 * it would have done with it, never less than nothing, and plays its
 * choices in proportion; the average of what was played tends to the
 * equilibrium. How far it still is can be measured exactly (the `gap`: what
 * the two sides could gain between them by answering each other's mix), so
 * it stops as soon as that is small. No memory is allocated and nothing of
 * the game is read.
 */
#include <string.h>

#include "host.h"

#define CHECK_EVERY 25

/// The best a pure answer gets against each mix: `*low` what the row mix
/// is sure of, `*high` what the column mix holds the row player to.
static void bounds(const float* u, int rows, int cols, const float* p,
                   const float* q, float* low, float* high)
{
    for (int c = 0; c < cols; c++) {
        float v = 0.0F;
        for (int r = 0; r < rows; r++) {
            v += p[r] * u[r * cols + c];
        }
        if (c == 0 || v < *low) {
            *low = v;
        }
    }
    for (int r = 0; r < rows; r++) {
        float v = 0.0F;
        for (int c = 0; c < cols; c++) {
            v += q[c] * u[r * cols + c];
        }
        if (r == 0 || v > *high) {
            *high = v;
        }
    }
}

/// Regrets as a mix (evenly where there are none).
static void matched(const float* regret, int n, float* mix)
{
    float sum = 0.0F;
    for (int i = 0; i < n; i++) {
        sum += regret[i];
    }
    for (int i = 0; i < n; i++) {
        mix[i] = sum > 0.0F ? regret[i] / sum : 1.0F / (float) n;
    }
}

/// Solve `u` (rows by cols, HOST_NASH_MAX each at most) to within `eps`, or
/// `rounds` rounds. The mixes into `p` and `q`; returns the value the row
/// mix is sure of; `*gap` (if not NULL) how much is left between that and
/// what the column mix holds it to.
float host_nash(const float* u, int rows, int cols, int rounds, float eps,
                float* p, float* q, float* gap)
{
    float rp[HOST_NASH_MAX], rq[HOST_NASH_MAX]; /* regrets */
    float tp[HOST_NASH_MAX], tq[HOST_NASH_MAX]; /* totals, weighted */
    float x[HOST_NASH_MAX], y[HOST_NASH_MAX];   /* this round's mixes */
    float g[HOST_NASH_MAX];
    float low = 0.0F, high = 0.0F;

    if (rows < 1 || cols < 1 || rows > HOST_NASH_MAX || cols > HOST_NASH_MAX) {
        if (gap != NULL) {
            *gap = 0.0F;
        }
        return 0.0F;
    }
    memset(rp, 0, sizeof rp);
    memset(rq, 0, sizeof rq);
    memset(tp, 0, sizeof tp);
    memset(tq, 0, sizeof tq);
    matched(rq, cols, y);
    for (int k = 1; k <= rounds; k++) {
        float v = 0.0F;
        /* the rows, against the columns' last mix */
        matched(rp, rows, x);
        for (int r = 0; r < rows; r++) {
            g[r] = 0.0F;
            for (int c = 0; c < cols; c++) {
                g[r] += y[c] * u[r * cols + c];
            }
            v += x[r] * g[r];
        }
        for (int r = 0; r < rows; r++) {
            float w = rp[r] + g[r] - v;
            rp[r] = w > 0.0F ? w : 0.0F;
        }
        matched(rp, rows, x);
        /* the columns, against that */
        v = 0.0F;
        for (int c = 0; c < cols; c++) {
            g[c] = 0.0F;
            for (int r = 0; r < rows; r++) {
                g[c] += x[r] * u[r * cols + c];
            }
            v += y[c] * g[c];
        }
        for (int c = 0; c < cols; c++) {
            float w = rq[c] + v - g[c];
            rq[c] = w > 0.0F ? w : 0.0F;
        }
        matched(rq, cols, y);
        for (int r = 0; r < rows; r++) {
            tp[r] += (float) k * x[r];
        }
        for (int c = 0; c < cols; c++) {
            tq[c] += (float) k * y[c];
        }
        if (k % CHECK_EVERY == 0 || k == rounds) {
            matched(tp, rows, p);
            matched(tq, cols, q);
            bounds(u, rows, cols, p, q, &low, &high);
            if (high - low <= eps) {
                break;
            }
        }
    }
    if (gap != NULL) {
        *gap = high - low;
    }
    return low;
}

/// The same with something the row player does not know and the column
/// player does: which of `worlds` it is. `u` has the columns of every world
/// side by side (`cols[w]` of each, HOST_NASH_MAX in all), already times
/// the chance of their world: one mix of the rows for all of them, one of
/// the columns in each (`q`, side by side). The value is over all worlds.
float host_nash_worlds(const float* u, int rows, int worlds, const int* cols,
                       int rounds, float eps, float* p, float* q, float* gap)
{
    float rp[HOST_NASH_MAX], rq[HOST_NASH_MAX];
    float tp[HOST_NASH_MAX], tq[HOST_NASH_MAX];
    float x[HOST_NASH_MAX], y[HOST_NASH_MAX], g[HOST_NASH_MAX];
    float low = 0.0F, high = 0.0F;
    int all = 0;

    for (int w = 0; w < worlds; w++) {
        all += cols[w];
    }
    memset(rp, 0, sizeof rp);
    memset(rq, 0, sizeof rq);
    memset(tp, 0, sizeof tp);
    memset(tq, 0, sizeof tq);
    for (int w = 0, at = 0; w < worlds; at += cols[w++]) {
        matched(rq + at, cols[w], y + at);
    }
    for (int k = 1; k <= rounds; k++) {
        float v = 0.0F;
        matched(rp, rows, x);
        for (int r = 0; r < rows; r++) {
            g[r] = 0.0F;
            for (int c = 0; c < all; c++) {
                g[r] += y[c] * u[r * all + c];
            }
            v += x[r] * g[r];
        }
        for (int r = 0; r < rows; r++) {
            float d = rp[r] + g[r] - v;
            rp[r] = d > 0.0F ? d : 0.0F;
        }
        matched(rp, rows, x);
        for (int w = 0, at = 0; w < worlds; at += cols[w++]) {
            v = 0.0F;
            for (int c = at; c < at + cols[w]; c++) {
                g[c] = 0.0F;
                for (int r = 0; r < rows; r++) {
                    g[c] += x[r] * u[r * all + c];
                }
                v += y[c] * g[c];
            }
            for (int c = at; c < at + cols[w]; c++) {
                float d = rq[c] + v - g[c];
                rq[c] = d > 0.0F ? d : 0.0F;
            }
            matched(rq + at, cols[w], y + at);
        }
        for (int r = 0; r < rows; r++) {
            tp[r] += (float) k * x[r];
        }
        for (int c = 0; c < all; c++) {
            tq[c] += (float) k * y[c];
        }
        if (k % CHECK_EVERY == 0 || k == rounds) {
            matched(tp, rows, p);
            low = 0.0F;
            for (int w = 0, at = 0; w < worlds; at += cols[w++]) {
                float least = 0.0F;
                matched(tq + at, cols[w], q + at);
                for (int c = at; c < at + cols[w]; c++) {
                    v = 0.0F;
                    for (int r = 0; r < rows; r++) {
                        v += p[r] * u[r * all + c];
                    }
                    if (c == at || v < least) {
                        least = v;
                    }
                }
                low += least;
            }
            for (int r = 0; r < rows; r++) {
                v = 0.0F;
                for (int c = 0; c < all; c++) {
                    v += q[c] * u[r * all + c];
                }
                if (r == 0 || v > high) {
                    high = v;
                }
            }
            if (high - low <= eps) {
                break;
            }
        }
    }
    if (gap != NULL) {
        *gap = high - low;
    }
    return low;
}
