#ifndef MELEE_HOST_PLACES_H
#define MELEE_HOST_PLACES_H

#include <stdint.h>

/// A native object's place: the archive's slot and its key in there.
struct HostPlace {
    const void* native;
    int archive;
    uint64_t key;
};

/// The entry kept for `native`: its own, or one to be written over (its
/// `native` is then another's, or NULL).
struct HostPlace* host_dat_place(const void* native);

#endif
