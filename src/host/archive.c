/** @file
 * The game's archive loader on the generated readers.
 *
 * Upstream's adapter (tools/dat-cli/native/src/hsd.c) converts an archive's
 * data to native objects only for symbols the game looks up with a type
 * (HSD_ArchiveGetPublicAs). Most of the game loads symbols without one
 * (lbArchive_LoadSymbols and friends, through HSD_ArchiveGetPublicAddress)
 * and would get the file's big-endian bytes. This version gives those the
 * type the schema records for the symbol's name, so every lookup returns
 * converted data. It replaces that adapter in the link.
 */
#include "host.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/mman.h>
#include <unistd.h>

#include "melee_dat.h"
#include "places.h"

#include <dat/reader-internal.h>
#include <sysdolphin/baselib/archive.h>

static uint32_t be32(const u8* p)
{
    return (uint32_t) p[0] << 24 | (uint32_t) p[1] << 16 |
           (uint32_t) p[2] << 8 | p[3];
}

/* --- symbol name -> the schema's roots of that name ---------------------- */

typedef struct NameEntry {
    const char* name;
    const DatRoot* root;
    const DatFileRoots* file;
    struct NameEntry* next; ///< another root of the same name
} NameEntry;

static NameEntry** name_table;
static uint32_t name_mask;

static uint32_t hash(const char* s)
{
    uint32_t h = 2166136261u;
    while (*s) {
        h = (h ^ (uint8_t) *s++) * 16777619u;
    }
    return h;
}

static void build_names(void)
{
    uint32_t count = 0, size = 1024;
    const DatSchema* s = &melee_dat_schema;

    for (uint32_t i = 0; i < s->nmodules; i++) {
        for (uint32_t j = 0; j < s->modules[i].nfiles; j++) {
            count += s->modules[i].files[j].nroots;
        }
    }
    while (size < count * 2) {
        size *= 2;
    }
    name_mask = size - 1;
    name_table = calloc(size, sizeof *name_table);
    for (uint32_t i = 0; i < s->nmodules; i++) {
        for (uint32_t j = 0; j < s->modules[i].nfiles; j++) {
            const DatFileRoots* f = &s->modules[i].files[j];
            for (uint32_t k = 0; k < f->nroots; k++) {
                NameEntry* e;
                uint32_t at;
                if (f->roots[k].alias) {
                    continue;
                }
                e = malloc(sizeof *e);
                e->name = f->roots[k].name;
                e->root = &f->roots[k];
                e->file = f;
                e->next = NULL;
                at = hash(e->name) & name_mask;
                while (name_table[at] != NULL &&
                       strcmp(name_table[at]->name, e->name) != 0)
                {
                    at = (at + 1) & name_mask;
                }
                e->next = name_table[at];
                name_table[at] = e;
            }
        }
    }
}

static const NameEntry* find_name(const char* name)
{
    uint32_t at;
    if (name_table == NULL) {
        build_names();
    }
    at = hash(name) & name_mask;
    while (name_table[at] != NULL) {
        if (strcmp(name_table[at]->name, name) == 0) {
            return name_table[at];
        }
        at = (at + 1) & name_mask;
    }
    return NULL;
}

/* --- which file each open archive came from ------------------------------ */

#define MAX_OPEN 512
static struct Open {
    DatArchive* native;
    char file[64];
    const uint8_t* src; ///< the buffer it was parsed from
    size_t size;
    /// Converted object -> its offset in the file, made the first time one
    /// is asked for (find_native): the readers only keep the other way.
    uintptr_t* back_ptr;
    uint32_t* back_off;
    size_t back_cap;
} open_archives[MAX_OPEN];

