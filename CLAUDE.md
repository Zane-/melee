# Melee decomp — agent guide

This repo is the matching decompilation of Super Smash Bros. Melee (NTSC 1.02, `GALE01`).
This fork's goal is a **custom training build** organised as **character courses** (owner
decision 2026-11-12): pick your character, then train it through Tech, Neutral, Punish and
Defense drills that teach in game (guide, demonstration, timing feedback, statistics). The
courses are built on Training Mode (TM-CE, source in `../TrainingMode`) ported to native C;
its Lab and generic events stay as free practice. Later: an in-game AI coach driven by
Claude, and tandem training over Slippi direct connect. Read `docs/ai/README.md` for the doc
index and `docs/ai/training-courses.md` for the course architecture and its status.

**The target (owner, 2026-11-13): "100% of everything implemented in native w/ native
support for slippi-ai in versus mode and lab".** What of it exists is in "The target" in
`docs/ai/native-ai.md`.

**Where new work starts (owner decision 2026-11-13): the native Linux build**, "because we
want to build in direct AI integration and the actor system to build AI-driven training".
The overlay build below is what can be played today and stays correct, but scripts,
policies and models that drive the game are built against the native build first:
`docs/ai/native-ai.md`. Its window variant draws, runs at the console's speed, reads a
controller or the keyboard, has sound and menus of its own, and plays every course drill
(`python tools/melee_client/client.py`); the owner plays it on their desktop.

## Facts that shape every task

- **Everything is decompiled.** All 1,117 objects in `configure.py` are `Matching`. There is no
  hand-written game asm left. Any vanilla behaviour can be read and changed in C.
- **About half the functions are still address-named** (`gm_801A4510`, `fn_8018A000`,
  `HSD_SisLib_803A70A0`). A name ending in 8 hex digits means "matched but not understood yet".
  The address in the name is the vanilla address; use it to cross-reference other Melee docs.
- **The DOL is shiftable, but this project does not shift it.** Slippi compatibility requires
  the vanilla layout (see Architecture below).
- **The matching build must always pass.** It reproduces the retail DOL byte-for-byte
  (`-DMUST_MATCH` is defined) and is the base the overlay is laid over.

## Architecture: address-preserving overlay (decided 2026-11-11)

Stock Slippi Dolphin injects its netplay code at vanilla addresses and savestates hardcoded
memory ranges. So the training build **must not move, grow or shrink any vanilla code or
data**. Mod code is an overlay above the vanilla image; vanilla calls into it through
post-link patches. Full design and its unproven parts: `docs/ai/overlay-build.md`.

What this means for every change:

- Never edit a vanilla function to add a call, a branch or a field access. Not even behind
  `#ifdef`. Hooks go in the hook table and are applied as patches.
- Writable statics are allowed (owner decision 2026-11-11, so TM-CE's C can be used as is),
  but they are **not** saved by Slippi's rollback. Code that runs during netplay (tandem
  drills) keeps its mutable state on the heap under the `tm_state` root.
- Never replace or patch at an address Slippi patches (`config/GALE01/slippi_injections.txt`).
- `tools/overlay_check.py` must pass on any DOL meant to run.
- `--non-matching` (freely shifted) builds are for local experiments only.
- **No assembly (project goal, set by the owner 2026-11-11).** Mod code is C. Port TM-CE's
  assembly injections by understanding what they do and writing C against the decomp, usually
  as an edited copy of the vanilla function behind a `function` or `call` hook
  (`src/melee/tm/tm_event_start.c` is an example). Do not add `.s` files or inline asm. The `inject` hook kind (a generated register-saving trampoline) is a last resort; if
  you think you need it, look for a `call`, `function` or `pointer` hook first and say why
  none works.

## TM-CE port (decided 2026-11-11)

