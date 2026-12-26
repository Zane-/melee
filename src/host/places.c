/*
 * Where in its file a native object of an archive is, remembered
 * (archive.c, host_dat_element). A file of its own because its table must
 * not be among the statics a snapshot or a rollback puts back
 * (tools/native_build.py, GAME_STATE_HOST): put back with every line the
 * engine tries, it forgot what it had learned each time, and the search it
 * saves was made again. Nothing in the game depends on what is in it: a
 * place is asked of the archive again before it is used.
 */
#include "places.h"

#include <stddef.h>

#define PLACES 16384 /* a power of two */
#define PROBES 8     /* slots looked at for one object */

static struct HostPlace places[PLACES];

struct HostPlace* host_dat_place(const void* native)
{
    uint32_t home = (uint32_t) ((uintptr_t) native >> 2) * 2654435761u >> 18;

    for (uint32_t i = 0; i < PROBES; i++) {
        struct HostPlace* p = &places[(home + i) & (PLACES - 1)];
        if (p->native == native || p->native == NULL) {
            return p;
        }
    }
    return &places[home];
}
