# Native build for Linux

The game compiled for 32-bit x86 Linux and run as an ordinary process, with no emulator
and no window. Asked for by the owner on 2026-11-12, after the Melee Actor research
showed that a full-size instructable model cannot run on a GameCube (`melee-actor.md`).

Status, 2026-11-12: **it boots, starts a match without menus, and plays the same game as
the console's code, frame for frame, in most of what was tested.** It is the vanilla game
only: no overlay, no TM-CE, no courses. Nothing is drawn or heard.

Since 2026-11-13 this build is where new work starts: the owner wants AI built into it
directly. What it offers a script, a policy or a model (a frame per exchange, snapshots),
and the plan from here, are in `native-ai.md`.

```sh
. .venv/bin/activate
python tools/native_build.py                    # build/native/melee_headless (about 10 s)
build/native/melee_headless --match 2,9,32 --frames 600 --trace 60   # Fox, Marth, FD
python tools/melee_native/compare.py --tolerance 1e-4 --random 3     # against the simulator
```

## What it is not, and what it does not replace

- **Not the overlay build.** Slippi netplay is against people running Dolphin, and only an
  address-preserving DOL can join them (`slippi-tandem.md`). The training build stays an
  overlay on the retail image. The native build is a second target for the same source.
- **Not yet a place to run drills.** Hooks are post-link patches to the DOL; none of them
  exist here. TM-CE's own sources (MexTK headers) have never been compiled for it.
- **Not exact to the last bit.** See "How close it is".

## Pieces