TM-CE's own C (`../TrainingMode/src`, ~26k lines) is compiled nearly unmodified against its
MexTK headers and linked into the overlay; only its assembly (~300 injections) is rewritten as
native C hooks. Small patches to TM-CE live in `src/tmce/patches/`; m-ex runtime replacements
in `src/tmce/`. Full design, porting recipe and status: `docs/ai/tmce-native.md`. The older
plan to reimplement TM-CE against the decomp (`training-mode-port.md`) is superseded; its
MexTK ↔ decomp notes are still useful.

`python tools/overlay_build.py` compiles native mod code and TM-CE, links the overlay, applies
the hook tables (`config/GALE01/tm_hooks.txt` + `config/GALE01/tm_hooks/*.txt`) and runs the
layout check, on top of a matching build. `python tools/tmce_disc.py` installs the DOL and
TM-CE's art into `build/disc` for Dolphin. An overlay DOL has booted in Dolphin (2026-11-11,
before the TM-CE switch); see `overlay-build.md` for what is proven.

## Build

```sh
. .venv/bin/activate                      # ninja lives here
python configure.py                       # matching (Linux x86_64: no wrapper needed)
python configure.py --wrapper tools/wibo_macos_wrapper.py            # matching, macOS
python configure.py --non-matching --map  # shifted dev build, not for netplay
ninja
```

- Needs `orig/GALE01/sys/main.dol` (git-ignored; extract with `build/tools/dtk disc extract`).
  macOS also needs Rosetta 2 and `build/tools/wibo-macos`; the wrapper script replaces
  `sjiswrap.exe`, which does not load under wibo there.
- Verified 2026-11-11: the matching build reproduces the retail SHA-1 on macOS (about 2.5 min
  from clean) and on Linux (about 16 s). Fresh-machine setup: build-melee skill.
- Matching success = `build/GALE01/ok` and the final line reports the SHA-1 match.
- Output: `build/GALE01/main.dol`, `main.elf`, and `main.elf.MAP` with `--map`.
- Details and troubleshooting: `.claude/skills/build-melee/SKILL.md`.

## Rules for changing code

1. **Mod code lives in its own files** under `src/melee/tm/` (training mode) and `src/melee/ai/`
   (coach link). See `.claude/skills/add-native-code/SKILL.md`.
2. **Vanilla source files keep producing identical output.** The matching build is the proof:
   after touching any vanilla file (renames, comments, types), rebuild in matching mode and
   confirm the SHA.
3. **Find things by symbol, not by guess.** `config/GALE01/symbols.txt` is the source of truth
   for address ↔ name. Header address comments can be stale. Use
   `.claude/skills/find-symbol/SKILL.md`. In mod C code call vanilla by symbol; never write a
   raw address literal.
4. **Style** (enforced upstream, see `.github/CONTRIBUTING.md`): clang-format (4 spaces, 79 cols),
   `!= NULL` checks, float literals `1.0F`, struct offset comments, enums and typedefs in
   `forward.h`, struct bodies in `types.h`, TU headers declare only that TU's symbols.
5. **Upstream PR hygiene:** renames and cleanup of vanilla code may go upstream to
   `doldecomp/melee`; mod code never does. Upstream forbids AI-chosen names for struct fields and
   global identifiers and AI-written PR text. Keep rename work on separate branches from mod work.

## Where things are