/// The offset in an archive's file of one of its converted objects.
/// Animation archives are opened and closed at every change of animation,
/// and a model's palettes are asked about every frame: walking every
/// object of every open archive for each (as this once did) cost a frame
/// in three its whole time.
static int find_native(struct Open* o, const void* native, uint32_t* offset)
{
    const DatArchive* a = o->native;
    uintptr_t want = (uintptr_t) native;
    size_t at;

    if (o->back_ptr == NULL) {
        size_t n = 0, cap = 16;
        for (size_t k = 0; k < a->natives.cap; k++) {
            n += a->natives.keys[k] != UINT64_MAX;
        }
        while (cap < n * 2) {
            cap <<= 1;
        }
        o->back_ptr = calloc(cap, sizeof *o->back_ptr);
        o->back_off = calloc(cap, sizeof *o->back_off);
        if (o->back_ptr == NULL || o->back_off == NULL) {
            host_fatal("out of memory for an archive's index");
        }
        o->back_cap = cap;
        for (size_t k = 0; k < a->natives.cap; k++) {
            uintptr_t p = (uintptr_t) a->natives.values[k];
            if (a->natives.keys[k] == UINT64_MAX || p == 0) {
                continue;
            }
            at = (p * 2654435761u >> 4) & (cap - 1);
            while (o->back_ptr[at] != 0 && o->back_ptr[at] != p) {
                at = (at + 1) & (cap - 1);
            }
            if (o->back_ptr[at] == 0) {
                o->back_ptr[at] = p;
                o->back_off[at] = (uint32_t) (a->natives.keys[k] >> 32);
            }
        }
    }
    at = (want * 2654435761u >> 4) & (o->back_cap - 1);
    while (o->back_ptr[at] != 0) {
        if (o->back_ptr[at] == want) {
            *offset = o->back_off[at];
            return 1;
        }
        at = (at + 1) & (o->back_cap - 1);
    }
    return 0;
}

static const char* base_name(const char* path)
{
    const char* slash = strrchr(path, '/');
    return slash ? slash + 1 : path;
}

static void close_slot(int i)
{
    DatArchive* native = open_archives[i].native;
    open_archives[i].native = NULL;
    free(open_archives[i].back_ptr);
    free(open_archives[i].back_off);
    open_archives[i].back_ptr = NULL;
    open_archives[i].back_off = NULL;
    host_particles_forget(native->archive->data, native->archive->size);
#ifdef HOST_WINDOW
    host_window_forget(native->archive->data, native->archive->size);
#endif
    dat_close(native);
}

/// On the console an archive is the buffer it was read into: reading
/// something else into that buffer ends it. Here its converted objects are
/// separate, so they are released when the buffer is parsed again (a
/// fighter's animation buffer is, at every change of animation, into an
/// archive struct on the stack that nothing ever frees).
static void end_overlapping(const uint8_t* src, size_t size)
{
    for (int i = 0; i < MAX_OPEN; i++) {
        if (open_archives[i].native != NULL &&
            src < open_archives[i].src + open_archives[i].size &&
            open_archives[i].src < src + size)
        {
            close_slot(i);
        }
    }
}

static void note_open(DatArchive* native, const void* src, size_t size)
{
    const char* path = host_disc_origin(src, NULL);
    for (int i = 0; i < MAX_OPEN; i++) {
        if (open_archives[i].native == NULL) {
            open_archives[i].native = native;
#ifdef HOST_WINDOW
            host_window_opened();
#endif
            open_archives[i].src = src;
            open_archives[i].size = size;
            snprintf(open_archives[i].file, sizeof open_archives[i].file,
                     "%s", path ? base_name(path) : "");
            return;
        }
    }
    host_fatal("too many archives open");
}

static const char* file_of(const DatArchive* native)
{
    for (int i = 0; i < MAX_OPEN; i++) {
        if (open_archives[i].native == native) {
            return open_archives[i].file;
        }
    }
    return "";
}

/// Whether it was still open.
static int note_close(const DatArchive* native)
{
    for (int i = 0; i < MAX_OPEN; i++) {
        if (open_archives[i].native == native) {
            close_slot(i);
            return 1;
        }
    }
    return 0;
}

/* --- types that stay in disc order -----------------------------------------
 * A type marked PPC_LAYOUT (src/Runtime/platform.h) is read by the game in
 * the console's bit and byte order, so the bytes of the file are already its
 * memory. The readers would store its integers in host order; for these
 * types their conversion is replaced by a copy. The names come from the
 * headers (tools/native_build.py writes the list).
 */
extern const char* const host_ppc_layout_names[];

#define RAW_COPY(n)                                                           \
    static void raw_copy_##n(DatArchive* a, uint32_t offset, void* native)    \
    {                                                                         \
        memcpy(native, a->archive->data + offset, n);                         \
    }
RAW_COPY(1)
RAW_COPY(2)
RAW_COPY(4)
RAW_COPY(8)

