/**
 * Which processor cores the game may run on.
 *
 * Some processors have fast cores and efficiency cores. The game's drawing
 * takes 12 ms of a frame's 16.7 on a fast one and 21 on an efficiency one,
 * and beside copies of the game that think (engine.c) the system moved it
 * there two thirds of the time: one frame in seven was late while they did
 * (docs/ai/melee-engine.md). So the window build keeps to the fast cores,
 * and a forked copy has them all back.
 *
 * The system says which are which (Linux on Intel:
 * /sys/devices/cpu_core/cpus). Nothing is done where it does not, on
 * Windows, where the process was already kept to some cores by whoever
 * started it (taskset, a container), or with MELEE_ALL_CORES set.
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "host.h"

#ifdef __linux__
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static cpu_set_t before; ///< the cores the process had
static int kept;         ///< it is kept to the fast ones

/// A list of cores as the system writes one ("0-3,8,10-11"). 0: none, or
/// not a list.
static int read_list(const char* path, cpu_set_t* set)
{
    char text[1024], *p = text;
    FILE* f = fopen(path, "r");
    CPU_ZERO(set);
    if (f == NULL) {
        return 0;
    }
    if (fgets(text, sizeof text, f) == NULL) {
        text[0] = '\0';
    }
    fclose(f);
    while (*p != '\0' && *p != '\n') {
        char* end;
        long first = strtol(p, &end, 10), last = first;
        if (end == p) {
            return 0;
        }
        if (*end == '-') {
            p = end + 1;
            last = strtol(p, &end, 10);
            if (end == p) {
                return 0;
            }
        }
        if (first < 0 || last < first || last >= CPU_SETSIZE) {
            return 0;
        }
        for (long i = first; i <= last; i++) {
            CPU_SET(i, set);
        }
        p = *end == ',' ? end + 1 : end;
    }
    return CPU_COUNT(set);
}

/// Called before the window is made: the threads that draw (the graphics
/// library's and the driver's) are kept to the cores of the thread that
/// makes them.
void host_cores_fast(void)
{
    cpu_set_t fast, online;
    const char* off = getenv("MELEE_ALL_CORES");
    if (kept || (off != NULL && off[0] != '\0' && strcmp(off, "0") != 0)) {
        return;
    }
    if (!read_list("/sys/devices/cpu_core/cpus", &fast) ||
        !read_list("/sys/devices/system/cpu/online", &online) ||
        sched_getaffinity(0, sizeof before, &before) != 0 ||
        !CPU_EQUAL(&before, &online))
    {
        return;
    }
    CPU_AND(&fast, &fast, &online);
    if (CPU_COUNT(&fast) == 0 || CPU_EQUAL(&fast, &online)) {
        return;
    }
    if (sched_setaffinity(0, sizeof fast, &fast) == 0) {
        kept = 1;
        host_log("kept to the processor's %d fast cores of %d",
                 CPU_COUNT(&fast), CPU_COUNT(&online));
    }
}

/// In a forked copy: every core the game had before.
void host_cores_all(void)
{
    if (kept && sched_setaffinity(0, sizeof before, &before) == 0) {
        kept = 0;
    }
}
#else
void host_cores_fast(void) {}
void host_cores_all(void) {}
#endif