| Piece | Where | What it does |
|-|-|-|
| The game | `build/native/libmelee.a` | Upstream's `native` CMake preset: all of `src/melee` and `src/sysdolphin` with `TARGET_PC`, against Aurora's SDK headers |
| Archive readers | `tools/dat-cli/native` (upstream), generated into `build/native/dat-readers` | Turn a big-endian `.dat` archive into host objects of the game's own types, from a schema taken from a PowerPC DWARF build |
| Host layer | `src/host/` | The console underneath the game, at the level of SDK functions: `os.c` (reports, emulated time, interrupts as queued completions, alarms, the arena at the console's addresses), `dvd.c` (the disc is `build/disc/files`), `hw.c` (audio RAM, pads, video timing, the few graphics answers the game uses), `archive.c` (the loader on the readers), `particles.c`, `match.c`, `control.c`, `debug.c`, `cuts.c` |
| Build | `tools/native_build.py` | Runs the preset, compiles the vanilla files upstream leaves out, the host layer, Aurora's C matrix functions and the SDK's own heap allocator, generates a stub for every SDK function still missing (222), links |
| Driver | `tools/melee_native/native.py` | `Native`: `start`, `step`, `pad`, `fighter`, `state`, `snapshot`, `restore`, over the line protocol of `src/host/control.c`. The simulator's interface where the two overlap (`native-ai.md`) |
| Comparison | `tools/melee_native/compare.py`, `survey.py`, `rngdiff.py` | The same match and inputs in the Python simulator and natively, compared every frame; the same over 19 matchups; which code drew random numbers differently |
| Sanitizer | `tools/native_build.py --asan`, `tools/melee_native/asan.py` | The game under AddressSanitizer, and its reports reduced to distinct places in the source |
| Crash traces | `tools/native_run.sh` | Runs the game and turns a crash backtrace into function names and lines |

One-time setup (the readers' tool and type table come from the flake):

```sh
# Nix: Arch package `nix`, daemon running, flakes enabled in ~/.config/nix/nix.conf
nix build .#melee-dwarf -o build/nix/dwarf        # PowerPC build with DWARF (8 s)
nix build .#melee-dat   -o build/nix/melee-dat    # the archive tool
build/nix/melee-dat/bin/melee-dat types export -o build/GALE01/dat/types.bin \
    --dwarf build/nix/dwarf/melee.elf
# Aurora's headers: github:r-burns/aurora at the revision in flake.lock, in build/deps/aurora
```

Repeat the first and third after changing a `DAT_*` annotation or an archive type.
Since 2026-11-13 the first fails: the DWARF build compiles `src/melee/tm` too, and clang
refuses `tm_menu.c`'s `Draw(HSD_GObj*, int)` as a render callback (`intptr_t` is a `long`
on the PowerPC target). Until that is fixed the same build runs outside Nix, with the
error made a warning (the Nix store's clang 22 and LLVM tools; Aurora's source and newlib
as the derivation has them):

```sh
PATH=/nix/store/...-clang-22.1.8/bin:/nix/store/...-llvm-binutils-22.1.8/bin:$PATH \
AURORA_SRC=/nix/store/...-source cmake -S . -B build/dwarf -G Ninja \
    -DCMAKE_BUILD_TYPE=Debug -DMELEE_DWARF=ON -DNEWLIB_INCLUDE=/nix/store/...-newlib-powerpc-none-eabi-.../powerpc-none-eabi/include \
    -DCMAKE_TOOLCHAIN_FILE=$PWD/cmake/ppc32-clang.cmake \
    -DCMAKE_C_FLAGS=-Wno-error=incompatible-function-pointer-types
ninja -C build/dwarf     # build/dwarf/melee.elf, for `types export --dwarf`
```

`types export` is not byte-for-byte deterministic; the readers it gives are the same.
Do not enter the flake's dev shells (`nix develop`) in this checkout: their shell hook
runs `./configure.py` and installs pre-commit hooks.

`melee_headless` options: `--match P1,P2,STAGE` (character kinds and the stage id of the
match rules), `--frames N`, `--trace N`, `--control` (commands on stdin, see
`control.c`), `--draw` (run the draw pass into the no-op graphics), `-v` (the game's own
reports), `--stubs` (which stubbed SDK functions were called), `--disc DIR`.
`native_build.py --opt 1` or `--opt 2` builds optimised (about 70 s; `--out DIR` beside
the shared build). Since 2026-11-15 both play the same game as `-O0` (kind 8 below).

## How a match starts

The game has a developers' mode that starts a match with no menus, `GM_DEBUG_VS`
(`gmvsmode.c`). `src/host/match.c` gives that mode a state table of its own at run time
(the mode table is data) and enters it through the game's mode override, the function the
game calls between scenes (its memory card prompts use it). `compare.py` does the same to
the retail code in the simulator, so both sides run the same setup.

One frame is one call of the scene loop's wait for a pad sample (`lb_80019894`), as in the
Python simulator; the host's version of that function is the frame boundary.

## How close it is

Checked 2026-11-12 with `compare.py`: the retail PowerPC code in the Python simulator
(`simulator.md`, itself checked against Dolphin) against the native build, same match,
same seed, same inputs, every frame: the random seed; for both fighters, state,
animation frame, position, speed, facing, airborne, damage, hitlag, hitstun, shield; and
every item's kind, state, position and speed.

- **`tools/melee_native/survey.py`**: 19 matchups (26 of the characters, the six
  tournament stages), random inputs, 600 frames. With two runs each, **17 matchups are
  identical in both runs** in every state, frame counter, hitlag and hitstun value, item
  and random number. The other two are in the table below.
- **Positions, speeds, damage and shield agree to rounding, not to the bit**
  (`--tolerance 1e-4`, the survey's default). Without the tolerance the first difference
  comes after 130 to 200 frames, in the last bit of a speed.
- **`tools/melee_native/asan.py`** (the AddressSanitizer build) reports no bad access in
  an idle match, and none in gameplay code over 15 of the survey's runs.
- **UCF.** The native build carries UCF 0.84 and has it on (`docs/ai/ucf.md`, "In the
  native build"); the console's code compared here is vanilla, so `compare.py` and
  `survey.py`'s native side switch it off (`ucf 0`).
- Speed: about 9,500 frames a second in active play unoptimised, 15,600 with `--opt 1`
  (the Python simulator: 50 to 160), driven from Python.

Known differences, none investigated to the end:

| Where | What |
|-|-|
| Samus against Captain Falcon | 4 of 5 random runs of 1,500 frames identical (2026-11-13); the fifth differs at frame 527 in the last bit of an animation frame counter (1.9166666 / 1.91666675) |
| Fox against Marth, Battlefield | `tests/native/ucf.py` seed 3 (with UCF, against Slippi's): Marth's animation frame counter differs in its last bit at frame 1551 (5.0999861 / 5.0999856). The same kind as the row above; that test compares frame counters to rounding |
| Last-bit floats | The floor normal comes out 0.99999994 instead of 1: `PSVECNormalize` is the console's paired-single routine there, numpy in the simulator and Aurora's C here. Three implementations; only Dolphin or hardware is the reference. One exact comparison in the game (`scale != 1.0F`) showed how a last bit can flip a branch. Also: the C library's `sinf`, `sqrtf`... are glibc's, not the console's (`src/MSL` has the console's in C), `__frsqrte` is an exact reciprocal square root (as in the simulator, unlike hardware), and multiply-add fusing follows gcc's choices, which are not always the console compiler's |
| Sheik's chain | The chain item is in a different state from frame 212 of one run (`falco`/`sheik`, run 1) |
| Sheik, Zelda | Transform: the fighter is in a different state while the other loads (how long a disc read takes is the host's choice) |
| Ice Climbers | **The most regular difference left.** The side special is the solo one on the console where the native build does the pair's, or the reverse (states 343/344, 345/346): `ftNn_Init_80123954` asks whether the partner is close and free, so the partner was already somewhere else, and the partner is not compared (`compare.py` reads the two ports' first fighters only). Measured 2026-11-13, random inputs, 1,500 frames: against Marth 4 of 5 runs identical (run 2 differs at frame 183, as before); Ice Climbers against Ice Climbers **0 of 5** (frames 183 to 1,113). Her inputs come from the CPU code, where the console's behaviour depends on register contents in places (kind 7 below). Next: compare the partner too (`fighter 4` here; the simulator needs the same) to find her first differing frame |
| Big Blue, Venom | Three flag unions there are read through pointers and were left as they were |
| Brinstar | 3 of `uninit.py`'s 80 random matches stop on an assert, "attack power over 500" (`ftColl_80076640` from `ftCo_800C08A0`: damage from the stage), at the same frame in every build and optimisation level (2026-11-15). Not investigated |
| CPU players | Not compared: both players are driven by pads in every run |
| Menus, other modes | Only the memory card prompt and the debug VS match have run |
| `--draw` | Asserts in the first frame (a position out of range) |
| Audio | Plays in the window build (`src/host/audio.c`: AX in C, `native-ai.md`, "Sound"); the main menu's music decodes to the file's samples exactly. No reverb or chorus (the aux buses) |

## What made it work: eight kinds of dependence on the console

The source matches the retail binary on the console's compiler. On another machine it
depends on things that compiler and machine provided. Each kind met so far, and the tool
for it:

1. **Data from archives.** Upstream's loader converted only symbols looked up with a type
   (`HSD_ArchiveGetPublicAs`, 70 places); the other 190 load sites got raw big-endian
   bytes. `src/host/archive.c` gives every lookup the type the schema records for that
   symbol name. Where the types are wrong or missing, fix the annotation in the header
   (`DAT_COUNT`, `DAT_EXTENT`, `DAT_BIND`, a struct instead of `UNK_T`) and regenerate:
   done for a fighter's costume texture indices, the revival platform, the table of bones
   a character leaves out, the item throw table, the shake tables, the refraction
   parameters, and for the items an item's dynamics hits and hurt bones, HSD's
   expression rvalue lists (`DAT_TERMINATED`), the Poke Ball's and Chikorita's
   attributes (`docs/ai/game-modes.md`, "The Rules"). A stage file's other language
   version (`GrPs.usd`) uses the schema entry of the `.dat`. An archive ends when its buffer is parsed again, as on the console,
   where it is that buffer.
   Numbers a header calls bytes stay in disc order: Yoshi's attributes are read through
   two structs, and the one the readers convert by has bytes where his egg throw reads ten
   floats (fixed 2026-12-24 in `src/host/archive.c`; `tests/native/yoshi.py`). The Ice
   Climbers', Jigglypuff's and Link's attributes have numbers in such gaps too, which
   nothing in the game reads.
2. **Bit and byte order in code.** A flags word written as a number and read as
   bit-fields, or copied from file data as an integer. `PPC_LAYOUT`
   (`src/Runtime/platform.h`) marks a struct or union to keep the console's layout (gcc's
   `scalar_storage_order`; nothing for the console's compiler, so the matching build is
   unchanged). 23 unions carry it. The address of a scalar member of such a type cannot be
   taken, which is why three were left out. When the readers load such a type they keep
   the file's bytes. Where one word has an integer view and a bit-field view in two
   structs, the bit-field view gets a little-endian layout under `TARGET_PC`
   (`ftData_80085FD4_ret`).
3. **Data that is code.** Command scripts (fighter actions, items, colour animations)
   stay in disc order and are read through bit-field structs: `PPC_LAYOUT_BEGIN`/`END`
   around those types. Their goto targets are file offsets, resolved by
   `host_script_target`. Particle banks are converted in place by `particles.c` for the
   game's own locate code; their byte code is read in disc order. Sound files are words,
   swapped at the disc boundary (`dvd.c`).
4. **The file's memory layout.** "The nth animation joint after this one" for stage
   models: `host_dat_element` finds the neighbour through the archive.
5. **The DOL's memory layout.** Globals addressed through their neighbours (a table as
   "what follows this other table", a struct laid over three globals): in fighter data,
   particles, the camera, trophies, the sound bank table, Brinstar's bubbles (they
   raise the floor's middle columns; read 4 bytes off, none was active and a fighter
   could fall through, 2026-11-15). Each is named instead. The
   same goes for the stack: square roots stored to a slot outside the function's
   variables, a rotation read as four floats into a variable of three. The
   AddressSanitizer build finds the ones that run.