/// The descriptors are constants: unprotect one to patch it.
static DatType* patchable(const DatType* t)
{
    long page = sysconf(_SC_PAGESIZE);
    uintptr_t start = (uintptr_t) t & ~(uintptr_t) (page - 1);
    uintptr_t end = (uintptr_t) (t + 1);
    mprotect((void*) start, end - start, PROT_READ | PROT_WRITE);
    return (DatType*) t;
}

/* --- numbers a header calls bytes ------------------------------------------
 * Yoshi's attributes are read through two structs. The one the readers
 * convert by (_ftYoshiAttributes) has bytes from 0xEC to 0x113 (pad_xEC);
 * his egg throw reads ten floats there through the other (ftYs_DatAttrs).
 * Left as the file's big-endian bytes they were garbage: the egg left at
 * 7e7 units a frame, spinning so fast (1e23) that the game could loop for
 * ever on its angle (it_80271830). So these words are converted after the
 * rest. The other fighters' attributes have such gaps too (the Ice
 * Climbers', Jigglypuff's, Link's), which nothing in the game reads.
 */
#define YOSHI_WORDS 0xEC
#define YOSHI_WORDS_END 0x114

static void (*yoshi_convert)(DatArchive*, uint32_t, void*);
static void (*yoshi_read)(DatArchive*, uint32_t, void*, const DatParent*);

static void yoshi_words(DatArchive* a, uint32_t offset, void* native)
{
    if (native == NULL ||
        (uint64_t) offset + YOSHI_WORDS_END > a->archive->size)
    {
        return;
    }
    for (int i = YOSHI_WORDS; i < YOSHI_WORDS_END; i += 4) {
        uint32_t word = be32(a->archive->data + offset + i);
        memcpy((char*) native + i, &word, 4);
    }
}

static void yoshi_convert_words(DatArchive* a, uint32_t offset, void* native)
{
    yoshi_convert(a, offset, native);
    yoshi_words(a, offset, native);
}

static void yoshi_read_words(DatArchive* a, uint32_t offset, void* native,
                             const DatParent* parent)
{
    yoshi_read(a, offset, native, parent);
    yoshi_words(a, offset, native);
}

static void convert_byte_gaps(void)
{
    const DatType* t =
        melee_dat_schema.types[DAT_TYPE_struct__ftYoshiAttributes];
    DatType* w;
    /* (a host with another layout would need other offsets) */
    if (t->size != t->native_size) {
        host_fatal("Yoshi's attributes: 0x%X bytes here, 0x%X on the disc",
                   (unsigned) t->native_size, (unsigned) t->size);
    }
    w = patchable(t);
    yoshi_convert = t->convert;
    yoshi_read = t->read;
    w->convert = yoshi_convert_words;
    w->read = yoshi_read_words;
}

static void keep_disc_order(void)
{
    static int done;
    const DatSchema* s = &melee_dat_schema;

    if (done) {
        return;
    }
    done = 1;
    convert_byte_gaps();
    for (uint32_t i = 1; i < s->ntypes; i++) {
        DatType* t = (DatType*) s->types[i];
        void (*copy)(DatArchive*, uint32_t, void*);
        if (t == NULL || t->name == NULL ||
            (t->kind != DAT_KIND_UNION && t->kind != DAT_KIND_STRUCT))
        {
            continue;
        }
        copy = t->size == 1   ? raw_copy_1
               : t->size == 2 ? raw_copy_2
               : t->size == 4 ? raw_copy_4
               : t->size == 8 ? raw_copy_8
                              : NULL;
        for (int n = 0; copy != NULL && host_ppc_layout_names[n] != NULL; n++)
        {
            if (strcmp(host_ppc_layout_names[n], t->name) == 0) {
                patchable(t)->convert = copy;
                break;
            }
        }
    }
}

/* --- the loader ----------------------------------------------------------- */

/* The last parses, printed with the last disc reads when one fails (dvd.c,
   host_dvd_history): which buffer, its first word, who asked. */
#define PARSES 24
static struct {
    const u8* src;
    uint32_t size, first;
    void* caller;
    int ok;
} parses[PARSES];
static int parse_next;
void host_dvd_history(void);