| Need | Look at |
|-|-|
| Module-by-module map, naming conventions | `docs/ai/codebase-map.md` |
| Boot → scene → frame loop, GObj, fighter, text, memory | `docs/ai/runtime.md` |
| Overlay build design, hook kinds, experiments | `docs/ai/overlay-build.md` |
| Shifted dev builds (experiments only) | `docs/ai/modding.md` |
| TM-CE native port: design, porting recipe, status | `docs/ai/tmce-native.md` |
| MexTK ↔ decomp mapping (older reimplementation plan) | `docs/ai/training-mode-port.md` |
| AI coach design | `docs/ai/ai-coach.md` |
| Slippi direct-connect tandem training research | `docs/ai/slippi-tandem.md` |
| Our own peer-to-peer rollback netcode: the study, and what is built (state save/restore, per-frame undo records, the UDP session, STUN codes and hole punching, playing a friend from the client's Versus) | `docs/ai/netplay-p2p.md`; `src/host/{state,gameheap,rollback,net}.c`, `tools/melee_client/online.py`; `python tests/native/netplay.py`, `tests/client/online.py` |
| The coach (a card after misses in a row in any drill: the game's own pictures of the try against the example; inputs by frame, how to fix it; a replay), the game's past pictures kept and shown in the interface, the input display (a GameCube controller of SmashWiki's icons, in the match and on the cards), the pause sheet | `tools/melee_client/coach.py`, `icons.py`, `padart.py` (the controller), `src/host/frames.c`, `src/host/inputs.c`, `src/host/ui.cpp`, `tools/aurora32/aurora-0002-copy-views.patch`; "The coach" in `docs/ai/native-ai.md`; `tests/client/short_hop.py` (the coach after misses), `tests/client/input_display.py`, `tests/client/coach.py` (waits for a drill with a CPU in the drill format) |
| Control profiles and input delay (the pad sample hook) | `src/melee/tm/controls/`, `tests/sim/controls.py` |
| The native client's Settings: input delay (Slippi's 2 frames by default), rumble, UCF, volumes, display, online | `tools/melee_client/settings.py`, the settings sections of `client.py` and `screens.py`; `src/host/window.c` (delay, rumble, volumes), `gcadapter.c` (the adapter's rumble), `hw.c` (`PADControlMotor`); "Settings" in `docs/ai/native-ai.md`; `tests/native/delay_rumble.py`, `tests/native/volume.py`, `tests/client/settings_menu.py` |
| UCF 0.84 in C, and its comparison against Slippi's own code (overlay and native build) | `src/melee/tm/ucf/`, `docs/ai/ucf.md`, `tests/sim/ucf.py`, `tests/native/ucf.py` |
| The main menu (panels, pages) | `src/melee/tm/menu/`, `tests/sim/menu.py`; "Main menu" in `docs/ai/training-courses.md` |
| A picture of a screen from a scripted headless run | `python tools/tmtest.py tests/tmtest/menu/boot.json --shots DIR`; `docs/ai/testing.md` |
| MexTK name → decomp name | `python tools/mex_symbols.py <name-or-0xaddr>` |
| Build the training overlay DOL | `python tools/overlay_build.py` → `build/overlay/main.dol` |
| Put it and TM-CE's art on the extracted disc | `python tools/tmce_disc.py` → boot `build/disc/sys/main.dol` |
| Test an event: scripted, deterministic, headless, JSON results | `python tools/tmtest.py tests/tmtest/...`; `docs/ai/testing.md` |
| Does a DOL keep the vanilla layout? | `python tools/overlay_check.py <dol> [--patches list]` |
| Does a TM-CE hook clash with Slippi? | `python tools/tm_slippi_collisions.py [--function NAME]` |
| Game knowledge: characters, techniques, frame data, community guides | `data/README.md`, skill `melee-knowledge` |
| Frame data lookups and knockback / on-shield calculators | `python tools/melee_data/query.py` (`--help`) |
| Course architecture: hub, drill engine, milestones | `docs/ai/training-courses.md` |
| Course curricula and drill specs | `data/courses/` (`README.md` for the format) |
| Plan a course / specify a drill / implement a drill | skills `plan-character-course`, `design-training-scenario`, `add-course-drill` |
| A scenario on the native build: both sides scripted or a policy, a verdict over many runs | `python tools/melee_actor/run.py FILE --runs N --jitter X`; skill `actor-scenario` |
| Claude writes a scenario from an instruction and tests it (needs API credentials; never run yet) | `python tools/melee_actor/author.py "..."`; "Claude writing scenarios" in `docs/ai/native-ai.md` |
| Run the game headless, test interactions in seconds | `tools/melee_sim/` (`docs/ai/simulator.md`), skill `melee-sim` |
| AI on the native build: the interface, snapshots, the plan | `docs/ai/native-ai.md`; `tools/melee_native/native.py`; `python tests/native/env.py` |
| The native client: menus, character select, course hub, drill list, drills with a verdict; 16:9 with the game at 4:3; fullscreen (F11) centred on any screen shape | `python tools/melee_client/client.py`; `tools/melee_client/`, `src/host/ui.cpp`; `tests/client/menu.py`, `tests/client/course.py`, `tests/client/fullscreen.py` (`--shots DIR`); "The client" in `docs/ai/native-ai.md` |
| Open the client straight at a page, a drill or a part of one, as Fox unless said (the owner, 2026-12-24: "let's test out the crouch cancel" opens it there) | `python tools/melee_client/client.py --open "crouch cancel" --part 5`; `--places` lists them; `tools/melee_client/opening.py`; `python -u tests/client/opening.py` |
| The character select's art: the game's portraits and series emblems read off the disc, Sheik drawn from her model, costumes, Zelda and Sheik in one place | `tools/melee_client/art.py`, `src/host/studio.c` (a fighter alone: camera, background); `tests/client/portraits.py`; "Character art" in `docs/ai/native-ai.md` |
| The stage select (after the characters, in Versus and the Lab): all 29 of the game's stages or the six legal ones (Y toggles), drawn by the native build, the game's name logos (the card: picture, logo, nothing more); the menus' faded drawings; Versus first, the Lab in Train | `tools/melee_client/stages.py`, `marks.py`, `screens.stage_select`; `tests/client/stage_select.py`; "Versus first, the Lab in Train" in `docs/ai/native-ai.md` |
| Versus's Rules for every mode (Z on the mode select: time limit, items and the Item switch, the damage ratio, the Random stages), as the game plays them (`vsrules`) | "The Rules" in `docs/ai/game-modes.md`; `modes.Rules`, `screens.rules_page`; `tests/native/vsrules.py`, `tests/client/rules.py` |
| Versus's game modes, local and online (Choose a mode, then its options; Tug of War: win by 2 to 5, its rope over the game; Shine Battle: Fox against Fox on Jungle Japes, shine only, a stock match), the game's own GAME! ending every mode's match, the results screen (each mode's own stats and every mode's): the standard format and adding one | `docs/ai/game-modes.md`, skill `add-game-mode`; `tools/melee_client/modes.py` (a mode is a class and a line in `MODES`, settings as `Option`s, `stats()`, `fighters`/`stage`/`moves()`; `python tools/melee_client/modes.py` checks them), `screens.mode_select`/`mode_options`/`results_page`, `art.stock_icons`; `moves P RULE` in `src/host/moves.c`, `rules tug N` in `src/host/rules.c`; `tests/client/modes_format.py`, `tests/client/versus_modes.py`, `tests/client/online_modes.py`, `tests/native/moves.py` |
| Versus's classic character select (local): one grid of the characters, a card per port below it (you, then the game's CPU at a level, a trained model, a dummy or a second controller; a card adds a player, up to four), the models loading once the characters are locked in | `screens.versus_select`, `Client.show_vselect`/`on_vsel`/`vfight` in `tools/melee_client/client.py`; the host's `vsslots` (players 3 and 4, CPU levels) in `src/host/control.c`, `match.c`; `tests/client/versus_select.py`, `tests/client/vselkeys.py` (keys for other tests) |
| A trained slippi-ai model as the opponent in the native client (Versus, the Lab) | `tools/melee_client/opponents.py`, `tools/melee_actor/policy_server.py`; `tests/client/versus.py` |
| Drills: the drill format (one JSON file per drill: goal, why, the tutorial and its example, the technique in parts, scenarios with whether a CPU is spawned and the camera, checks with their words and fixes, the coach's rows), its proof, the tutorial (how to do it) apart from the coach (what went wrong); the old drills were wiped 2026-11-14 and are rebuilt one at a time with the owner | `docs/ai/drill-format.md`; `data/drills/`, `tools/melee_drills/` (format.py, drill.py, check.py); `python tools/melee_drills/check.py <id>`, `tests/client/short_hop.py` |
| A drill arises from play (the owner, 2026-11-25: "Every drill is supposed to feel realistic, not just robotic spawn and do something (except things like up throw kill confirm that are a specific action"): the opponent begins at a distance and moves; it attacks when the player comes in, or walks up to its measured distance and attacks, or takes its stance when the player comes close; a try begins at the event the technique answers. Which drills are built so, the ones left as they are and why, the words for it (`knockdown`, `press`, `close`, `they_enter`, `run_attack`) | "From play" in `docs/ai/drill-format.md`; `data/drills/universal-crouch-cancel.json` (the opponent attacks when the player comes in; the player's damage drawn up to each attack's measured crouch cancel limit: `python tools/melee_drills/cc_limits.py`, `data/actor/crouch_cancel.json`), `universal-asdi.json` (it comes to its distance and attacks; the damage drawn in the range its example holds in: `python tools/melee_drills/percent_range.py DRILL`; ASDI down's limits by attack: `cc_limits.py --asdi`, `data/actor/asdi_down.json`), `fox-shield-pressure.json` (it takes its stance: what it was doing ends and it turns to the player first), `fox-whiff-punish.json` (it holds its ground, each attack thrown from its own measured distance); `python tools/melee_drills/check_play.py DRILL` (the example against the opponent a person plays, not the demonstration's, every run seeded: run it for any drill whose opponent has an `example` script); a lesson's `"checks"` (what its example shows: `check.py` proves it); `python -u tests/client/drill_smoke.py DRILL --come D --hold Down --paced` (a stand-in that walks up to the opponent) |
| Sound in the native build: the AX voices and mixer, music streams, menu sounds and music in the client | `src/host/audio.c`, `tests/native/audio.py`, `tests/client/sound.py`; "Sound" in `docs/ai/native-ai.md` |
| Loads and resets with no loading screen, as TM-CE's savestates: the opponent swapped in place, a clean slate each attempt (`clean`), matches loaded unseen and unheard (`quiet`) | "Loading like TM-CE" in `docs/ai/native-ai.md`; `src/host/{match,setup,audio,window}.c`; `python tests/native/loading.py`, `tests/client/loading.py` |
| An opponent that draws its DI at every throw (the chain grab's last part: scenarios are the opponents only), and what was measured for it | `data/drills/fox-uthrow-chaingrab.json`; `python tools/melee_drills/chain_grab.py [--table]` → `data/actor/chain_grab.json`; `python -u tests/engine/chain_grab.py`; a drill that keeps its opponent (`"keep": "opponent"`: `tests/engine/deck.py`) |
| Make a drill play in the native client | write `data/drills/<id>.json` in the drill format (`docs/ai/drill-format.md`); a word the format lacks goes into `tools/melee_drills/format.py` with its proof; `python tools/melee_drills/check.py <id>` |
| Which controllers the native client sees; the GameCube adapter, read directly | `python tools/melee_client/client.py --devices`; `src/host/gcadapter.c`, `tests/native/gcadapter.py` |
| Train against a scenario yourself on the native build (verdicts in the terminal) | `python tools/melee_actor/train.py data/scenarios/FILE.json`; `tests/actor/train.py` |
| Play the native build yourself (a window on your desktop, with sound) | `python tools/melee_native/play.py [p1] [p2] [--stage S] [--cpu] [--input keyboard]`; `tests/native/live.py` |
| A picture from the native build's window variant, off screen | `tools/aurora32/build.sh`, `python tools/native_build.py --window`, `python tools/melee_native/window.py --out DIR`; "The game draws" in `docs/ai/native-ai.md` |
| Opponents whose attacks land unless answered: the game played ahead before the CPU commits (`ahead`), actor steps `sequence`/`aerial`/`strike` | `src/host/ahead.c`, `tools/melee_actor/ahead.py`, `tools/melee_course/react.py`; `python tests/native/ahead.py`, `tests/actor/react.py`; "Attacks that land" in `docs/ai/melee-actor.md` |
| The opponent that thinks: a chess engine's search on the real game (`search`: macros, the timing scan, `then=`, `eval=1`), the engine as a drill's opponent held to a contract (`EngineOpponent`, `JumpIn`: both move, it jumps only when you have an anti-air), thinking in forked copies of the live game (`engine fork`), shadow games, slippi-ai as body and model of you | `docs/ai/melee-engine.md`; `src/host/engine.c`, `tools/melee_engine/` (search, jumpin, fork, opponent, shadow, human); `python tests/native/engine.py`, `tests/native/shadow.py`, `tests/actor/engine_opponent.py`, `tests/actor/blend.py` |
| The opponent that recovers (Fox's edgeguard drill, the top 11 knocked off the stage as TM-CE's edgeguard event does it): one aim, to stand on the stage again, by the air, the ledge and up from it, after every hit; its ways back played ahead in the game, stalls and late timings among them, what the player could cover from where they are, another way when it sees what they commit to, after a reaction time the player sets (CPU reaction: the pause menu, Settings); a ledge the player holds or can take counts against a route to it, and what got it hit or killed earlier in the session is flown less; every try starts differently (ten kinds of start, three of them high, none nearer than 45 units past the ledge when it can first act, none on the ledge; the damage, where both stand); it decides on a deadline while a person plays and always makes an attempt; its routes are flown as a person flies them (hanging back, pulling away, fast falls, a special pulled back) | "Recovering" in `docs/ai/melee-engine.md`; `tools/melee_engine/recover.py`, `recoveries.py` (measures it against stand-ins); `launch` in `src/host/setup.c`, `route` and `hitboxes` in `src/host/ahead.c`; `data/drills/fox-edgeguard.json`; `python tests/engine/recover.py`, `tests/client/edgeguard.py`, `tests/native/offscreen.py` (the damage off the screen is no hit) |
| The opponent that chases a tech (Fox's escape drill: the top 11, each with the throw of its own that forces one): the player's options played ahead in the game (a tech in place, toward it, away, none; then the getups), a way to wait and an answer to each searched before they choose, in copies of the game, from the moment its grab connects (it holds the grab until its answers are back); how it waits weighed by what the player chose before, a read where reacting cannot cover; the answer played on the frame its reaction time allows | "Answers ready before the player chooses" in `docs/ai/melee-engine.md`; `tools/melee_engine/chase.py`, `chases.py` (measures it against stand-ins); `fresh=1` in `src/host/engine.c`, the lookahead's hitstun and `| pads` in `src/host/ahead.c`; what makes it fast beside a game a person plays ("Beside a game a person plays": rollback's written pages from the game's memory alone, copies that keep their parent's mirror, the graphics card's memory left out of a fork: `src/host/rollback.c`, `engine.c`; `python tests/native/rollback.py`); `data/drills/fox-escape-techchase.json`; `python tests/engine/chase.py`, `tests/client/techchase.py` |
| The opponent that guards the ledge: the player's ways back played ahead before they choose one, a way to wait and an answer to each, off the stage only with a way back of its own; part of the general player (`think`, `hybrid`) and a script's `edgeguard` step; no drill uses it yet | "Edgeguarding with their ways back known" in `docs/ai/melee-engine.md`; `tools/melee_engine/edgeguard.py`; `python tests/engine/edgeguard.py` |
| Fox recovering against the edgeguard (a draft drill): the player starts knocked off the stage (`"launch"` in the player's block), the event `returns`; whether a habit is punished more than a mix (not yet) | `data/drills/fox-recovery-mixup.json`; `python tools/melee_drills/recovery_habits.py`; `python -u tests/engine/recovery_drill.py`, `tests/client/recovery.py` (in the client, at real speed); "The drill against it" in `docs/ai/melee-engine.md` |
| Scripts of intentions instead of frames (the Melee Actor), slippi-ai research | `docs/ai/melee-actor.md`, `tools/melee_actor/`; `python tests/actor/uptilt.py` |
| The game as a native Linux process (vanilla only, headless), and how close it is to the console | `python tools/native_build.py` → `build/native/melee_headless`; `docs/ai/native-port.md` |
| Does the native build play the same game as the console's code? | `python tools/melee_native/compare.py` (`--random N`, `--tolerance`) |
| Does a native match depend on a variable the game never assigns? | `python tools/native_build.py --auto-init zero` and `pattern`, then `python tests/native/uninit.py`; kind 7 in `docs/ai/native-port.md` |

## Running tests that drive the game: never let one hang the session

The owner, 2026-11-14: commands were left hanging "forever" until they backgrounded them by
hand. A test that drives the game (anything using `window.Window`, `tests/client/*`, a
stand-in waiting for a state, a menu chooser) can wait for a screen, a key or a state that
never comes, and then spins until its timeout. So:

- Run any such test, and anything that may take over a minute, with `run_in_background`,
  and read its output file while it runs. Never block the session on it.
- With `python -u` (unbuffered: written to a file, Python's output otherwise appears only
  at the end, and a working test looks hung), and a `timeout` of about twice the test's
  usual time: most client tests take 30 to 90 s, so 120 to 180 s; never a blanket 300 or
  more. Never piped through `tail`, `head` or `grep`: they hold the output back until the
  end and turn the timeout's exit code 124 into a 0.
- Every loop in a test (frames until a result, a stand-in waiting for a state, a key held
  until a screen opens) has a frame budget and fails with a message saying what it waited
  for. A key a stand-in taps is held at least two frames: one pressed and released inside a
  single frame is not seen.
- If output stops moving, stop the test (`TaskStop`, or kill its process group) and find
  the loop; do not wait out the timeout.
- A test whose session is drawn at random can fail for the draw, not for the change
  under test. 2026-11-25: `tests/client/shine_oos.py` failed in two regression runs and
  was first put down to the machine being busy; replayed, seed 8 fails three times of
  three on that day's tree and three of three on the tree of the day before (the test
  had never set a seed). Before blaming a change, or the machine, replay the failing
  seed on the tree before the change (`shine_oos.py --seed N`; a run prints the seed it
  drew; `TRACE=1` says which attack each try met). Its failing draws were the drill's
  own fault, found that way: multi-hit attacks, and a promise checked only for a
  frame-perfect answer (the contract's `one_hit` and `late`, `opponent-vocabulary.md`).
- Window tests started at the same moment can fail "the interface raised no warnings"
  with `aurora::gpu::cache: Failed to set pragmas: database is locked`: they share the
  graphics cache's database. Start them one after another.

## Waiting on background work: never wait for a notice that cannot come

The owner, 2026-11-15, after a helper agent sat idle for an hour, "waiting on its own
background work" that had already finished: "Add some rules to ensure this doesn't happen
again". A completion notice comes only for work the tool itself started in the background.
So, for every session and every helper agent:

- Start background work only with the Bash tool's `run_in_background`. Never detach inside a
  command (`&`, `nohup`, `setsid`, `disown`, a `( ... ) &` subshell): such a process sends no
  notice, and whoever waits for one waits for ever.
- Never end a turn "waiting on background work" without proof it is still running: check
  its process (`pgrep -f`, `ps`), and if nothing of yours is running, read its output files
  now and go on.
- Prefer a wait you can see end: a foreground command with a timeout (at most 600 s), or a
  bounded loop on the output, `timeout 900 bash -c 'until grep -q DONE LOG; do sleep 5;
  done'`, run in the background and read when it ends. A script that runs several steps
  writes a last line (`ALLDONE`) to wait for.
- A helper's final verification (its last test runs before reporting) runs where it can
  see it end, as above, never as detached work it then waits on.
- Whoever delegates checks on a quiet helper: no process of its own and no new file in its
  scratch directory for 15 minutes means it is stuck. Message it to read its outputs and
  report, rather than waiting for its notice.

## Verification status

Be honest in reports about which of these you actually ran:

- matching build SHA check (`ninja` in matching mode)
- overlay layout check (`tools/overlay_check.py`)
- shifted dev link (`ninja` after `--non-matching`)
- boots in Dolphin (needs a full disc extract with the new `main.dol` in `sys/`)