6. **Floating point.** SSE instead of x87, multiply-add fusing when optimising; see the
   differences above.
7. **What a register or the stack happened to hold** (found 2026-11-13). The decompiled
   C matches the console's code even where that code reads a local variable it never
   assigned; there the console has something definite in a register and the native build
   had the stack's leftovers. Four places are patched, each checked against the retail
   code:

   | Where | On the console | Natively, before | Now |
   |-|-|-|-|
   | `gm_80168B34`: a stock icon's frame, first twenty characters | the character's number (the register still holds the argument) | every icon Captain Falcon's | the character's number |
   | `it_802BA3BC`: Samus's grapple beam pulling its links in | reads `dir` itself | read through a stray pointer: a wrong coordinate, or a crash | reads `dir` |
   | `ftCo_800ADE48`: a CPU that has been hit deciding to go to its "being hit" command | the caller's `r31`: a pointer (so: yes) at 33 of the 36 call sites, 0 at one, an argument at two | leftovers: usually no | yes, always. **Changed matches**: the Ice Climbers' partner is such a CPU |
   | `ftCo_800AC5A0`, `ftCo_800A75DC`: a hit CPU's stick with no knockback; a CPU's target when its opponent is off stage with no ledge that qualifies | two registers (one is the low byte of the fighter's address); a stale stack slot | leftovers | a stick at rest; the middle of the stage. Not the console's values: those depend on its memory |

   `tests/native/uninit.py` is the check: the game built twice, with every unassigned
   local starting as zero and as bytes of 0xFE (`native_build.py --auto-init`), plays the
   same random matches; if nothing read depends on such a variable the two play the same
   game. After the patches: 80 of 80 matches of 3,000 frames (random characters, the six
   stages, random inputs) are identical in both and in the ordinary build. It speaks only
   for what those matches did, and only for locals, not for memory the game allocates.
   The compiler's own list (`tools/native_uninit_warnings.py`: 201 places in 72 files)
   is mostly false alarms and **missed both places that changed play**.
8. **What the console's compiler left alone and gcc's optimiser does not** (found
   2026-11-15). Two things made `-O1` and `-O2` play another game than `-O0`:
   - **An index past a declared bound.** The matching C indexes past an array's
     declared size where that is what matches the retail code; gcc, optimising, may
     assume every index is in bounds. In `Command_04` (`lbcommand.c`, the scripts'
     "execute loop") the loop's start is read as `x8.ptr[loop_count]` in a one-element
     array: from `-O1` on gcc took the index for 0 and dropped the jump back, so every
     loop in a fighter's, item's or colour animation's script ran its body once. First
     seen in Samus against Pikachu at frame 141: a graphic effect inside a script's
     loop, which draws three random numbers, ran at `-O0` and not at `-O1`. It made 11
     of the survey's 19 matchups differ at every optimisation level, with or without
     multiply-add fusing. Patched (`PATCHES`) to read the same words through the plain
     pointer the function already uses; the return stack (three entries declared, five
     used) likewise.
   - **The order of a file's globals.** Unoptimised, gcc emits a file's globals in
     source order and keeps the static ones nothing names; optimising, it reorders them
     and drops those. Kind 5's neighbour reads then land elsewhere: all of Venom's
     tables are read through `grVe_803E5348`, and Venom crashed at `-O2` as it loaded
     (a callback read from the wrong place). `-fno-toplevel-reorder` (in `BASE_FLAGS`)
     keeps the unoptimised layout at every level. Venom's reads are still not the
     console's: `-O0` reads its tables at other offsets too (the callbacks 4 bytes
     off), which is how it ran without crashing.

   After both: the survey 17 of 19 at `-O2` as at `-O0` (the same two), `-O0` against
   `-O2` natively 38 of 38 of its runs; with fusing off (`--contract off`) `-O2` is
   bit-identical to `-O0` in 80 of 80 random matches on every stage (`uninit.py`'s),
   and with it on (the default) it drifts in the last bits as the console's code and
   `-O0` do (kind 6): within 1e-4 for 3,000 frames in 61 of 80; three are Brinstar's
   assert (the same frame in every build, the table above), 16 drift apart after 60
   to 2,950 frames, on moving stages mostly (Kongo Jungle, Jungle Japes, Corneria,
   Mute City). Against the console's code exactly, fusing neither helps nor hurts:
   the first last-bit difference comes at the same frame in 12 of the 19 matchups,
   later in 5, earlier in 2. Speed in active play: about 22,000 frames a second at
   `-O2` (21,000 with fusing off), 11,000 at `-O0`.

   How it was found: the same match in two builds side by side, the first frame whose
   random seed differs, the draws' callers (`rng`), then gdb in both on that frame
   (the game run under `gdb -batch` as the driver's executable). Where to look for
   more: a build with `-fsanitize=bounds,shift,float-cast-overflow` reports what runs
   (in the survey's matches, besides these: a read past a bound in a player's stats,
   an address formed past one before the check that returns, and float conversions
   out of range in the CPU code, the HUD and the audio driver, all playing the same
   at every level); `-O2 -Warray-bounds -Waggressive-loop-optimizations` lists what
   gcc sees statically (about 500 places, most of them kind 5's neighbours and the
   menus'; one loop, `gm_80166CCC`'s six teams in an array of five, is one gcc could
   cut short, and at present does not). `uninit.py` covers every stage: an object, and
   then a function, whose locals zeroed make the plain build play as the zeroed one
   is found by linking hybrids and halving (`#pragma GCC optimize
   ("-ftrivial-auto-var-init=zero")` works per function); that is how Brinstar's
   bubbles were found.

**Vanilla functions are not edited for any of this** (the rule in `CLAUDE.md`). Type
markers and annotations go in headers and expand to nothing in the matching build. Where
an expression inside a function has to differ, `tools/native_build.py` applies a source
patch to a copy of the file at build time (`PATCHES`: exact text, checked to occur the
expected number of times) or builds the file with one function renamed so `src/host/`
can supply it (`VANILLA`: the native counterpart of the overlay's `function` hook).

## The window build's address space

The window build is a 32-bit process (the game's structures keep the console's 4-byte
pointers), so it has 4 GB of address space, and it ran out (2026-11-14): a netplay
session's rollback mirror could not be mapped ("no memory for a 268435456-byte mirror",
`tests/client/online_modes.py`), and a few matches in one process later the renderer could
not make a texture (`GL_OUT_OF_MEMORY`). Measured from `/proc/PID/maps`: some 550 MB of
shared libraries (LLVM, the GPU drivers); the game heap's reservation; the emulated ARAM
(64 MB); in tests, llvmpipe's 63 threads' stacks; and on the first match some 1.2 GB more,
real memory, the software renderer's textures (it does not shrink with fewer malloc
arenas; on a real GPU textures are on the card). A match's game heap reaches some 55 MB.
What was done: the game heap reserves 256 MB (`gameheap.c`, was 512), the rollback mirror
of the heap is the heap so far plus 64 MB and grows by `mremap` (`rollback.c`, was always
256 MB), and the software renderer runs 8 threads in tests (`LP_NUM_THREADS`, `window.py`).
Boot went from 2.2 to 1.65 GB; six matches in one process from a crash at the sixth to
2.95 GB. Look at the largest regions first (`/proc/PID/maps`, anonymous ones by size)
before adding a big reservation.

Most of that "1.2 GB on the first match" was not textures (found later the same day,
when it became 1.7 GB and `tests/client/short_hop.py` ran out in its tutorial). Aurora
records every pipeline it makes in `pipeline_cache.db` in its state directory and, at
start, compiles every one recorded there on its pipeline thread, in the background, and
keeps them. The file only grows, and the tests' windows all share one
(`/tmp/tmp/melee-window-xdg/aurora`, or under `CLAUDE_JOB_DIR`): by then it held 2,140
pipelines, about 0.8 MB of address space each under llvmpipe (in the 1 MB malloc heaps of
Aurora's render and pipeline threads). The growth follows the clock, not the matches:
one match held for 3,000 frames grew from 2.2 to 3.4 GB in some 15 s and then stayed. With an
empty cache the same six matches end at 2.0 GB. Under the software renderer (the tests:
`window.py` sets `MELEE_PIPELINES_KEPT=256`) `window.c` cuts the file to the 256 pipelines
Aurora would compile first before Aurora reads it (`bound_pipeline_cache`); the rest are
compiled when first drawn, from Dawn's blob cache (`dawn_cache.db`, kept whole), and
recorded again, which may skip a draw for a frame. A GPU (the owner's desktop) keeps every
pipeline warm: the variable is not set there. Six matches: 2152 MB, the tutorial of
`short_hop.py` 2349 MB at its peak (it ran out at 3805).

## Finding the next difference

```sh
python tools/melee_native/compare.py --p1 peach --p2 fox --random 2 --tolerance 1e-4 --show 3
python tools/melee_native/rngdiff.py 252        # who drew random numbers in frame 252
tools/native_run.sh --match 12,2,32 --frames 400   # a crash, with names
```

```sh
python tools/native_build.py --asan             # build/native-asan/melee_headless
python tools/melee_native/asan.py --match 2,9,32 --frames 600   # distinct bad accesses
python tools/melee_native/survey.py --runs 2    # the regression test (about 4 minutes)
```

```sh
python tools/native_build.py --auto-init zero && python tools/native_build.py --auto-init pattern
python tests/native/uninit.py --matches 80 --frames 3000    # about 3 minutes
```

When that test names a match, the way to the line: link the zero build with one half of
the other build's objects, replay, halve again (the objects are in `build/native-init-*/
host/`; the bulk of the game is `libmelee.a`, whose files can be compiled one by one with
`-ftrivial-auto-var-init=pattern` and put before it on the link line). Then compare the
data the code works on between the two runs, frame by frame, with `fp SLOT` and
`r ADDR LEN` on the control pipe: the first field to differ names the code.

The sanitizer run comes first: a read past the end of converted archive data is an array
whose count the readers were not told (`heap-buffer-overflow`), and a read or write past
a global or a stack variable is code that depends on the console's memory layout. Both
show up there with the source line, long before they change a fighter's state.

A difference in the random sequence usually means code that ran on one side only:
`rngdiff.py` names it. A crash or assert in the native build usually means data that was
not converted (kind 1 or 3) or a global addressed through another (kind 5): `gdb` works
on `melee_headless` (`break file.c:line`, `watch -l`), with `--control < file` for input.

## What upstream has

`doldecomp/melee` is working toward a native build: the `native` preset ("32-bit host
build against aurora"; its own comment calls it a smoke test), the generated readers
(October 2026), and Aurora (`github:r-burns/aurora`), which reimplements GX, VI and PAD
for PC. At the fork point (2026-11-04) it compiled but had never been linked into a
program; everything under "What made it work" was found here. Nothing here has been
offered upstream; its rules (no AI-chosen names, no AI-written PR text) apply to anything
that would be.

## Next steps

The order since 2026-11-13 is `native-ai.md`'s plan (setting up situations, the actor's
steps, a trainer, then a window). What was listed here before still stands behind it:

1. Work through the known differences; compare CPU players and more of the game's
   state (the Ice Climbers' partner shows that two pad-driven fighters are not all of
   it).
2. Exact floating point: the console's paired-single routines and C library in C, and a
   full-precision trace from Dolphin as the reference.
3. Hooks for the native target, so TM-CE, the course engine and the drill specs
   (`tests/tmtest/course/`, 230 with numbers from the PowerPC build) run on it.
4. Graphics, audio and input for a playable build. Since 2026-11-13 the window build
   (`native_build.py --window`) draws matches through Aurora, runs at the console's speed
   and reads a controller or the keyboard (`native-ai.md`, "The game draws" and "A person
   at the controls"); sound since the same day ("Sound" there).