static void parse_history(void)
{
    host_log("the last archive parses, oldest first:");
    for (int n = PARSES; n >= 1; n--) {
        int i = (parse_next - n + PARSES) % PARSES;
        if (parses[i].src != NULL) {
            host_log("  parse %p %u bytes, first %08x, by %p: %s",
                     (void*) parses[i].src, parses[i].size, parses[i].first,
                     parses[i].caller, parses[i].ok ? "ok" : "FAILED");
        }
    }
    host_dvd_history();
}

s32 HSD_ArchiveParse(HSD_Archive* archive, u8* src, size_t size)
{
    const char* error = NULL;
    DatArchive* native;
    DatArchiveData* raw;
    int slot = parse_next;

    if (archive == NULL) {
        return -1;
    }
    parse_next = (parse_next + 1) % PARSES;
    parses[slot].src = src;
    parses[slot].size = (uint32_t) size;
    parses[slot].first = size >= 4 ? be32(src) : 0;
    parses[slot].caller = __builtin_return_address(0);
    parses[slot].ok = 1;
    memset(archive, 0, sizeof(*archive));
    keep_disc_order();
    end_overlapping(src, size);
    native = dat_open(&melee_dat_schema, src, size, &error);
    if (native == NULL) {
        host_log("archive from %s does not parse: %s (at %p: first word "
                 "%08x, %zu bytes given)",
                 host_disc_origin(src, NULL), error ? error : "?",
                 (void*) src, size >= 4 ? be32(src) : 0, size);
        parses[slot].ok = 0;
        parse_history();
        return -1;
    }
    note_open(native, src, size);
    raw = native->archive;
    archive->native_data = native;
    archive->header.file_size = be32(src);
    archive->header.data_size = raw->size;
    archive->header.nb_reloc = raw->nrelocs;
    archive->header.nb_public = raw->npublics;
    archive->header.nb_extern = raw->nexterns;
    memcpy(archive->header.version, src + 0x14, 4);
    archive->header.pad[0] = be32(src + 0x18);
    archive->header.pad[1] = be32(src + 0x1C);
    /* The game frees its input allocation through this address. */
    archive->data = src + sizeof(HSD_ArchiveHeader);
    archive->top_ptr = src;
    archive->flags = HSD_ARCHIVE_DONT_FREE;
    archive->symbols = (char*) raw->names;
    archive->reloc_info = calloc(raw->nrelocs, sizeof(*archive->reloc_info));
    archive->public_info =
        calloc(raw->npublics, sizeof(*archive->public_info));
    archive->extern_info =
        calloc(raw->nexterns, sizeof(*archive->extern_info));
    for (uint32_t i = 0; i < raw->nrelocs; i++) {
        archive->reloc_info[i].offset = raw->relocs[i];
    }
    for (uint32_t i = 0; i < raw->npublics; i++) {
        archive->public_info[i].offset = raw->publics[i].offset;
        archive->public_info[i].symbol = raw->publics[i].name - raw->names;
    }
    for (uint32_t i = 0; i < raw->nexterns; i++) {
        archive->extern_info[i].offset = raw->externs[i].offset;
        archive->extern_info[i].symbol = raw->externs[i].name - raw->names;
    }
    return 0;
}

void HSD_ArchiveReleaseNative(HSD_Archive* archive)
{
    if (archive == NULL || archive->native_data == NULL) {
        return;
    }
    note_close(archive->native_data); /* unless its buffer was reused */
    archive->native_data = NULL;
    archive->top_ptr = NULL;
    free(archive->reloc_info);
    free(archive->public_info);
    free(archive->extern_info);
    archive->reloc_info = NULL;
    archive->public_info = NULL;
    archive->extern_info = NULL;
    archive->symbols = NULL;
}

static int same_stem(const char* a, const char* b)
{
    const char* da = strrchr(a, '.');
    const char* db = strrchr(b, '.');
    size_t la = da ? (size_t) (da - a) : strlen(a);
    size_t lb = db ? (size_t) (db - b) : strlen(b);
    return la == lb && strncasecmp(a, b, la) == 0;
}

/// The type the schema gives the symbol `name`: the root of that name in
/// the archive's own file if there is one, else the type every root of that
/// name shares.
static int32_t type_by_name(const DatArchive* native, const char* name)
{
    const NameEntry* first = find_name(name);
    const char* file = file_of(native);
    int32_t type = DAT_NONE;

    for (const NameEntry* e = first; e != NULL; e = e->next) {
        if (file[0] != '\0' && strcmp(e->file->file, file) == 0) {
            return e->root->type;
        }
    }
    /* A file's other language version (GrPs.usd for GrPs.dat) has the
       same symbols. */
    for (const NameEntry* e = first; e != NULL; e = e->next) {
        if (file[0] != '\0' && same_stem(e->file->file, file)) {
            return e->root->type;
        }
    }
    for (const NameEntry* e = first; e != NULL; e = e->next) {
        int32_t t = dat_reader_resolve(native, e->root->type);
        if (type == DAT_NONE) {
            type = t;
        } else if (type != t) {
            return DAT_NONE; /* the name means different things */
        }
    }
    return type;
}

void* HSD_ArchiveGetPublicAddress(HSD_Archive* archive, const char* name)
{
    static int warned;
    const DatArchiveData* raw;
    const DatSymbol* symbol;
    int32_t type;

    if (archive == NULL || archive->native_data == NULL) {
        return NULL;
    }
    raw = archive->native_data->archive;
    symbol = dat_archive_public(raw, name);
    if (symbol == NULL) {
        return NULL;
    }
    type = type_by_name(archive->native_data, name);
    if (type != DAT_NONE) {
        void* native = dat_public(archive->native_data, name, type);
        if (native != NULL) {
            return native;
        }
    }
    if (warned < 40) {
        warned++;
        host_log("no type for symbol %s of %s: left as raw bytes", name,
                 file_of(archive->native_data));
    }
    return raw->data + symbol->offset;
}

void* HSD_ArchiveGetPublicTyped(HSD_Archive* archive, const char* name,
                                const char* type)
{
    int32_t index;
    if (archive == NULL || archive->native_data == NULL) {
        return NULL;
    }
    index = melee_dat_type(type);
    return index == DAT_NONE ? NULL
                             : dat_public(archive->native_data, name, index);
}

char* HSD_ArchiveGetExtern(HSD_Archive* archive, int index)
{
    const DatArchiveData* raw;
    if (archive == NULL || archive->native_data == NULL) {
        return NULL;
    }
    raw = archive->native_data->archive;
    return index < 0 || (uint32_t) index >= raw->nexterns
               ? NULL
               : (char*) raw->externs[index].name;
}

void HSD_ArchiveLocateExtern(HSD_Archive* archive, const char* name,
                             void* address)
{
    if (archive != NULL && archive->native_data != NULL) {
        dat_link_extern(archive->native_data, name, address);
    }
}

/// Where in the file a native object is: found by going through the whole
/// table, so the places found are kept (places.c; a stage's moving
/// background asks for the same joints every frame: Final Destination's took
/// 2 to 3 ms a frame, thirty times the rest of the game). A place kept is
/// asked of the archive again before it is used: a file closed or read anew
/// since cannot answer for it.
static bool place_of(void* native, int* archive, uint64_t* key)
{
    struct HostPlace* place = host_dat_place(native);
    uint64_t there;

    if (place->native == native) {
        const DatArchive* a = open_archives[place->archive].native;
        if (a != NULL && map_get(&a->natives, place->key, &there) &&
            there == (uintptr_t) native)
        {
            *archive = place->archive;
            *key = place->key;
            return true;
        }
    }
    for (int i = 0; i < MAX_OPEN; i++) {
        const DatArchive* a = open_archives[i].native;
        if (a == NULL) {
            continue;
        }
        for (size_t k = 0; k < a->natives.cap; k++) {
            if (a->natives.keys[k] != UINT64_MAX &&
                a->natives.values[k] == (uintptr_t) native)
            {
                place->native = native;
                place->archive = *archive = i;
                place->key = *key = a->natives.keys[k];
                return true;
            }
        }
    }
    return false;
}

/* --- the file's own layout ------------------------------------------------
 * The readers give every object its own place. Where the game steps from
 * one object to "the nth after it" (animation joints of a stage model are
 * indexed that way), the neighbour is found through the archive: where the
 * object is in the file, n console-sized elements on, and the native object
 * for that place.
 */
void* host_dat_element(void* native, int n, uint32_t console_size)
{
    uint64_t key, there;
    int i;

    if (native == NULL || n == 0) {
        return native;
    }
    if (!place_of(native, &i, &key)) {
        host_fatal("host_dat_element: %p is not an archive object", native);
    }
    if (!map_get(&open_archives[i].native->natives,
                 key2((uint32_t) (key >> 32) + n * console_size,
                      (uint32_t) key),
                 &there))
    {
        host_fatal("element %d after offset %x of %s was never read", n,
                   (uint32_t) (key >> 32), open_archives[i].file);
    }
    return (void*) (uintptr_t) there;
}

/// The script a goto or subroutine command jumps to. In the archive's data
/// the command's second word is still an offset into that data (the
/// readers leave scripts as they are on the disc); `word` is its address.
/// A script that is not from an archive holds a pointer already.
void* host_script_target(const void* word)
{
    const uint8_t* at = word;
    for (int i = 0; i < MAX_OPEN; i++) {
        const DatArchive* a = open_archives[i].native;
        if (a != NULL && at >= a->archive->data &&
            at < a->archive->data + a->archive->size)
        {
            return a->archive->data + be32(at);
        }
    }
    return *(void* const*) word;
}

/// How long a blob of an archive is, where nothing says: `at` points into
/// an archive's data (a vertex array, a display list), and the blob is
/// whole elements of `element` bytes up to the next thing anything in the
/// archive points at, as the readers bound an array of unknown length. 0 if
/// `at` is in no open archive.
uint32_t host_dat_blob_size(const void* at, uint32_t element)
{
    const uint8_t* p = at;

    for (int i = 0; i < MAX_OPEN; i++) {
        const DatArchive* a = open_archives[i].native;
        if (a != NULL && p >= a->archive->data &&
            p < a->archive->data + a->archive->size)
        {
            return (uint32_t) dat_reader_extent_bound(
                       a, (uint32_t) (p - a->archive->data), element) *
                   element;
        }
    }
    return 0;
}

/// host_dat_raw(), and how many bytes of the archive's data follow that
/// place: the most a blob of unknown length (a vertex array) can be. NULL
/// and 0 if `native` is of no open archive.
void* host_dat_raw_room(const void* native, uint32_t* room)
{
    const uint8_t* at = native;

    *room = 0;
    if (native == NULL) {
        return NULL;
    }
    for (int i = 0; i < MAX_OPEN; i++) {
        const DatArchive* a = open_archives[i].native;
        const uint8_t* raw = NULL;

        if (a == NULL) {
            continue;
        }
        uint32_t offset;

        if (at >= a->archive->data && at < a->archive->data + a->archive->size)
        {
            raw = at;
        } else if (find_native(&open_archives[i], native, &offset)) {
            raw = a->archive->data + offset;
        }
        if (raw != NULL) {
            *room = (uint32_t) (a->archive->data + a->archive->size - raw);
            return (void*) raw;
        }
    }
    return NULL;
}

/// The bytes of the file behind an archive object: where `native` is in the
/// archive's own copy of its data (in disc order, pointers still offsets).
/// A pointer that is already into that copy is returned as it is.
void* host_dat_raw(const void* native)
{
    const uint8_t* at = native;
    if (native == NULL) {
        return NULL;
    }
    for (int i = 0; i < MAX_OPEN; i++) {
        const DatArchive* a = open_archives[i].native;
        if (a != NULL && at >= a->archive->data &&
            at < a->archive->data + a->archive->size)
        {
            return (void*) native;
        }
    }
    for (int i = 0; i < MAX_OPEN; i++) {
        const DatArchive* a = open_archives[i].native;
        uint32_t offset;
        if (a != NULL && find_native(&open_archives[i], native, &offset)) {
            return a->archive->data + offset;
        }
    }
    host_fatal("host_dat_raw: %p is not an archive object", native);
}

/// On the console: a byte copy of an archive already located elsewhere, to
/// be fixed up for its new address (a second fighter of the same character
/// takes its partner's animation this way). Here the copy is the file's
/// bytes again, so it is simply loaded.
int lbArchiveRelocate(HSD_Archive* archive, u8* src, size_t file_size,
                      intptr_t base_addr)
{
    (void) base_addr;
    return HSD_ArchiveParse(archive, src, file_size);
}
