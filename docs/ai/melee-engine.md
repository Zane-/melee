# A chess engine for Melee: the opponent that thinks

The owner, 2026-11-13, after playing the first reactive drills: "It's slightly better, but
not super super good. I feel like we need MORE intelligence." What bothered them: "the
robotic movement, no variance, missing attacks, fixed timings, etc. This is not the way to
train and get better, we need to make essentially a chess engine but for melee." They
pointed at 4Stockfish (below) and asked for all of the directions in "The plan".

This file is the design and its status. What exists so far is marked; the rest is not
built.

## Why the reactive opponent is not enough

The reactive opponent (`melee-actor.md`, "Attacks that land") only decides *when* to start
its one designed attack. Everything else is scripted:

| Layer | Today | What a strong human has |
|-|-|-|
| Body | walks to a spot, stops, taps, attacks | dash dances, wavedashes, spacing, feints |
| Decisions | one attack per drill, fixed | options, mixups, follow-ups, adaptation |
| Model of you | "you keep holding what you hold" | expects what people do: shield, dash back, jump |
| Thinking time in a live match | one lookahead a frame, inside the frame you see | as much as it needs |

## 4Stockfish: what it is, what we take from it

`github.com/noahpodgurski/4Stockfish` (read 2026-11-13 at its commit of 2026-11-07,
`src/pc/sf_search.c` and `sf_search.h`, README, ROADMAP). A "chess engine" for Melee built on
the melee-pc port: pausing a match searches ahead by running the real game tick on
whole-state snapshots, for seconds, and lists the combos found for the first player, sorted
by damage, KO, positional advantage or length; one can replay a line. Its port code is
GPL-3.0; the game code it builds is unlicensed. **We take ideas, not code.**

What it is not: an opponent. It searches while the game is paused, for one side only; the
victim's DI, teching and actions are not in the search (its own "Current limitations").

Ideas we adopt:

| 4Stockfish | Here |
|-|-|
| Discrete input set, depending on the fighter's state: ground (walk, dash, crouch, shield, tilts, smashes, hop, grab, specials), air (five aerials, full and half drift, double jump, angled air dodge), grab (throws), shield (jump, grab, up smash, up B, down B), attack interrupt windows | the engine's action set, `src/host/engine.c` |
| Macros: dash; short or full hop with an aerial on the first airborne frame or at the apex; double jump plus aerial; wavedash left/right; laser; shine; shine, jump cancel, wavedash | macros, the same list as the actor's steps (`melee-actor.md`) |
| The stick changes at most every 6 frames while moving; L pressed every 6 frames during an aerial so any landing is L-cancelled; an attack followed through its animation; an input that leaves the same state as doing nothing is not a branch | the same pruning |
| Each frame gets a budget of simulated ticks; children are ranked by a short playout (12 frames, up to 24 more while an attack has not hit), the rest of the budget is split by rank, so the search goes deep where damage was seen | budgeted best-first search |
| Transposition table on a state hash; history heuristic (an input that extended a line from the same kind of state is tried earlier); late-move reductions (a low-ranked attack gets a short budget, and a full one only if it beats the best) | the same |
| Evaluation: damage, KO (worth 1000), position (centre stage good, past the ledge bad, hitstun still left bad), advantage (victim's hitstun left minus attacker's frames to act) | the evaluation's generic terms |
| Every kept line replayed straight from the root before it is listed | verification |
| Search ticks are silent, never end the match, start no rumble, write no replay, and a root with a disc read pending is refused | `ahead.c` already: silent, undrawn, never ends the scene |

## The design

```
 live game (window build, paced, drawn)        shadow games ×K (headless, optimised, unpaced)
 ┌──────────────────────────────┐   same inputs  ┌─────────────────────────────────────┐
 │ the match a person plays      │──────────────▶│ the same match, frame for frame      │
 │ (src/host/window.c)           │  each frame    │ search: src/host/engine.c, on the    │
 └──────────────▲───────────────┘                │ rollback records, thousands of       │
                │ the CPU's pad                   │ frames a decision, in parallel       │
 ┌──────────────┴───────────────────────────────┐└──────────────────┬──────────────────┘
 │ the opponent's mind (Python, tools/melee_engine)                 │ lines + scores
 │  goal of the drill ── evaluation                                  │
 │  slippi-ai: what a human would do (the model of you),            ◀┘
 │             what this character would do (the prior over moves)
 │  choose among the best lines with some randomness (variance)
 └───────────────────────────────────────────────────────────────────┘
```

1. **Shadow games** (thinking without stalling the frame). A headless game fed the same
   inputs stays identical to the live one: the netplay work proved two processes agree
   frame for frame when both play and draw the same frames (`netplay-p2p.md`). The live
   game's every input and every command that changes the game (placements, shields,
   anchors, swaps) go to K shadows; a hash compared now and then catches a desync. All
   search runs in the shadows, as many as there are cores.
2. **The search engine** (`search`, C, in the headless build). From the current frame:
   the opponent's candidate lines from the action set and macros, played against the
   player's predicted inputs, ranked by the evaluation, with 4Stockfish's budget split,
   transposition table, history and reductions. Branching on the rollback records (a mark
   per branch point, a rewind back to it). Also a training feature of its own: after an
   attempt, "the best punish here was dash attack, up air: 31%".
3. **slippi-ai as the model of you.** Its policies imitate human play, so sampled from the
   player's side they are a model of what a person does next. With 18 frames of delay their
   next 18 frames depend only on what has already happened: K sampled futures of the
   player's inputs are exact samples of the model over that window. The engine scores
   each opponent line against each future (expected value, and the worst case for "will it
   land").
4. **slippi-ai as the opponent's prior.** The opponent character's policy proposes moves;
   the engine adds them to the candidates and prefers lines a human would play. In
   neutral, with no drill goal in reach, the opponent mostly plays the policy: it moves
   like a person. When the drill's goal is in reach, the search takes over and commits.
   Matchup models exist against Fox for Marth, Sheik, Peach, Puff, Falco, Samus, Yoshi,
   Pikachu and DK (`~/Games/Melee/slippi-ai/deployed_models`); Falcon has none against Fox.
5. **Variance.** The opponent chooses among the lines within a margin of the best with
   probabilities by score (a softmax with a temperature per difficulty), not always the
   best: mixups, and no pattern to memorise.
6. **Goals per drill.** A drill states what the opponent is for ("land a jump-in on the
   shield", "pressure the shield", "recover to the ledge", "punish a missed tech"); the
   evaluation adds that term to the generic ones. Every drill's opponent becomes the
   engine with a goal; the frame tables go.
7. **Training it (reinforcement learning).** slippi-ai's policies fine-tuned on each
   drill's goal in the native build (thousands of frames a second a process, many
   processes, the owner's RTX 3090), with slippi-ai's own penalty for drifting from the
   human-imitation teacher (`slippi_ai/rl/learner.py`) so it stays human. The result needs
   no search at play time.
8. **Adaptation and coaching.** Every attempt logged (positions, inputs, outcome); the
   scenario mix and difficulty steer to the player's weak spots; later the model of you
   tuned on your own play; Claude as the coach between attempts (`ai-coach.md`).

## The plan

| Step | What | Proof |
|-|-|-|
| E1 | Search engine core in C: action set, macros, budgeted search, evaluation, transposition table, verification; the player as given input sequences | finds the known combos (Fox up throw up air at its percents), a landing jump-in from any spacing, matches a brute force on small cases |
| E2 | Shadow games: the live game mirrored into K headless ones, hash-checked | a 10-minute session of a person's inputs, no desync |
| E3 | The engine as a drill's opponent: decisions every few frames, variance, goals; the three reactive drills on it | the reactive drills' tests, plus: no two attempts alike, nothing a moved player can dodge without the counterplay |
| E4 | slippi-ai: the model of you (sampled futures) and the opponent's prior; neutral played by the policy, the search committing | moves like a person (measured against replays: action-state statistics), lands what it commits to |
| E5 | Every drill's opponent on the engine | each drill's tests |
| E6 | Reinforcement learning on drill goals, KL to the imitation teacher | trained opponents beat the search-only one on the goal and stay human-like |
| E7 | Adaptation, the replay and attempt analysis ("best punish here"), Claude as coach | the owner's sessions |

## Status

**E1, the search engine: built (2026-11-13).** `search PORT TARGET HORIZON BUDGET DEPTH
[KEY=VALUE ...]` (`src/host/engine.c`; Python `tools/melee_engine/search.py`). 72 macros:
on the ground wait, walk and dash in and out, jab, the tilts and smashes, grab, dash attack
(out of a run), shield, the four specials, wavedash in and out, a plain hop in and out,
short hops with each aerial (drifting in or not) and full hops with each aerial at the top;
in the air each aerial drifting in, not or out, drifts, fast fall, double jump; in shield
grab, up smash, jump, spot dodge, rolls, hold, drop; holding the opponent the four throws.
L is pulsed during aerials (any landing L-cancelled; `lcancel=0` to turn off). A line
reports its first move's length, so a player of it knows where to decide again; `moves=`
limits the first moves by name prefix (a drill's scenario). The search is a coroutine; its
frames run as a lookahead's do (undrawn, unheard, never ending the scene).

`tests/native/engine.py` (11 checks): the game untouched afterwards; deterministic; a best
line played for real does exactly the damage it was scored with (Falcon, 30 units from a
standing Fox: short hop nair, forward smash, 27%); with a shielding player's inputs given,
the attacks meet the shield; grab then throws are searched (a late move with a reduced
budget, as 4Stockfish's); about 14,000 simulated frames a second on the unoptimised build
(the native build has been `-O2` since 2026-11-15; the timings of this section are older).

Found on the way: a pure halving budget never reached a grab ranked sixth (it scores
nothing until its throw); every one of the best twelve now gets a reduced share first, and
holding the target scores (`held`, 20 by default).

Where a move ends (the fighter can act again) is read from the game, including its
interrupt flag, `Fighter.allow_interrupt`. The game's attacks clear it as they begin, their
scripts set it at the frame they may be cancelled, and only they read it; no other state
and no new match clears it. So after a fighter's first attack it stays set. Read in every
state, it ended a grab line on its second frame for the rest of the process (2026-11-15).
The engine counts it only in the states that read it, or once it has been seen cleared
since the state began (`follow_interrupt`, `engine.c`). A state that ends with its
animation ends in `Fighter_procAnim`, before `Fighter_procInput` reads the frame's input
in the state it ended into: the first frame a fighter can act on is the frame after which
it is first seen able to. So a branch point whose coming frame ends the state offers the
next state's moves (`moves_for`, the frame played ahead and undone), and a move followed
by another settles on the frame before (`settle_xy` with `eng.exact`: the frame undone,
from the last mark, the path played again); a normal landing's lag ends at its landing lag
(`ftCo_Landing_IASA`), not at its animation's end (2026-11-15,
`tests/native/engine_first_frame.py`).

**E3, the engine as the opponent: begun.** `tools/melee_engine/opponent.py` (`Mind`): each
time the fighter can act it searches, picks one of the best lines by a softmax over their
scores (`temperature`), plays that line's first move, and searches again. The actor's step
`{"do": "engine", "goal": {...}, "moves": "...", "until": "contact"}` hands it the
controller. `tests/actor/engine_opponent.py`: Falcon, Falco and Marth approaching a player
who stood, shielded, dashed or walked in or out, or dash danced during the wait: **72 of 72
approaches land** (the reactive opponent missed the dash dances), and 21 of 24 situations
saw more than one opening over three runs (short hop nair, fair or dair; a wavedash in and
a full hop dair; a dash in and a dash attack). 140 ms a decision headless, unoptimised.

**E2, shadow games: built (2026-11-13).** `tools/melee_engine/shadow.py`. `Shadow`: a
headless game that runs the draw pass, in a thread of its own, applying the live game's
frames and commands in order and answering searches asynchronously. `Mirrored`: the live
game (the window build) with every change also made in the shadow (the commands that
change the game, and each frame's inputs as the game was given them, a person's included);
the fighters' and random seed's hash compared every 120 frames. `LiveMind`: the engine
opponent for a live match. Every decision is for a frame still to come: while a move plays
out, the next is searched from where it ends (its remaining inputs as the search's
`preroll`); with nothing playing, the fighter holds still for the time a search takes
(measured) and the decision is for where that ends; each search is given the time there is
(`ms=`), and stops with the best found when it runs out.

`tests/native/shadow.py` (5 checks, the window build on a virtual display): 1,200 frames of
random inputs, the shadow the same game throughout; then the engine opponent live at 60
frames a second, deciding in the shadow, lands hits against standing, dash dancing,
walking-away and dashing-in stand-ins, 0 of 65 decisions late, and the two still in step.

Found on the way: a search switched the draw pass off before taking its root mark, so going
back to the root brought "off" back, and the shadow drew no more after its first search;
with no draw pass its effects drew random numbers differently, and 70 frames later a hit
did 1% more. Found by dumping a searching and a non-searching shadow and diffing them, then
`save 0`, a search, `hash 0` in one process: the first byte that differed was `host.draw`.
`tests/native/engine.py` now checks every byte after searches in a game that draws. Also:
rollback tracks the game heap 16 MB past its peak, so that what frames gone back over
allocated past it is undone too.

What it does not do yet: it still holds still a lot (searches on the unoptimised build take
about ten frames of real time, and "wait" often scores best); the drills do not use it; and
it plays against a player assumed to hold their input.

**E4, slippi-ai in the engine: first version (2026-11-13).** `tools/melee_engine/human.py`.
The policy server (`tools/melee_actor/policy_server.py`) now answers `peek: N` with the N
frames the model has already decided (with 18 frames of delay the next 17 are fixed; read
from its delayed agent's queue in play order, not `peek_n`, which gives the newest), and
takes `own: true` (its own port's real pad: a person's). `ModelPlayer`: a model of the
person, told what they really pressed, predicting their next 17 frames, which the search
plays against (`engine player`). `ModelBody`: the opponent character's model with its
attacks taken out (A, B, Z, the C-stick): it moves, dash dances, jumps, wavedashes and
shields like a person. `opponent.Blend`: the body moves the fighter every frame; every 4
frames the engine searches against the model of the player for an attack that lands within
its first move, and plays one of the best (a softmax) when there is one.

`tests/actor/blend.py`, Marth against a Fox model for 900 frames, three ways (one run each;
two runs so far):

| Marth | Dealt | Taken | Dash, run, turn frames | Jump frames |
|-|-|-|-|-|
| the Marth model alone | 67%, 20% | 28%, 77% | 85, 57 | 66, 70 |
| the engine alone (assumes Fox holds still) | 52%, 82% | 83%, 66% | 0, 0 | 2, 4 |
| the blend | 81%, 84% | 25%, 15% | 71, 145 | 58, 51 |

The blend moves like the model, hits like the engine, and takes the least: its commitments
varied (dash attack, forward smash, short hop nair and bair, an out-of-shield grab, up tilt,
Dolphin slash, Shield Breaker, a grab). Several model processes share the GPU
(`XLA_PYTHON_CLIENT_PREALLOCATE=false`; a third did not fit otherwise).

Not yet: the blend live (its searches in the shadow: `LiveMind` does it for the engine
alone); the drills on it; a transposition table and the history
heuristic; several sampled futures of the player (determinized search across shadows);
reinforcement learning (E6); adaptation (E7).

## Drills on the engine

The owner, 2026-11-14: "will this even be good for training mode scripts? How will it find
things that fulfill the function of the drill?" An engine that only plays to win would
grab, wait, or never approach. A drill's opponent is the engine held to a **contract**:

| Part | What it is | Anti-air (built) |
|-|-|-|
| The scenario | the moves allowed | the deck's aerial out of a full hop, nothing else |
| The situation | what must happen if the player does nothing | the aerial lands where the player is |
| The answer exists | searched from the player's side before the opponent commits | an up tilt, up smash or back air that hits it in the air before it lands, started no sooner than a person's reaction time (15 frames) after the jump |
| Wrong answers lose | the opponent follows the player, but sees a commitment only after its own reaction time | in the air it corrects drift and the aerial's frame; an anti-air thrown early is whiffed and punished |
| Variance | never the same twice | its own moment, place, jump, drift and aerial frame, chosen among the best by a softmax |

Then play to win (sparring, the Lab) is the same engine without the contract.

**The first drill on it: fox-anti-air, Opponent: Engine (2026-11-14), the default
there.** The owner asked for a dynamic drill, "where both players have to move".
`tools/melee_engine/jumpin.py`:

- `Footsies`: the opponent's movement before it approaches: dash dances, walks, stops, a
  crouch, at random lengths, keeping to a band of distances about the scenario's and on
  the stage, turning back to face the player (since 2026-11-15 `footwork.py`: each dash
  turned inside the character's initial dash, pivots, wavedashes, never a run turned
  around; `opponent-vocabulary.md`, Status). Its pads are planned some frames ahead, so a
  decision can be made for where they lead. (The slippi-ai body, `human.ModelBody`, can
  take its place; Falcon has no model against Fox.)
- `JumpIn`: from a random moment on (20 to 110 frames), every 3 frames within reach of
  the scenario's distance, it asks: if I jumped *now* (or `lead` frames on), which jump-ins
  land, against a player who stops? One of the best is chosen; then the answer check;
  then it jumps, or moves on and looks again. After 90 frames without one it looks at
  every jump and drift each time and closes in on the scenario's distance. In the air,
  every 3 frames: does the plan still land, the player going on as they are for a few
  frames and then standing (`eval=1`)? If not, the drift and the aerial's frame are
  searched again from there. A player's commitment (anything but moving about) is not
  seen until 15 frames after it.
- The drill (`tools/melee_course/drills/fox_neutral.py`): the clock starts at the jump;
  hit while the opponent is in the air with up tilt, up smash or back air is the success;
  the demonstration plays the very answer the check found.

What the engine gained for it (`src/host/engine.c`):

| | |
|-|-|
| `jump_in`, `jump`, `jump_out` | full hops with no aerial yet: the air's moves follow |
| `then=PREFIX,...` | the moves after the first, so a line is made of the drill's moves only |
| `split=N` | the best line for each of the first N moves, not just the first (up to 64) |
| The timing scan, `scan=STEP` | lines [FIRST] + a hold (`hold=`: the stick in, none, out, walking in or out, `ff_` with a fast fall) for K frames + LAST, every K tried. The branch point moves forward along the hold one frame at a time, its rollback records merged into one (`host_rb_merge`), so every timing costs about one playout. The macro tree, stepping 6 frames at a time, found landing full hops for Falcon's nair only with a fast fall, and none for his dair or Peach's fair; the scan finds dozens. `stop=1` ends a line at its first contact, `trial=N` follows LAST N frames, `near=D` presses only within D units, `from=K` only after K frames, `enough=N` stops after N lines connect, counting only contacts in PORT's states `want=S,...` (what the drill counts), `norun=1` ends a hold on the ground where it would run, pass the target or reach the ledge, `front=N` keeps only a line whose PORT stays on its side of the target from the line's start until its move is over (it can act, or it hit in the air and has landed) and the frame an answer pressed on the target's first frame out of shield stun hits (N frames: a frame-4 shine out of shield is `front=4`), whichever is later, the frames past the line's end played letting go (each line's SIDE and CROSS; "@ ok"'s last number the lines dropped) |
| `eval=1` | the pre-roll scored as one line ("plan"): a lookahead that honours `engine player` |
| Each line's AIR and STATE | the target in the air at the first contact, and what PORT was doing (an up smash, not a dash attack) |

`tests/course/anti_air_engine.py`, the four scenarios, the player's stand-in moving about
too until the jump (12 attempts each way, headless):

| The player, after the jump | Result |
|-|-|
| stops | the jump-in lands 11 of 11 (one attempt saw no approach and was not counted) |
| answers: sees the jump-in perfectly, but no sooner than 15 frames after it, and searches for an anti-air | success 12 of 12 |
| up smashes as soon as they can react | punished 12 of 12 |
| keeps dash dancing | lands about half the time (3 to 7 of 12 between versions): a dash dancer under a full hop is hard to hit in a match too; the drill calls it "No anti-air" |
| the demonstration | 8 of 8 |

48 attempts: 48 different jump-ins (frame, where, which line), 37 different lines; both
fighters moved before every one. Found on the way: aimed at a player "holding their pad",
a dash held was a run across the stage, and it jumped from 116 units at a Fox who then
stopped; the bodies dashed off the stage near the ledge (a dash and its slide carry 40
units); Falcon's dair, which lands only at a narrow spacing, waited up to 7 seconds until
half drift and the widened look were added.

## Thinking while a person plays: forks

The shadow games (E2) stay in step only if every command that changes the game is made in
both, from the match's start; the client keeps matches across drills, swaps opponents,
loads quietly, draws its own pictures. A game state cannot be copied from the window build
to a headless one either: they are different programs, and the state holds code addresses.
So the opponent thinks in **forks of the window game itself**: `engine fork IN OUT`
(`src/host/engine.c`) forks the process at the frame boundary; the copy stands at that
frame and answers searches, lookaheads and the state on its own pipes; it plays no frame
for real (`step`, `tick`, `quit` refused or ending it), skips the scene loop's render calls
(`gmscene.c` is built with them renamed: a window's graphics are its parent's), and leaves
when its pipe closes. It is exact: it is the game, at that frame.

`tools/melee_engine/fork.py`: `Fork(n)` (a game `search()` can be given), and `InFork`,
the opponent's thinker in a live match: each decision forks at its frame and runs in a
thread, for a frame some frames on; how far on (`lead_for(kind)`) follows how long that kind
of decision takes, the second slowest of the last 8 (a decision to jump: about 70 ms
headless; a correction in the air: a few ms when the plan still lands, capped at 24 frames
when it must be searched again). `melee_course/react.thinker` uses it whenever the game is
the window build, so the client needs no change.

Measured: a fork of the window build (950 MB resident, software rendering) takes 7 ms of
the frame, headless 1 ms; with one every 4 frames the paced window kept 16.7 ms frames (99th
percentile 17.6 ms). A fork finds exactly what the game would. In real time (headless,
paced at 60 frames a second): 6 of 7 jump-ins landed unanswered and 6 of 7 were beaten
answered, no frame waited. With the machine loaded by three other window tests (load 25
on 28 cores), decisions took up to 1.3 s: 4 of 8 landed, 6 of 8 were beaten. The drill in
the window build off screen (software rendering, loaded): 2 of 4 landed, 4 of 4 beaten.
The window build's forks search about 1.8 times slower than headless; on the owner's
desktop the GPU draws and the cores are free, which none of these runs had.

**How it feels live: `tools/melee_engine/feel.py` (2026-11-15).** The owner, playing
fox-shine-oos in the client: "the sheik is just missing ... and missing still". `feel.py`
plays a drill's scenarios as the client does (the course runtime, the drill's script,
decisions in forks of the window build at 60 frames a second; or headless, decided in the
game itself; `--load K` beside K busy cores) against stand-ins (the shield held, digitally,
by an analog press, or noisily as a controller holds it; a person waiting in shield who
walks a little now and then; one who lets go as the opponent commits; the frame-4 shine
out of shield), and records every commitment: the frame its decision was asked on and was
for, the frame it began, the line, the contact it foresaw and when, what really happened
and when, whether the player's pad left what the decision assumed, and (`--trace`) the
first frame the live game differs from the one the fork foresaw. The causes, each fixed:

| Cause | Evidence | Fix |
|-|-|-|
| A second decision, asked while the first one's line waited for its frame, came back after the line had begun and replaced it: `plan[i]` with `i` negative played the end of the new plan | live, 8 of 14 Sheik commitments replaced part-way, every miss among them; headless (decided at once) never | one commitment: once a decision has found a line, no other is asked, and a commitment that comes back while one is in play is dropped (`EngineOpponent`) |
| The drill's infinite shield was set by the driver between frames: live the shield was full, in a search it shrank as it was held | headless, 22 of 220 contacts 1 or 2 frames before the frame foreseen; against the frame-4 shine out of shield, 4 of 220 tries out of reach (Marth's nair, Samus's aerials: a first hit met the live shield up to 5 frames early) | the game keeps it (`shield P H 1`, `src/host/setup.c`): set again at every frame boundary, the frames searches, lookaheads and forks play included; the drill keeps it from its setup, the client lets it go when the drill is left |
| A committed line's held stick ran past the initial dash and, the fighter past the player, turned round in the run (the stick is toward the target each frame); once Falco ran to the ledge and turned (found by the movement helper) | headless, 86 of 220 lines ran, 507 TurnRun frames in them | the timing scan's `norun=1` (`engine.c`): a hold on the ground ends where its fighter would run, has passed the target or is 10 units from the ledge; `Commit` asks for it: 5 TurnRun frames left in 219 lines, every one landing |
| A body that plans again on its own (the new footwork's resync, an `ahead` padded with neutral pads) would have a line begin from where its decision never saw it | (a guard: with the old body the pads were always kept) | the pads the body plays while a decision is out, or its line waits, are compared with the pre-roll; one it does not keep to drops the decision |

Not causes: the draw pass (the window build's live frames draw and draw random numbers,
search frames do not; headless with the draw pass on gave the very same 220 results),
frame pacing (a frame over 18.5 ms in 1 of 1,000 unloaded), late decisions (a decision back
after its frame is dropped and asked again: lost time, never a miss), the player's shield
input (digital, analog, a noisy controller: every contact on its frame). A person's real
change of input is the one remaining cause of a miss, and the opponent now reacts to it: a
decision keeps the pad it assumed (`Contract.assumes`: Commit's, a shield held), and the
player leaving it is seen after the opponent's reaction time, as their commitments are:
a line not begun is dropped; one begun is checked again in a fork, kept if it still lands,
replaced by another answered one, or given up before its decisive press (`react`, the
`bait` stand-in: Fox gave up 14 lines against a player who let go as it committed).

Landed on a shielding player (the drill's part 3, every character of its deck, 20 attempts
each unless noted):

| | Fox | Marth | Puff | Falco | Sheik | Falcon | Peach | ICs | Pika | Yoshi | Samus | All |
|-|-|-|-|-|-|-|-|-|-|-|-|-|
| live, before | 91% | 78% | 95% | 79% | 95% | 91% | 100% | 95% | 95% | 82% | 91% | 212 of 236, 90% |
| live, one decision and the kept shield | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 218 of 218 |
| live, all of it (15 attempts) | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 154 of 154, one line cut short by the drill's reset |
| live under load, before | 72% | 94% | 78% | 81% | 100% | 69% | 94% | 83% | 81% | 76% | 88% | 148 of 179, 83% |
| live under load, after (before `norun`) | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 158 of 158 |
| headless, before and after | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 220 of 220 |

Under load: 20 busy cores, before and after played side by side, a load average of 26 to
42 on 28 cores; 15 attempts each; the window game below 60 frames a second (most frames
over 18.5 ms). Every line began on the frame it was decided for, before and after; what
went wrong before was the line itself. Decisions take 80 to 140 ms (the 90th percentile
180 to 320 ms) in the unloaded window build's forks; 15 to 20% of them come back after
their frame and are asked again (lost time: the body moves on, never a miss).

The frame-4 shine out of shield answered every attack headless after (220 of 220, every
contact on its frame; 216 of 220 before the kept shield). Against the shuffling stand-in,
live, 168 of 179 landed: 10 misses a change of the player's pad 1 to 18 frames before the
contact (the attack already pressed), one line cut short by the drill's reset; headless
251 of 258, the same kinds. A line cut short is one that had not landed when the drill's
part 3 reset (`within`: 300 frames from the reset); the slowest approaches commit some
220 frames into it (typically 40), before and after.

**The front of the shield (2026-11-15).** The owner, after the fixes above: "the CPU
often overshoots on the shield hit which is very very hard to punish with shine OoS".
`feel.py` now records where each commitment met the shield: the side it started on, the
gap at the contact along it, and the first frame the opponent was past the player up to
the frame a frame-4 shine out of shield hits (the first frame out of shield stun + 3), up
to its own landing or end and that frame, and up to its line's end; and the family of its
attack. Before, contacts were from the front (1 of 440 from behind), but the attacker
passed through; and a dash attack, which reaches and is answered from anywhere, was most
of what it committed to (the drill's part 3 against a shielding stand-in, 40 attempts a
character headless, 20 live in the window build on a virtual display; "after" is the
front of the shield, the drift-out short hops, the variety pick and the deck's new
scripts together):

| | Fox | Marth | Puff | Falco | Sheik | Falcon | Peach | ICs | Pika | Yoshi | Samus | All |
|-|-|-|-|-|-|-|-|-|-|-|-|-|
| past the player by the frame a frame-4 shine hits, before, headless; live | 2; 1 | 0; 2 | 4; 5 | 0; 0 | 2; 1 | 12; 5 | 3; 4 | 10; 5 | 11; 3 | 10; 4 | 5; 1 | 59 of 440; 31 of 218 |
| past the player by its landing or end, before, headless; live | 11; 5 | 10; 3 | 15; 10 | 6; 3 | 5; 5 | 17; 9 | 18; 8 | 12; 7 | 20; 6 | 15; 9 | 9; 5 | 138 of 440; 70 of 218 |
| after, headless; live | 0; 0 | 0; 0 | 0; 0 | 0; 0 | 0; 0 | 0; 0 | 0; 0 | 0; 0 | 0; 0 | 0; 0 | 0; 0 | 0 of 440; 0 of 218 |
| landed, after, headless; live | 40/40; 20/20 | 40/40; 20/20 | 40/40; 20/20 | 40/40; 20/20 | 40/40; 20/20 | 40/40; 20/20 | 40/40; 19/19 | 40/40; 20/20 | 40/40; 20/20 | 40/40; 20/20 | 40/40; 19/19 | 440 of 440; 218 of 218 |
| families, before → after, headless | 9 → 10 | 8 → 9 | 7 → 9 | 8 → 10 | 8 → 8 | 8 → 9 | 4 → 5 | 9 → 6 | 11 → 8 | 8 → 9 | 8 → 6 |  |
| the most common, before → after, headless | dash attack 30% → uair 18% | dash attack 45% → dash attack 18% | dash attack 30% → dash attack 20% | fsmash 20% → bair 18% | dash attack 30% → nair 20% | dash attack 28% → fair 20% | dash attack 38% → dash attack 38% | dash attack 20% → fair 20% | dash attack 22% → nair 22% | dash attack 28% → fair 18% | dash attack 48% → dash attack 22% |  |
| families, before → after, live | 7 → 9 | 8 → 6 | 8 → 6 | 6 → 10 | 6 → 6 | 6 → 8 | 4 → 5 | 8 → 6 | 9 → 10 | 6 → 6 | 6 → 6 |  |
| the most common, before → after, live | dash attack 30% → nair 20% | dash attack 55% → dash attack 30% | dash attack 30% → dash attack 35% | fsmash 35% → dair 20% | dash attack 32% → dair 20% | dash attack 35% → dair 25% | dash attack 42% → dash attack 42% | nair 35% → fair 25% | dsmash 25% → dair 20% | dash attack 30% → dash attack 30% | dash attack 35% → fsmash 26% |  |
| distinct lines, before → after, headless (40 attempts) | 32 → 37 | 26 → 34 | 29 → 34 | 34 → 38 | 32 → 34 | 30 → 33 | 23 → 24 | 29 → 35 | 32 → 39 | 31 → 35 | 26 → 33 |  |
| frames to the commitment (median), before → after, live | 49 → 47 | 38 → 152 | 50 → 86 | 48 → 48 | 37 → 74 | 49 → 85 | 40 → 172 | 38 → 51 | 54 → 61 | 42 → 147 | 64 → 111 |  |

Families that land on the front of the shield and are answered by the frame-4 shine,
from a shielding Fox 8 to 38 units away (each family's lines searched alone, with and
without `front=4`): every one of Fox's, Jigglypuff's, Falco's, Sheik's and the Ice
Climbers' that the shine answers at all survives it, some at fewer spacings; lost to it
(answered only through the shield or from behind): Marth's nair, fair and dair (spaced,
drifting out, they are safe from the shine), Falcon's forward smash, bair, uair and
down-B, Peach's nair, Pikachu's side-B, Yoshi's uair and dair, Samus's fair and uair.
Not answered by a frame-4 shine from any of those spacings, front or not (the attacker
acts first, or a second hit meets the shield in the answer's frames): most up and down
smashes, Fox's up and down tilts, Peach's tilts, forward smash, uair and dair, Samus's
nair, bair and dair; from a moving start a few come out all the same (Fox's up and down
tilts, Peach's down tilt).

The cause: nothing in a line said where its fighter goes after the contact. A short hop
drifting in, or one out of a dash with no drift, carries an aerial through the shield (a
dash attack slides past); the frame-4 shine, a sphere, still hits it, so the contract
answered it. The timing scan's `front=N` (`engine.c`, `front_ok`): a line counts only if
PORT never passes the target from the line's start until its move is over and the
answer's frame, the frames after the line's end played letting go as the opponent plays
them; `Commit` asks for it with `within`'s frames, and checks it again when the player
moves (`contracts.lands(front=)`). The short hops drifting out (`sh_X_out`) add the
spaced aerial. The deck picks for variety (`opponent-vocabulary.md`, `approach`): the
families drawn into a queue, three searched a look, one used twice in the last 8 waiting
while the opponent is patient. On a shield the contract also wants one hit in the
answer's frames (`behave.stun_over(clear=)`: Yoshi's two-hit back air told a jump three
frames late that the shield was hit again, where check.py's mistake is judged late). And a
lookahead takes 48 pads (160 since the recovering opponent: below), not 16 (`ahead.c`): live, a body's dash dances in the pre-roll
and a line's L-cancel pulses made more, and the decision failed ("16 pads at most": 106
of 750 decisions before, 587 of 1,476 with the variety pick, each one waited for again).
The cost: live, the commitment comes later for some (Marth's median 38 to 152 frames,
Peach's 40 to 172, Yoshi's 42 to 147): a family used twice waits for the others, each
look a decision in a fork; `Commit.CAP` (2 of the last 8), `PER_LOOK` (3) and the
patience (`EngineOpponent.PATIENCE`, 90 frames) set it. Tried first and dropped: one
family a look (even headless; live, Peach waited 180 frames and 7 of 20 attempts saw no
attack), every move a look with the family drawn among those found (the scan stops at
`enough` with what it finds first: Sheik's tilts never, Peach's dash attack 80%), three a
look with no cap (Jigglypuff's dash attack 70% live).

## Recovering: the opponent off the stage (2026-11-17)

The owner, asking for an edgeguard drill (`data/drills/fox-edgeguard.json`): "a big test
of the engine performance because it should be able to predict and adapt to the players
edgeguard. For example for fox, if it is firefox angling, and right before the angle is
locked in the player starts to drop and go for a bair to cover the ledge, the CPU could
change angle to go high. This should have options for reaction time of the engine so the
player can essentially choose their own difficulty. The goal of this is to get the player
amazing at edgeguarding by building a CPU that recovers very optimally to force the
player to adapt and learn more consistent options".

The first version stopped at the ledge (the drill judged the try there). The owner, the
same day, after playing it: "the CPU should still attempt to recover after a ledge grab
or aerial that knocks them down. They should try to make it back to the stage by any
means necessary, this needs to be a cat and mouse drill where the player has to adapt to
a CPU whos instructions are to get back to the stage (with mixups and options like shine
stalling, pound, late up B, side b stalling for marth, etc). We want realism here and a
reactive CPU that gives the player a vast amount of experience edgeguarding different
scenarios". So its one instruction now: stand on the stage again, free to act. It is over
only then, or when its stock is gone.

A recovery is not an attack that lands, so it is not the macro search's: it is the
behaviour `recover` (`tools/melee_engine/recover.py`; `opponent-vocabulary.md`), on three
host commands.

| Command | What |
|-|-|
| `launch P X Y PERCENT KB ANGLE DIR [JUMPS]` (`setup.c`) | a fighter knocked away by the game's own launch (`ftCo_8008DCE0`, as a throw's release calls it): the damage state its knockback gives, its speed and decay, its hitstun, the tumble. TM-CE's edgeguard event writes those itself (`Reset_CPU`, `src/edgeguard.c`); its hit strengths are the drill's. With the state reading H frames of hitstun, a jump pressed H - 1 frames later is the first that works (measured: a frame sooner is ignored) |
| `route PORT TARGET HORIZON pads [| pads]` (`ahead.c`) | a way back played ahead and undone: PORT's pads, TARGET's (what the player is expected to do), until PORT has caught the ledge, stands on the stage and can act, is hit or grabbed, or is lost (dead, or under the lower blast line). The reply says which and when, where, the landing's frame and the first free one, how close the target's hitboxes came, how near the ledge it came (for routes that fall short), and with `routep` the path frame by frame and whether it could be hit on each. `routeq` (and `routepq`) is over as lost as soon as the fighter falls 45 units under the ledge helpless, or with nothing left to press, instead of at the bottom: the same ends as `route` in 3,563 of 3,565 routes of eight characters (the two still in the air when `route` stopped). A route begun on the ledge ends on the ledge only once it has left it (a drop and a regrab). 22,000 frames a second headless: a 140-frame recovery in 6 ms |
| `hitboxes PORT FRAMES pads` (`ahead.c`) | where a fighter's hitboxes would be, frame by frame, if it pressed that |

**Where it is** (`recover.phase_of`), and what it does there:

| It is | Its routes (`recover.candidates`) |
|-|-|
| in the air | the drift; its jumps, now or later; each special (`recover.TOOLS`) now or later, after a jump or without; a stall first, then a jump, a special or the drift; an air dodge (a third as often: it leaves it helpless); over the stage in its tumble, a tech |
| in a special | the stick's direction (Fire Fox's angle until its 43rd frame), B again (a shortened Illusion), a jump (out of the shine) |
| hanging from the ledge | each after a wait of 0 to 38 frames: up onto the stage, a roll, an attack, a jump; or let go and then the air's routes with the jump it has again: a jump back on, a jump and an air dodge onto the stage (the ledgedash), a special, the ledge again |
| lying on the stage | up, an attack, a roll in or out, each after a wait |
| on the stage in lag | nothing: it waits to be free |

Its tools: Fire Fox, Fire Bird and Vanish at an angle; Illusion and Phantasm full or
shortened; Dolphin Slash; Falcon Dive; the parasol and the float; Belay and Squall Hammer
mashed; Quick Attack's two directions; Screw Attack; and the stalls, after which
something else follows: the shine held 0, 10 or 22 frames (a jump comes out of it),
Dancing Blade's first swing, Pound with the stick up, a bomb, Peach Bomber, Falcon's down
special (the jump back). A steered special's angles are aimed from where the fighter is
when the angle is read (one route played to there first): at the ledge, a little under
and over it, and two of a sweep.

**A decision** (`recover.decide`, 64 routes' worth): the routes that act at once are
always among them (each special now, and a jump and the special); three stalls; the rest
drawn evenly from all of it, later timings with the others. (In their order by time the
immediate ones took the whole budget, and nothing was ever flown late.) Each is played
ahead against the player going on with what they are doing (their pad three frames more,
then let go: an attack begun plays out, a ledge held stays held). The score:

| | |
|-|-|
| standing on the stage, free | 100 |
| hanging from the ledge | 80, 30 less for each time it has caught it on this recovery (it does not hang there for ever) |
| a landing's or a getup's lag within the player's reach (15 units and 1.6 for each frame of lag) | up to 70 less |
| the frames flown with nothing left to change (helpless after a special or an air dodge), past 25 | 0.35 each, 40 at most |
| what the player could cover (below) | 140 times the share, 90 at most |
| the jump kept, in the air | 4 more |
| hit | -120 and its damage; lost: -300 |

One of the best (within 30 of the best) by a softmax, one weight for each kind of route,
the kinds flown lately (kept from one attempt to the next) drawn less. Where nothing
reaches, the four routes that came nearest the ledge are played again at every timing 8
frames either side.

**What the player could do** (`recover.threats`, `exposure`). A route that ends well
against a player who does nothing more may pass through where they can strike. A player
in the air is committed to an arc: each decision plays them ahead alone through the five
aerials and the down special, pressed now and 5, 10, 16 and 24 frames on, and keeps the
hitboxes frame by frame; a route whose body is in one at that frame, and can be hit (not
intangible: the ledge's catch, a getup's first frames), is exposed to it. A player on the
ground can wait and strike whenever it arrives: their smashes and down special are played
once, and where those reach is guarded for as long as they stand there (`recover.guard`);
the route's checks, every 4 frames, weigh that too, so a player who walks to where it
would land is seen. So a player standing at the edge keeps it from landing beside them
and from getting up into them; one who has jumped off the stage threatens the ledge now
and not the stage above them, and not in a second: it goes high, or stalls and comes
later.

**A ledge the player holds, or can take** (`recover.View`, `score`). The owner, after
the rework: "things still need to be smarter, for example fox will sideb to ledge even if
the player is on it". A ledge the player hangs from is theirs: a route that ends on it
got there by hitting them off it, and is worth 40 less (they have every ledge option
before that); with the stage in reach it goes to the stage (4 of 4 seeds). With only the
ledge in reach and the player just on it, not to be hit, it comes a few frames later,
once they can be, or, when nothing reaches at all, flies the route that would reach if
they let go and that acts last: it waits as long as the game allows and decides again
on the way. A player standing within 60 units of the ledge, free, can take it: 38 frames
after they see where it is going (their reaction, 15, and a wavedash back off the edge,
23; more from further in). A special to the ledge that takes longer than that from its
first frame, Fire Fox's 60, is worth 30 less; a quick Illusion is not.

**What it remembers** (`memory["outcomes"]`, `route_key`). What each route came to (it
stood on the stage, it was hit, it was lost), the last ten, kept from one attempt to the
next: a kind of route (its last tool and its end: "side_b>ledge") that got it hit or
killed among the last eight is worth 25 less for each time, three at most, so what the
player has found an answer to is flown less, and comes back once other routes have
worked. (An
opponent's memory was only its approaches' until now: `script.Opponent` and
`JsonDrill.op_memory` keep all of it.)

**Reacting** (`recover.Pilot`). The route is checked again every 4 frames and decided
again when it no longer ends well or is worth 25 less. What the player commits to
(`recover.commitment`: the ground left, a double jump, an attack, a special, the shield,
a dodge, the ledge taken or left) starts a clock: until `react` frames have passed the
opponent decides nothing, and then decides with what it sees. Moving about on the ground
is not a commitment: that it follows as it happens. A hit, the ledge caught and a
knockdown end the route it was on, and what was being decided for it is dropped (the
first version used such an answer after a hit and took the client down; a fault in its
thinking is now said and survived while a person plays, `behave.Recover.step`). `react`
is the scenario's (15), or the player's: CPU reaction, 30 to 3 frames, in the pause menu
and Settings. A decision made with a route in hand is smaller (two fifths of the routes,
a copy of the game for every 8) so that it comes back in time, and one that comes back
a few frames after its frame is still used if what was played meanwhile is what its
route begins with (a route that waits, as most do).

**Side by side** (`recover.Team`). Sixty routes one after the other take a third of a
second, too long for an opponent that reacts in a quarter. A decision forks the game it
is made in six times (`engine fork`: a forked game may now fork too, so the game a person
watches still pays for one fork) and plays its routes in those copies, each answering in
a thread. Headless a recovery's thinking, checks and all, takes 250 to 600 ms over its
150 to 270 frames; live, in forks of the window build on a virtual display, a decision
took 235 to 326 ms, 1 of 3 back after its frame (`tests/client/edgeguard.py`; that rig
draws in software beside it: on a desktop whose GPU draws, the cores are free). That
was the first measure, of two tries; what came of answers back after their frame, and
the deadline a decision has since, is "It fell without a press" below.

`tests/engine/recover.py` (37 of 37, headless; the nine added 2026-11-17 are in "It fell
without a press" and "Flown as a person flies" below): the launch's state, hitstun and tumble; a
route played ahead says where it ends, leaves the game as it was, and played for real
ends there on that frame; one begun on the ledge gets up onto the stage, intangible on
the way; Fox, Marth, Sheik and Jigglypuff stand on the stage again from six starts each
by more than one kind of route, some by the ledge and up from it; in ten recoveries each
Fox stalls with the shine, Marth with Dancing Blade, Jigglypuff with Pound; the same
seed, the same route; hanging from the ledge it gets onto the stage with the player far
away and with them at the edge; knocked out again on its way (its answers at once, and 6
frames late as a fork's) it goes on from where the hit left it; the ledge held, taken or
within the player's reach, and what it remembers, as above; six tries of a session each
with its own start, damage and place; the first part's opponent (`to` "ledge", `tools`
"jump") falls past a ledge held; and the owner's example. Fox, 62 units out and 18 up,
with the player standing at the edge: of sixteen seeds he charges Fire Fox at the ledge
in three (they could take it: the less likely choice now); 30 frames into the charge (13
before the angle is read) the player jumps off the stage and back airs.

| Reaction | What Fox does |
|-|-|
| 3 frames | in all three, 4 frames after the jump the stick is aimed onto the stage (40 or 60 degrees up) and he lands there unhit |
| 30 frames | nothing is decided before the angle is read |

`tools/melee_engine/recoveries.py` (the drill's own starts, read from its file; either
ledge, headless; "back": standing on the stage again):

| The player | Back |
|-|-|
| does nothing, the eleven characters, each of the ten starts twice | 218 of 220: both losses Yoshi without his double jump, a start now left out for him |
| takes the ledge late (a wavedash back as the opponent comes within 75 units) and holds it, six characters (Fox, Marth, Sheik, Falco, Captain Falcon, Pikachu), normal and shallow starts, 48 recoveries: reaction 30, 15, 3 | 25, 31, 32 |
| jumps off and back airs the ledge: 30, 15, 3 | 43, 45, 47 |
| stands at the edge and down smashes: 30, 15, 3 | 41, 42, 43 |
| takes the ledge at once and holds it: 30, 15, 3 | 47, 47, 48 |

(The stand-ins are crude: each does one thing and does not aim or follow up, and they
start where they were written for, 15 units in with their back to the ledge, not where
the drill draws the player. What it remembers, against the late ledge: Fox, Marth and
Falco, ten recoveries each from a normal and a shallow start, 37 of 60 back, and 30 with
each recovery forgotten (`--forget`); Fox 9 of 20 against 5: from a normal start 9 of
his 10 go by Illusion to the ledge when he forgets, 4 when he remembers. The late ledge
still beats Fox more often than not: from a shallow start little but Fire Fox to the
ledge reaches, and the ledge taken after the angle is read is the right answer to it. A
ledge taken early is no edgeguard against a special with a hitbox: once the 30 frames of
intangibility are over, Fire Fox, Dolphin Slash, Vanish, Quick Attack and Screw Attack
hit Fox off the ledge and take it, which the opponent finds by playing it. The drill's
first part has the opponent come back with its jump alone for that reason.)

**Every try its own** (`melee_course.engine.Session.run`). The owner, of the drill in
the client: "it still feels like rigid scripts ... it is always the same percent and
always the same starting position". The client never numbered its tries, so every try
of a session drew the same random numbers: the same launch, the same side, the same
choices of the opponent (for every drill with a scripted opponent, not this one alone).
Tries are now numbered as they come; a demonstration takes the last try's number, and
the coach's replays the number of the try they show. And the drill draws more
(`drill-format.md`, `launch`): where the opponent is hit from and where the player
stands and faces, with its damage, each time; ten starts: TM-CE's four strengths, one
with the double jump gone, hit low off the edge, already off the stage with its jump or
without, coming down from above, hanging from the ledge (the starts as they were that
day; what they are now is "Not next to the stage" below).

**It fell without a press** (2026-11-17, the owner: "many of the drills the CPU will
just SD (i.e. do nothing, no side b, no up B, etc.)"). Headless it never did; in the
client, at the console's pace, it did in 8 tries of 33 with the player standing still.
Four causes, each fixed:

| Cause | What happened | Now |
|-|-|-|
| An answer back after its frame was thrown away | A decision is made for a frame some frames on. The lead followed how long decisions took, a third to half a second in the client; one back a few frames late whose route began at once was dropped and asked again, as late each time. From high or far out, where routes are long to play ahead, none ever came in time: "0 decisions used, 3 to 10 late", no press | A decision has a deadline (`decide(deadline=)`: the frames until its frame less a slack measured from how late the last ones came, `Pilot._paced`), plays the routes that act at once and the others in turn, and answers with the best of those played ("partial"; it is made again with that route in hand while there is time to change it). The lead is 14 frames, a person's reaction, or the hitstun left if that is longer. An answer that is late all the same is flown from the frame it came, and checked at once |
| The pads until a decision's frame were not the ones it was made with | Hit off the stage with less hitstun than the lead (the starts off the stage and from above: 10 to 20 frames), the decision was made with the stick let go until its frame, and the pilot drifted once the hitstun was over: the answer did not fit what was played, and was dropped. The next came a lead later: a first press 50 to 70 frames after the launch | The pads until a decision's frame are decided when it is asked and played as promised (`Pilot.promise`) |
| The damage taken off the screen | A fighter in the magnifier takes 1% a second (fighter.c, `dmg.x1910`). A route ended "hit" at any damage and the pilot dropped its route at any: knocked far out or high, every route was "hit", none good, and each second what was being decided was thrown away | `route` (ahead.c) leaves the magnifier's damage out; the pilot takes damage for a hit only with hitlag or a damage state begun. `tests/native/offscreen.py` (the window build: the headless one has no camera) |
| Nothing ended well | The best of the bad was often a drift that fell past nearest the ledge; with the ledge held, each decision put the wait off for a later one until none reached | It goes for it: the best of the routes that do something. A route it waits on for a ledge is kept while it would still reach. From high, where a rough answer found nothing, it drifts on with its jump and specials kept and decides again at once |

Also: a route of more than 48 pads (the Ice Climbers' side special mashed, after a
pre-roll) failed, and the whole decision with it, silently: 160 now (`ahead.c` SEGS,
`control.c`'s line of 8,192), a route the game will not play is one route less
(`Team.map`), and a fault in the forked thinking is printed once where the client was
started (`fork.InFork._fault`: nothing showed them). A decision's copies are made by
doubling (`recover.copies`: seven one after the other took 105 to 130 ms beside the
client, half a decision's time; 46 to 57 now), the player's attacks are played beside
the routes, and the thinking threads get the interpreter every half millisecond
(`sys.setswitchinterval`). Starts that leave a character no way back when it first acts
a reaction after the launch are narrowed or left out for that character
(`recoveries.feasible`, `--feasible`).

Measured in the client at the console's pace, on a virtual display, with a scratch
harness that plays many tries and counts those that end without a press (the client
test plays two tries at pace):

| The player | Before | Now |
|-|-|-|
| stands still | 25 of 33 back, 8 fell without a press | 33 of 33 back, none without a press |
| takes the ledge at once, down smashes at the edge, jumps out and swings, in turn | not measured with these starts | 31 of 32 back, none without a press (the one lost: Marth from high and far, a jump and Dolphin Slash that came up short) |

The first press came a median 10 frames after the hitstun ended (some routes wait on
purpose: the latest 101), and a decision on the clock played a median 12 routes, 5 at
the least. That rig draws in software beside the game; on a desktop whose GPU draws
there is more time for routes.

**Flown as a person flies** (the owner, the same day: "Peaches will bait attacks and
then drift back to dodge, Captain Falcon will drift back in up B to mix up timings,
Foxes will up B from high angles ... We need to add more variety in the edge guarding
height ... Humans are naturally tricky"). Every route held the stick at the stage from
the hit to the landing. Now a wait and a route's end are flown one of several ways
(`recover.WAYS`, `ENDS`): hanging back, in and back out, the stick let go; at the end
back first, a fast fall, a weave. A special that drifts may be pulled back before it
comes in (`Tool.fade`: Falcon Dive, the parasol, Screw Attack, Dolphin Slash, Belay).
Peach, floating, may float on, pull back and come in, or let go (the float's own
candidates: until now a change of mind dropped her out of it). Pulling back is always
among the first routes played, so that an attack seen coming can be dodged within the
reaction time. A route flown some other way than straight in is drawn within its kind's
family ("jump>stage high fade" with "jump>stage high"), and one that begins with a
stall weighs 2.5 times: among so many ways in, the shine was hardly flown. An opponent
held to some of its tools (an example's, the first part's) comes straight in.

And the starts are high too (`data/drills/fox-edgeguard.json`; three of its ten kinds,
9 of the 22 weights): high beside the stage (95 to 150 up), high and far out, high with
the jump gone. They are placed there with a small knockback, not thrown: the same
knockback sends Jigglypuff three times as high as Fox.

**Not next to the stage** (2026-11-18, the owner: "some variants are still quite bad,
either they spawn way too close to the stage or even on the ledge which we don't want").
Measured for each start, where the opponent is when it can first act:

| Start, as it was | Past the ledge, least to most |
|-|-|
| TM-CE's weak hit | 21 to 39 |
| above the edge | -2 to 19 |
| high | 21 to 47 |
| without its jump (thrown, placed, high) | 17 to 50 |
| on the ledge | on it |

The weak hit, the start above the edge and the one on the ledge are gone, and the rest
are thrown harder or placed further out: ten kinds (TM-CE's normal, hard and shallow
hits; one with the double jump gone; low off the edge; already off the stage, with its
jump or without; the three high ones), and every one leaves it 45 units or more past
the ledge when it can first act (`recoveries.OUT_MIN`; `feasible` says where a draw
leaves it, `--feasible N` for all of them: ten draws of each start for each character,
1,075 of 1,080 with a way back and all of them 51 to 129 past the ledge; the five without
a way back made a step milder, and later 952 of 952 on other draws, the first part's
among them). It is kept for each
character together with its way back: where a start cannot be both far enough and
recoverable it is left out for that character (Marth's low hit, Yoshi's launch without
its jump). The first part's start,
where the opponent comes back to the ledge with its jump alone, was left near at first
(21 to 35 out) and moved out the same day ("move part 1's start further out too"): for
each character the knockback and angle that leave it 45 or more out with the ledge
still in reach of its jump and its drift (54 to 93 out over 88 draws, 88 with a way).
Fox, Falco and Yoshi are thrown steep (70 to 74 degrees) for it: a fast faller has no
way from out there by its jump alone unless it is high, and Yoshi's jump reaches the
ledge from 55 out only from above (at 42 degrees not until 110 out).

Not yet: a model of the player beyond "goes on, then lets go", the attacks they have in
the air and the space they guard on the ground (a run to the ledge, a ledge dropped and
regrabbed, a jump back from below); DI of the launch; the wall jump and Samus's grapple;
aerials of its own on the way in (a forward air at the edgeguarder); an edgeguarding
stand-in that aims and follows up, to measure it against; the timing of its ledge
options against the player's own on the ledge. The routes' table is hand-written per
character (`recover.TOOLS`); what a route comes to is the game's.

Not yet: the other drills on the engine (E5: wavedash back, shine out of shield, then the
rest, each with its contract); the slippi-ai body and model of the player in the drills;
several futures of the player (a jump-in that lands whether they stop or go on); faster
searches; TT and history; E6, E7.

## Answers ready before the player chooses: the tech chase (2026-11-24)

The owner: "does our engine do tree searches? For example from any given state, does it
form the optimal inputs from the possible predicted inputs? ... With this we could
possibly precompute a bunch of optimal reactions from likely inputs from a state". Then:
"Yes let's implement this now for escape the tech chase. I want to explore this
technology so we get a solid engine before implementing more drills".

Until then the search found the opponent's lines against one future of the player, given
beforehand. `chase`, the step that covers a tech, stood still until it had seen the
player's option, its reaction time late, and only then searched: the answer came the
search's time later still, from wherever it stood. Against stand-ins who tech and jump on
their first free frame it caught 23 of 96 (Sheik and Captain Falcon, reactions of 15
to 30 frames).

### The tree

Thrown at the floor, the player has four options and no others: a tech in place, a tech
rolling toward the opponent or away, no tech. That is the tree's middle level, and it is
small enough to search whole before the player chooses (`tools/melee_engine/chase.py`):

1. **How the opponent waits** until it has seen the option (a stance): standing; a dash
   or a walk toward where they land for some frames, then standing; a dash away
   (`stances`: five or six, those that fit how far it has to go); or a read, the cover of
   one option begun without waiting to see it.
2. **The player's option**, each played ahead in the game (`tech_options`): where it
   leaves them and the first frame they can act again are the game's own, for this throw
   at this damage. It shows on the frame they land and is seen `react` frames later.
3. **The answer** from the frame it is seen: the engine's timing scan (a hold, then a
   grab or an attack) with the stance as the search's pre-roll and the option as the
   player's inputs. "sure": it connects before the player can act again, whatever they
   press then; "late": only if they do nothing in time.

`table` is that tree as a table: each stance, and under it the answer to each option.
`choose` takes a stance (since 2026-12-24 by solving the table as a game: "The player's
replies" below; before, the best on average with a late cover worth 0.3, by a softmax). When the option is seen its
answer is played from that frame: the reaction is the reaction time, with nothing left to
think about. The opponent's step is `chase` (`behave.Chase`); what the player chose is
kept in its memory from try to try.

    python tools/melee_engine/chases.py --cpu captain-falcon --react 15 --show

What the table says (Fox at 20% on Final Destination; `tests/engine/chase.py`): Sheik,
reacting in 15 frames, covers all four surely standing still. Captain Falcon standing
still covers one of the four surely; dashing 8 or 12 frames toward where Fox lands and
then standing, all four. Sheik reacting in 30 has no stance that covers all four; where
no stance covers an option by reacting (the tech in place), its read is in the table, and
loses to the other three: chosen 40 times of 40 against a player who has teched in place
eight times, never against one who has shown nothing.

### The player's replies: a matrix game (2026-12-24)

The owner: "we definitely want to look into like the search tree". Where an answer is
not sure the player can act before it lands, and what they then do is a further level:

- **The replies** (`tree=N free=F` on the engine's timing scan, `src/host/engine.c`):
  nothing, shield, spot dodge, roll in, roll away, jump in, jump away, down B, jab, grab,
  each from the player's first free frame. The opponent's answers are played against
  each in the game: caught 1, neither 0, hit first -0.5.
- **The mix.** Neither sees the other's choice in time, so the outcomes are a matrix
  game, solved by regret matching (`src/host/nash.c`; `engine solve ROWS COLS U...`
  solves any): how often to give each answer, and `chance`, what that is worth whatever
  the player does. Only the answers and replies that matter are searched: it starts from
  a few and adds the best answer to the mix so far until none is better (a double
  oracle).
- **Late replies** (`slack=W,W,...`): how likely a reply is to begin 0, 1, 2, ... frames
  after it could. Without it the tree assumes a frame-perfect player and calls answers
  that catch people worthless. The weights in `chase.TREE` are a guess, not measured.
- **The stances** against the player's options are a game of the same kind (`choose`): a
  mix, so that no option is safe against it.
- **Habits** (`prior`): the opponent plays as if the player repeats themselves with a
  probability that grows with what it has seen (`TRUST` at most), and as if they know its
  mix otherwise. A habit is read; a player who changes finds little left open.

- **Sure answers first** (`sure=F`): the scan used to stop at three answers that connect,
  even all late with a sure one still to come (7 of 99 cells). Past three it now goes on
  with only what can still land before the player is free.

Reaction 24, 20 chases each of 18 pairs of an option and what the player does next (a
frame late), nothing remembered (`--forget`): the lowest pair, which is what a player who
knows the opponent gets, and all 360:

| | Before | Now |
|-|-|-|
| Sheik | 0 / 280 | 15 / 290 |
| Captain Falcon | 0 / 232 | 4 / 170 |
| Sheik, remembering | 18 / 352 | 18 / 341 |
| Captain Falcon, remembering | 18 / 350 | 18 / 349 |

The replies take longer than the grab can be held, so the table comes in parts: every
way to wait by reacting, with its answers, before the throw; then, searched on while the
throw plays, the reads, and what the player can reply to the answers that are not sure
(`early`'s "rows"; `Chase._table_back`). In the client on the graphics card, frames after
the grab, middle of 27 throws (a machine that was also training a model): ways to wait 16
(24 of 27 before the throw), the whole table 44 (13 of 27 before the opponent can act, all
before the tech is seen). An opponent that has to choose how to wait before the whole
table is there takes its late answers for what the last table like it found
(`chase.learn`, `recall`).

Captain Falcon has no way to wait that covers a tech in place by reacting in 24 frames, so
he guesses: fewer catches in all, and no option that always escapes.

The game's own code is untouched. A search without `tree=` answers as it did before.
`chases.py --forget` keeps no memory: its lowest row is what a player who knows the
opponent would do. `--late N` or `--late 0-3` is how late the stand-in replies.

`tests/engine/chase.py` checks the solver on games with known mixes, and plays the tree's
answers against its replies frame by frame in the game: each comes to what the tree said.

### The general tree (2026-12-24)

The owner: "Is it only a tech chase search tree? Was meant to be a general engine". The
tree above knows one situation: four options, one answer, one reply. `game=1`
(`src/host/engine_game.h`; `search.game` in Python) starts from any position:

- **Both sides choose** among the macros their fighter's state allows (on the ground, in
  the air, in shield, holding a grab, lying down, on the ledge), each begun on its own
  first free frame. A side that is still busy goes on with what it does.
- **An exchange** ends when a side can act again, and no sooner than `react` frames unless
  something connected: what the other chose could not have been seen before.
- **Its outcomes are a matrix game** scored by damage, stocks, place, hitstun and lag,
  `width` moves a side at first, one of each kind (defend, strike, grab, retreat,
  approach, wait), then those left out come in one by one until none beats the mix.
- **Deeper**, the cells both mixes meet in most are searched on from where they end, one
  at a time, the game solved again after each: there is an answer at any moment.

What it leaves out: a side free early waits for `react` before it chooses again (a jab
into a jab is not found unless the first connects); a hit fighter does not steer its
flight; no transposition table. No drill uses it yet.

**Spread over copies** (`tools/melee_engine/general.py`, `think`). Settling one exchange in
one game took 386 ms (median of 18 positions, 19 to 1,069). Its parts depend only on the
position, so forked copies standing at the same frame take them one at a time: `list=1`
(what each side may do), `try=SIDE:MACRO` (one move alone), `a=PADS b=PADS` (one pair, and
with DEPTH over 1 searched on from its end). The choosing between them is done in Python.
Measured on the same 18 positions (2026-12-24): one exchange settled in 107 ms (median;
worst 254) with 8 copies, 86 (worst 200) with 12. Held to 100 ms it loses 0.4 to 0.7
points against the best reply (median; one game: 14.3), though 17 of 108 answers still
lost more than 5: when time ran out, moves that had just come in were guessed from their
solo trials, looked better than all that had been played and got most of the mix. Such a
pair now counts as no better than the worst its move has shown (`wary`; mean loss 3.8 to
2.3 with 8 copies, no change with 12). Playing only the pairs the mixes use would save
nothing (250 against 254, simulated). Deeper, each copy but one searches on from a pair of
its own and is given the next as soon as it is back: busier than in rounds (56 against 46%
of a second with 8 copies), but the answers are no better, whatever `DEEP` is. Against a
table with every pair searched three deep a whole second's answer still loses 8 points
(median): only the pairs both would play are searched on, and what a player could do
instead is judged one exchange deep.

So the moves nearly as good as the mix are searched on too (`RIVAL`, `NEAR`). Left until
it is done (3.7 s, median, 12 copies) it now loses 0.4 points against that table on the 18
positions and 0.8 on 12 others (medians; without: 5.0 and 3.1, done sooner). Within a
second there is time for about half of the pairs it wants: 2 points better on average with
12 copies at 300 ms (30 positions, 95%: 0 to 4), no sure gain with 8 or at 100 ms.
Moving the unsearched pairs by what searching changed the others (`SHIFT`) did not help.

Beside the client (off screen, at the console's pace, a thought of 100 ms from 8 fresh
copies every 30 frames): the frame pays 3.5 ms for its one fork, the other seven copies
take 24 ms, so an answer takes 132 ms. (They took 48: the game had run rollback once, and
each first copy wrote over that old mirror, shared, page by page. `host_rb_start` lets go
of it.) Frames over 18.5 ms: 1% without it, 6% with it. Not Python (thinking in another
process is as late) and not the fork: the game's drawing takes 12 ms of a frame's
processor time on a fast core, and beside busy copies the system moves it to an efficiency
core two thirds of the time, where it takes 21 (a processor with both kinds). So the
window build keeps to the fast cores where the system says which they are, and its copies
have every core (`src/host/cores.c`; `MELEE_ALL_CORES=1` turns it off;
`tests/native/cores.py`): 0.4% of frames late without thinking (1.8% before), 2.2% with it
(5.0%), 4 of 581 while it thinks (71 of 579) but for the fork's own frames.

Two faults of its score, found by playing it: a hit fighter about to land with no tech
planned was worth its hitstun alone, so not teching looked free (it now counts the bounce
and the floor); and with the other fighter past the ledge the centre was the best place to
stand (now that ledge is).

Three more, found the same way and fixed for this search only (the older ones must go on
saying what they said): `stage_half` takes the ledge on floor line 0 for none, and Final
Destination's is, so the stage ended at 60 and not 85.6 and beside the ledge counted as
off it (`game_half`); its techs were pressed at once and the stick let go, so a throw that
lands on the 22nd frame was never teched and every tech was the one in place; and its
getups were pressed in the bounce, where they do nothing. The older searches still have
all three.

**An opponent that plays by it** (`tools/melee_engine/player.py`; in the client, "Engine"
among the models in Versus and the Lab). When what it was doing runs out it searches from
the frame it will be free on, 18 frames ahead or as many as an answer takes, in a copy of
the game played on to there (`go=1`), and draws one of its moves by their shares. Off the
stage it is the edgeguard drill's recovery. Against the game's CPU, as fast as it goes:
`python tools/melee_engine/player.py fox marth --cpu 9`.

How good it is: `python tools/melee_engine/judge.py` plays it against slippi-ai's Master
model (on the processor; `--without home,habits,kept --without none` compares versions,
`--seeds N`, `--copies N`, `--out DIR` keeps the matches). Not against the game's CPU: a forked copy runs
that CPU's own brain, so the frames it "has not seen" are played exactly as they then
happen, and it wins 78 stocks to 2. `--model cpu` still shows the faults it has when winning.

Off the stage a position is worth what comes of it: `game_returns` plays a side home (the
rest of its pads, its jumps, up B aimed at the ledge, at once or first drifting in) and one
that does not get there has lost the stock. Asked by hand: `back=SIDE`; left out: `home=0`.
Against recover.py's Pilot at 45 spots (5 characters) it is right at 40 and never says
"back" where the Pilot fails; it says "lost" of Marth from far out without his jump (side B)
and of Jigglypuff without hers. A call costs 3 ms in the middle and up to 40, so answers
are remembered by where the fighter was; with somebody off the stage a decision of 100 ms
still plays 94 pairs, not 283. It stops the player falling by itself: against the CPU 2
stocks lost in 24 minutes, 12 without (and before it drifted in when helpless).

Measured 2026-12-24, Final Destination, 100 ms a decision, 20 matches of 120 s each (a
minute, with the range 95% of resampled runs fall in):

| Version | Stocks lost | Won | Dealt | Taken |
|-|-|-|-|-|
| none of the three | 1.35 (1.18-1.52) | 0.23 (0.10-0.33) | 67 (57-78) | 192 (179-206) |
| the way home only | 1.48 (1.25-1.70) | 0.25 (0.15-0.35) | 59 (52-67) | 198 (177-219) |
| `Habits` only | 1.48 (1.27-1.68) | 0.33 (0.20-0.45) | 62 (54-71) | 196 (184-209) |
| foreseen hits kept only | 1.43 (1.23-1.60) | 0.35 (0.20-0.50) | 68 (59-79) | 193 (179-207) |
| all three | 1.43 (1.25-1.60) | 0.28 (0.17-0.38) | 66 (57-76) | 199 (188-210) |
| all, reaction 12 | 1.38 (1.23-1.52) | 0.42 (0.25-0.60) | 78 (66-89) | 188 (173-202) |
| all, reaction 0 | 1.40 (1.23-1.60) | 0.30 (0.17-0.42) | 56 (47-66) | 182 (168-197) |
| as it is (way home mended, hits kept) | 1.40 (1.20-1.62) | 0.25 (0.15-0.35) | 67 (56-78) | 195 (183-207) |

None is clearly better or worse than another against the model. `Habits` is off
(`without=("habits",)`): with it the player was where the copy had them in 47% of the
decisions, 50% when they are taken to hold what they hold.

**Several guesses at once** (`tools/melee_engine/worlds.py`; off until it is shown to help).
What the player does in the unseen frames was guessed right about half the time, and a move
made for the other half's position hits nothing. The search stands copies in up to three
guesses of it (they hold what they hold; they do again what they have been doing; they
begin what the last search would have them do), each believed as often as it has been
right, and solves for one mix of its own moves against all of them, the player's best reply
in each (`host_nash_worlds`, `src/host/nash.c`). One exchange deep.

It does not help, measured 2026-12-25 with 12 copies and 100 ms (a minute, as above):

| Version | Matches | Stocks lost | Won | Dealt | Taken |
|-|-|-|-|-|-|
| one guess, reaction 18 | 20 | 1.52 (1.35-1.68) | 0.23 (0.10-0.35) | 59 (50-68) | 200 (189-212) |
| several, reaction 18 | 20 | 1.55 (1.30-1.80) | 0.40 (0.28-0.53) | 70 (60-81) | 205 (192-217) |
| one guess, reaction 12 | 60 | 1.33 (1.23-1.43) | 0.47 (0.41-0.54) | 83 (77-89) | 179 (172-187) |
| several, reaction 12 | 60 | 1.46 (1.35-1.57) | 0.58 (0.52-0.66) | 85 (79-91) | 188 (180-195) |

At reaction 12, several against one: stocks -0.02 (-0.20 to +0.16), damage -6 (-21 to +9).
After 20 matches it led by 0.70 stocks won to 0.38; in the 40 after that it was behind. The
guesses are too alike: 61% of the decisions had one left after those that end in the same
place were merged, and one of them was right in 66% of the decisions against 62%. And the
copies are shared: with three guesses time ran out before any pair was played in 31%.

**Can a trained model foresee the player?** Better than holding, not by much
(`python tools/melee_engine/foresee.py --out DIR`, 2026-12-25). Eight matches against
Master, 5,648 positions; each guess of the next pads played in a copy of the game with the
engine's own real pads. Right (within one unit) and in the same state after 12 and 18 frames:

| Guess | Right, 12 | Same state, 12 | Right, 18 | Same state, 18 |
|-|-|-|-|-|
| hold | 57% | 54% | 42% | 41% |
| `Habits` | 54% | 54% | 39% | 41% |
| `ModelPlayer.predict`, Grandmaster | 47% | 54% | 36% | 46% |
| `follow.py`, Grandmaster | 63% | 71% | 49% | 59% |
| `follow.py`, Diamond | 62% | 66% | 46% | 53% |
| `follow.py`, the pairing's specialist | 60% | 68% | 46% | 58% |
| `follow.py`, Master itself (the best there is) | 64% | 69% | 49% | 57% |

`predict` goes on from the model's own samples; `tools/melee_actor/follow.py` keeps the
policy's memory where the player's pads are all known and plays on from there, as it was
trained. Grandmaster foresees Master as well as Master does: what is left is the dice it
rolls. Alone on the processor 5 ms a frame and 32 ms for 12 frames ahead (49 for 18).
Nobody has measured it on a person.

**Playing by it** (`Player`'s part "model", off: `human.Foresight`, told every frame, in a
process of its own; where it does not answer in time, they hold). It does not play clearly
better. Reaction 12, 12 copies, 100 ms, 60 matches each planned beforehand, a decision there
only after the time it really took (`judge.py`; a minute):

| Version | Lost | Won | Dealt | Taken | Right | Same state |
|-|-|-|-|-|-|-|
| they hold | 1.46 (1.36-1.56) | 0.47 (0.38-0.55) | 83 (78-89) | 180 (172-189) | 61% | 59% |
| Grandmaster foresees | 1.44 (1.33-1.56) | 0.50 (0.42-0.57) | 87 (80-93) | 175 (168-182) | 67% | 73% |

Stocks +0.05 (-0.12 to +0.23), damage +9 (-6 to +23). Attacks hit 40% against 39%, were
beaten 19% against 21%. With Master foreseeing itself, over the first 20 of those pairings
and seeds, it does as Grandmaster does there (stocks +0.28 against +0.12 over holding,
damage +25 against +27). So not knowing the unseen frames is not what mostly loses it its
matches. An answer took 41 ms (15 of 16,804 too late), a decision 162 ms of its 200 against
123, 2% of them late against 0.2%. The model is kept on the processor's fast cores: on
slow ones one in eight was late.

**Tech chases stay with their tables** (measured 2026-12-25 on Falco, `chases.py --engine`,
240 chases a row, the player acting 0 to 3 frames late). Alone, the search caught as many as
the tables only for Sheik at reaction 15 (240 of 240 each). Sheik at 24: 136 against the
tables' 221 (197 with nothing remembered); Captain Falcon at 15: 125 against 240; at 24: 77
against 228 (126). It plans from one guess of the frames it has not seen, a player who
presses nothing, so for a missed tech. So `Player` gives its throws at the floor to
`behave.Chase`, as it gives recoveries to the Pilot (`without=("chase",)`: the search alone;
`chases.py --engine alone`). Only after its own throws: a knockdown by a hit is still the
search's. So handed over, on the same rows and seeds:

| 240 chases each | Tables | The search, its throws to the tables | The search alone |
|-|-|-|-|
| Sheik, reaction 15 | 240 | 240 | 240 |
| Sheik, 24 | 221 | 225 | 136 |
| Captain Falcon, 15 | 240 | 240 | 125 |
| Captain Falcon, 24 | 228 | 220 | 77 |

All eleven, the stand-in drawing its tech (`--each`'s mix, 660 a cell): 615 against 618 at
reaction 15, 425 against 446 at 24. Single characters differ by up to 26 of 60 at 24, both
ways: the draws are twelve. Jigglypuff catches 25 of 60 at 15 either way. **An up throw is
left to the search**: waiting for a tech after one let its combo go (Marth at 0%: 16.3 damage
before the player was free, 7.5 with a chase; Fox 26.9 and 19.0). At 60 frames a second, six
throws each, the search alone against the tables: Captain Falcon's down throw at 0% 14.8 and
20.0, at 120% 13.2 and 16.2; Marth's at 0% 16.2 and 19.5; Sheik's at 100% 21.7 and 16.5.

**In a drill** (the owner, 2026-12-25: "Our own AI model for the macro shape of the drill,
but the engine to make fine adjustments when interactions demand it"). `think` hands a
script's opponent to the search. `hybrid` (`tools/melee_engine/hybrid.py`) has two parts: a
body moves it (a script's step, or the goal-following Fox model once that is ready), and
the search plays each interaction. It takes over with the pads the body had already
decided, since it answers for a frame its reaction ahead, and gives the fighter back when
both stand free and apart. `tests/engine/hybrid.py` checks who has it when, without the
game; `tests/engine/think.py` runs `think` in it. No drill uses either.

**Against pressure on its shield** (`think` once its shield is hit, on the setup of
`fox-shield-pressure`: nine opponents, eight runs each, 72 a cell, a scripted Fox; the drill
and "15" at the drill's own reaction time of 15 frames; headless, one move deep). How often
it punished Fox; in nearly all other runs the pressure beat it. The gap: actionable frames
between Fox's first two hits.

| Fox's pressure (gap) | Drill, grabs at once | Drill, holds one hit | `think`, 15 | 14 | 12 |
|-|-|-|-|-|-|
| tightest (4) | 0 | 0 | 1 | 1 | 3 |
| multishine (4) | 0 | 0 | 0 | 1 | 2 |
| 2 frames late (6) | 0 | 62 | 0 | 0 | 13 |
| 5 late (9) | 64 | 64 | 36 | 46 | 52 |
| 10 late (14) | 64 | 64 | 58 | 53 | 62 |
| stops after one hit | 72 | 0 (shield breaks) | 70 | 62 | 63 |
| crosses up | 0 | 0 | 19 | 23 | 18 |

It varies its answer (a grab 30 of 72, up smash, spot dodge, down special, jump) and answers
a cross-up, but hardly ever holds through the first gap. As a third answer beside the drill's
two (the average of the two, worked out from these runs; percent punished):

| | Today | 15% at 15 | 30% at 15 | 15% at 12 | 30% at 12 |
|-|-|-|-|-|-|
| tightest | 0 | 0.2 | 0.4 | 0.6 | 1.2 |
| 2 late | 43 | 37 | 30 | 39 | 36 |
| 5 late | 89 | 83 | 77 | 86 | 84 |
| 10 late | 89 | 88 | 86 | 89 | 88 |
| crosses up | 0 | 4 | 8 | 4 | 7 |

Mistakes would go unpunished more often than today, so no drill has it. `check.py` on copies
of the drill with `think` in every attempt (Fox): every example passes, 11 of the mistakes
fail on "Hit", not on the "Shield grabbed" they name. `think` takes a `react` of its own.

**The hybrid with a script's body** (Marth and Sheik against a scripted Fox that dash
dances, walks in, attacks or shields; reaction 18, headless; about 8 minutes a row).
`Meeting` holds on for CALM frames, and until what the engine began is played out: without
the latter it gave the fighter back when the player was near again, for a frame or two.

| Body, CALM | Engine's share | Taken back within 30 frames | Dealt / taken a minute |
|-|-|-|-|
| footsies, 12: Marth | 78% | 13 of 42 | 146 / 45 |
| 8 | 75% | 15 of 53 | 146 / 41 |
| 6 | 73% | 10 of 55 | 136 / 41 |
| 4 | 72% | 8 of 55 | 143 / 34 |
| footsies, 12: Sheik | 73% | 27 of 74 | 175 / 34 |
| 8 | 73% | 32 of 84 | 175 / 35 |
| 6 | 79% | 26 of 72 | 213 / 44 |
| 4 | 73% | 30 of 83 | 190 / 43 |
| approach, 12: Marth (and one who stands still) | 90% | 28 of 53 | 230 / 47 |
| approach, 12: Sheik (the same) | 85% | 30 of 75 | 263 / 54 |

9 to 13% of the engine's frames had no reason left, 1 to 4% waited for CALM alone: mostly its
own move was still going (its fighter not free, or `at_rest` false). Over the 64 runs of a
CALM (both fighters) the engine's share is 75, 74, 76 and 73% for 12, 8, 6 and 4 (standard
deviation between runs 14 to 15), and every other measure overlaps too. So CALM stays 12; CLOSE
10 and 28, ROOM 2 gave nothing clearly better (three runs each). **A body must come in by
itself**: with footsies at a distance as its body it never attacked a player who stands
still; with `{"do": "approach", "moves": ..., "wait": [20, 80]}` it does (Marth 49 connects
in 1.7 minutes, Sheik 71 in 1.5). While the engine has it and neither is hit or held, they are
within 30 units 70 to 96% of the time; its fighter drifts away on balance and the player
comes in, but beside a player who only shields it stays by its own choice. Pads promised at a takeover are
the ones played but for 1 to 4% of them, mostly after a hit or a fall in between.

**With the Fox model as the body** (an experiment on an unscored mid-run checkpoint, the
goal a dash dance 40 to 60 units away; Fox against scripted Foxes and Marths, 50 runs, 11.3
minutes; not in this branch). The handover works: 161 takeovers, control back to the engine
within 5 frames of a handback once in 111, within 30 frames 30 times; no pad late headless.
At 60 frames a second, searches in forks: every frame of the
engine's under 6 ms, a takeover 1.4 ms at most. But a script asks its step for the pads to
come each frame (`sense.ask`), and right after a handback the model has none: `ModelBody`
with its `wait` of 1 s held 11 of 11 handbacks for 22 to 63 ms. With `wait` 0 no frame was
over 9 ms, and 2 pads in 0.9 minutes came late. So `wait` 0 beside a live game.

### Edgeguarding: the search as the guard (2026-12-25)

No drill has an opponent that edgeguards. Measured as one: the player is off the stage and
recovers (`recover.Pilot`, its usual reaction of 15 frames; Fox and Marth), started as
`fox-edgeguard` starts its opponent (its ten kinds of start, both sides, none without a way
back), and `think` guards. Beside it a simple guard: it stands 6 units in from the ledge and
runs `punish` whenever the player is committed within 35 units. Headless, 60 tries a row,
the same starts in every arm. With a guard that does nothing the player got back 120 of 120.

| Guard, reaction | Stocks taken | Guard lost its own (never hit) | Tries with a hit | Player back | Guard's frames standing still, off the stage, on the ledge |
|-|-|-|-|-|-|
| `think`, 15 | 24 of 480 (5%) | 2 (2) | 34% | 453 | 12%, 1.3%, 0.2% |
| `think`, 18 | 25 of 480 (5%) | 3 (3) | 32% | 454 | 14%, 1.2%, 0.2% |
| simple, 15 | 45 of 480 (9%) | 32 (23) | 41% | 423 | 19%, 3.1%, 0.0% |
| simple, 18 | 53 of 480 (11%) | 23 (16) | 41% | 419 | 19%, 3.2%, 0.0% |

(The simple guard has no way back of its own: off the stage it falls, also once the player
is back.) By guard and recovering fighter, each cell 60 tries:

| Who, guard and reaction | Stocks | Lost its own (never hit) | Tries with a hit | Hits off / on the stage | Back | Still, longest |
|-|-|-|-|-|-|-|
| Fox against Fox, `think` 15 | 3 | 0 (0) | 14 | 4 / 15 | 57 | 12%, 43 |
| Fox against Fox, `think` 18 | 2 | 0 (0) | 19 | 4 / 36 | 58 | 14%, 68 |
| Fox against Fox, simple 15 | 5 | 4 (4) | 19 | 7 / 23 | 53 | 19%, 125 |
| Fox against Fox, simple 18 | 4 | 4 (4) | 22 | 10 / 20 | 53 | 20%, 132 |
| Fox against Marth, `think` 15 | 1 | 0 (0) | 11 | 4 / 10 | 59 | 13%, 46 |
| Fox against Marth, `think` 18 | 0 | 0 (0) | 14 | 13 / 13 | 60 | 14%, 55 |
| Fox against Marth, simple 15 | 8 | 5 (5) | 31 | 12 / 36 | 50 | 21%, 126 |
| Fox against Marth, simple 18 | 7 | 3 (3) | 28 | 16 / 33 | 51 | 20%, 129 |
| Marth against Fox, `think` 15 | 5 | 0 (0) | 19 | 8 / 20 | 55 | 11%, 36 |
| Marth against Fox, `think` 18 | 3 | 0 (0) | 20 | 4 / 25 | 57 | 13%, 46 |
| Marth against Fox, simple 15 | 11 | 12 (7) | 29 | 12 / 31 | 46 | 16%, 142 |
| Marth against Fox, simple 18 | 12 | 6 (4) | 32 | 14 / 43 | 46 | 14%, 136 |
| Marth against Marth, `think` 15 | 6 | 0 (0) | 32 | 9 / 30 | 54 | 10%, 46 |
| Marth against Marth, `think` 18 | 5 | 0 (0) | 24 | 5 / 28 | 55 | 14%, 66 |
| Marth against Marth, simple 15 | 8 | 4 (4) | 30 | 12 / 29 | 49 | 15%, 151 |
| Marth against Marth, simple 18 | 11 | 1 (1) | 27 | 10 / 21 | 49 | 16%, 120 |
| Sheik against Fox, `think` 15 | 3 | 1 (1) | 29 | 8 / 51 | 55 | 11%, 45 |
| Sheik against Fox, `think` 18 | 6 | 1 (1) | 23 | 4 / 41 | 54 | 14%, 37 |
| Sheik against Fox, simple 15 | 7 | 0 (0) | 26 | 8 / 32 | 53 | 20%, 125 |
| Sheik against Fox, simple 18 | 4 | 2 (0) | 22 | 10 / 39 | 56 | 20%, 125 |
| Sheik against Marth, `think` 15 | 2 | 0 (0) | 19 | 2 / 27 | 58 | 12%, 46 |
| Sheik against Marth, `think` 18 | 2 | 1 (1) | 20 | 5 / 31 | 57 | 14%, 73 |
| Sheik against Marth, simple 15 | 1 | 3 (3) | 37 | 10 / 35 | 58 | 20%, 123 |
| Sheik against Marth, simple 18 | 1 | 4 (4) | 36 | 12 / 35 | 58 | 19%, 126 |
| Captain Falcon against Fox, `think` 15 | 3 | 0 (0) | 17 | 10 / 15 | 57 | 12%, 51 |
| Captain Falcon against Fox, `think` 18 | 4 | 1 (1) | 13 | 4 / 19 | 56 | 14%, 55 |
| Captain Falcon against Fox, simple 15 | 2 | 3 (0) | 9 | 2 / 9 | 58 | 21%, 125 |
| Captain Falcon against Fox, simple 18 | 4 | 3 (0) | 10 | 1 / 10 | 56 | 22%, 118 |
| Captain Falcon against Marth, `think` 15 | 1 | 1 (1) | 22 | 2 / 27 | 58 | 12%, 46 |
| Captain Falcon against Marth, `think` 18 | 3 | 0 (0) | 20 | 5 / 20 | 57 | 13%, 55 |
| Captain Falcon against Marth, simple 15 | 3 | 1 (0) | 16 | 5 / 13 | 56 | 22%, 118 |
| Captain Falcon against Marth, simple 18 | 10 | 0 (0) | 18 | 5 / 15 | 50 | 23%, 121 |

**Not good enough for a drill.** It is safe (5 stocks lost of 960 tries, never hit: Sheik's
up B past the edge twice and an attack over it once, Captain Falcon's side B off the
stage twice)
and it is weak: it stays on the stage, shuffles
and shields within 20 units of the edge, never holds the ledge, and hits the player mostly
once they are back on the stage. Standing still is not the fault (73 frames at most). The
faults, from its own decisions while the player was out (12 tries each for Marth and Sheik):

- It asks of a player off the stage only whether a plain way home or two, flown against a
  guard who does nothing, gets there (`game_returns`). Where neither does it counts the
  stock as taken already: 26 of 85 and 32 of 88 of its plans were worth 100 points and more.
  Then nothing it could do is worth more than waiting. The player has other ways and uses them.
- Where one does, the ways back are not the player's choices in its matrix. It guards
  against their next move, not against where they are going to be.

What it needs is what the tech chase has: a table of the player's ways back (the routes
`recover.py` already plays ahead: `candidates`), an answer to each searched while they are
still in hitstun, the ledge held and hits off the stage among them (only with a way back of
its own), a way to wait, and the answer on the frame the route shows. Built the same day: the
next section.

### Edgeguarding with their ways back known: the table (2026-12-25)

`tools/melee_engine/edgeguard.py`, the behaviour `edgeguard`, and the general player's use of
it (`Player.without` "edgeguard" plays without; so `think` and `hybrid` have it, and
`"tables": false` leaves it out). The three parts are the tech chase's:

- **Their ways back** are the routes `recover.decide` plays ahead (its `collect`), from where
  the player is, five at most kept to stand for the rest. A way shows on the frame it parts
  from the others and is seen the reaction time later.
- **The guard's waits**: where it is, 5, 16 or 30 units in from the edge, or on the ledge,
  taken by a recipe played ahead (a wavedash back or a hop, the run-up found in the game). A
  way no wait answers well may be answered without waiting to see it (a read).
- **An answer to each way out of each wait**, searched from the frame it is seen; from the
  ledge the attack, up and then a move, or dropped with the jump and an aerial. The ledge held
  is itself the answer to a way that only reaches the ledge. "Sure" if it lands before the
  player can do anything about it, else "late" (what each is worth: "When a sure answer
  misses", below). What a hit is worth is the share of the player's routes home that it
  leaves.

An answer counts only if the guard, having played all of it and hit nothing, stands on the
stage or has a route *onto the stage* (`safe`): the ledge does not count, since the player may
hang from it by then. The waits against the ways are a matrix game (`chase.choose`), the
player's habits leaning it within the same trust limit. The table is made again every 26
frames, when the player is on none of its ways, or is hit; what it changes begins the reaction
time after the position it was made from. Off the stage with nothing left to press, the guard
goes back the way recover.py does. Once the player hangs or stands, the engine plays on.

**"Already dead", measured alone first.** While the player was out, 30% of the old guard's
decisions (735 of 2,481) counted the stock as taken, and in 77% of those (565) the player got
back. With that rule off (`without` "home") 4% did. The play did not change: 33 stocks of 480
against 29 of 466. The rule was wrong and was not what made it weak.

**A lookup that took thirty times the game.** Searches now and then took 5 to 13 seconds.
93% of that was `host_dat_element` (`src/host/archive.c`): Final Destination's moving
background asks for "the next joint" of its model each frame while parts of it play, and each
was found by going through the stage file's whole table. The places found are now kept
(`src/host/places.c`, outside the memory a rewind puts back: kept inside it they were forgotten
with every line the engine tried), each asked of the archive again before it is used. It was in every program on the native build. A
copy of the game that did not answer in time is also no longer asked again (`fork.py`): its
late answer was read as the answer to the next question.

**Measured** as the section before measured the search (the same 480 starts a line, headless):

| Guard, reaction | Stocks taken | Its own lost (never hit) | Tries with a hit | Player back | On the ledge |
|-|-|-|-|-|-|
| `think` with the table, 15 | 164 of 480 (34%) | 3 (2) | 47% | 313 | 17% |
| `think` with the table, 18 | 133 of 480 (28%) | 4 (3) | 37% | 344 | 18% |
| `think` without it, 15 / 18 | 24 / 25 (5%) | 2 / 3 | 34% / 32% | 453 / 454 | 0.2% |
| simple guard, 15 / 18 | 45 / 53 (9%, 11%) | 32 / 23 | 41% | 423 / 419 | 0% |

| Guard against | Stocks at 15 / 18, of 60 | Its own lost | Tries with a hit |
|-|-|-|-|
| Fox against Fox | 33 / 29 | 0 / 0 | 27 / 24 |
| Fox against Marth | 18 / 17 | 0 / 0 | 28 / 21 |
| Marth against Fox | 27 / 15 | 0 / 0 | 33 / 29 |
| Marth against Marth | 12 / 11 | 1 / 1 | 33 / 20 |
| Sheik against Fox | 21 / 20 | 0 / 0 | 27 / 27 |
| Sheik against Marth | 11 / 9 | 0 / 0 | 27 / 23 |
| Captain Falcon against Fox | 25 / 21 | 2 / 2 | 20 / 18 |
| Captain Falcon against Marth | 17 / 11 | 0 / 1 | 33 / 20 |

**Can a person get back?** What the recovering side flew, both reactions together, and how
often it got there (the rest was hit, or fell with the ledge held). Under 15 flown: the
number alone.

| Way back | Fox: flown, got there | Marth: flown, got there |
|-|-|-|
| up B onto the stage | 134, 59% | 153, 44% |
| side B onto the stage | 148, 36% | 16, 88% |
| up B to the ledge | 116, 40% | 106, 76% |
| side B to the ledge | 116, 64% | (10) |
| air dodge onto the stage | (2) | 141, 72% |
| jump onto the stage | (10) | 87, 77% |
| drift onto the stage | 22, 82% | 64, 80% |
| steering in, onto the stage | 59, 56% | 18, 39% |
| drift to the ledge | (3) | 48, 81% |
| steering in, to the ledge | 24, 54% | (10) |

None of the ways flown often is always safe and none never works: 36% to 88%. Fox's side B
onto the stage is the worst, a jump or a drift the best.

**How long it takes.** 0.57 s in the middle for a table with 12 copies on the owner's machine
with nothing else of ours running, nine in ten under 0.78 (22 tables); 24 copies hardly help
(0.54), the longest single answer decides. A coarser search took 0.32 s and its tables looked
as good (what the best wait is worth on average: 0.773 against 0.772), but it *played* worse:
55 stocks against 85 in the same 222 tries. Judge a setting by play, not by its own tables.

**What it costs, and what was cut (2026-12-25).** Work of all copies, before: searches for
answers 33%, the player's routes home after a hit 22%, the guard's own way back 18%, finding
their ways 13%, the waits 13%, copying the game 1%. Eight routes in ten were lost ones, flown
to the bottom. Now a route that cannot come back ends there (`routeq`), the guard's way back
stops at the first one found, and an answer is not followed up once one as good as any is
known. Timed in turn with the old code on a busy machine (load 26 to 35, 12 copies): 0.72 to
0.77 s in the middle before, 0.64 to 0.65 after.

**Beside a game at real speed** (a table is for 30 frames on, `Guard.LEAD`, its last search
begun 10 before that, `SPARE`; no window, 60 frames a second kept by the harness). What made
tables late was one search begun just before the deadline; each is now given the time that is
left (the engine's `ms=`) and what it found by then counts. 240 tries each: 77 stocks at a
reaction of 15 frames and 80 at 18, 2 of its own lost in each, 3% and 2% of tables late (one
in five before). A guard that stands still takes none. Frames later than 16.7 ms: 0.15% and
0.08%, against 0.07% without thinking; the worst 57 ms, against 58. Not tried in the client,
nor by a person.

**The drill against it (2026-12-26, a draft).** `fox-recovery-mixup`: the player is Fox,
recovering; the guard is Fox, Marth, Sheik or Captain Falcon at a reaction of 18, `edgeguard`
while he is off the stage and `think` otherwise. Stand-ins (`recovery_habits.py`: headless,
60 tries a guard, 240 an arm, the same starts), tries back on the stage:

| The stand-in | Fox | Marth | Sheik | Captain Falcon | All |
|-|-|-|-|-|-|
| Fox Illusion onto the stage, always | 26 | 31 | 30 | 34 | 121 (50%) |
| Fox Illusion to the ledge, always | 31 | 32 | 28 | 35 | 126 (52%) |
| Fire Fox onto the stage, always | 29 | 43 | 36 | 38 | 146 (61%) |
| Fire Fox to the ledge, always | 36 | 39 | 41 | 42 | 158 (66%) |
| one of the four, drawn | 34 | 34 | 38 | 33 | 139 (58%) |
| the engine's own recovery (looks, and changes) | 34 | 36 | 39 | 41 | 150 (62%) |

(Marth standing still: 120 of 120, 20 an arm. The table is after the fix below; before it the
habits got back 601 of 960, the mix 148 of 240, the engine's own 162.) **A habit is not
punished more than a mix**: 551 of 960 (57%)
against 139 of 240 (58%). The guard remembers the ways from one try to
the next (the special they used, from the state's "move"; until 2026-12-26 only the last
frames of a way), but what it knows only moves where it waits: it answers what it sees.

**When a sure answer misses (2026-12-26).** Every answer begun in 400 of those tries (and in
four sets of 20 that stopped early) was recorded and replayed from a copy of the game
kept from its table's frame, with the planned pads and the real ones of each side in turn. Of 141 called sure 65 hit (46%). The 76 misses:

| Why | Misses |
|-|-|
| the hit was due after the player could act again | 42 |
| they flew another way: left it in the reaction time (24), or before what was seen (8) | 32 |
| they changed after the answer had begun | 2 |
| the guard was not where the plan had it; the answer began late; traded | 0 (3 of the 32 were hit first) |

So: a hit has to land by the frame the player is free. An answer is played ahead against up to
four more of the routes home that look like its way at the frame it is seen (`alike`), and
counts for the part of them it hits (`odds`); "sure" is 85% of them or more, and a way whose
special had been aimed by then. A way whose special should have begun is not seen in a player
who is in none. What each kind is worth is how often it hit in 480 tries: sure 0.85, late 0.75,
half of either where they had not chosen for good yet. Recorded again: 76 of 90 sure ones hit
(84%). On 240 tries from starts the values were not set on: sure 29 of 32 (91%), late 35 of 63
(56%).

| `think` with the table, the same 480 starts | Stocks taken | Its own lost (never hit) | Tries with a hit |
|-|-|-|-|
| 15, before / after | 164 / 193 (40%) | 3 (2) / 3 (2) | 47% / 51% |
| 18, before / after | 133 / 151 (31%) | 4 (3) / 2 (1) | 37% / 44% |

Beside a game at real speed the new code and the old, run at the same time on the same 192
starts: 69 and 75 stocks, no difference; hits in 84 and 72 tries; 1 and 3 of its own lost; 47
of 1,440 tables late (3%) and 36 of 1,526 (2%); 0.09% and 0.20% of frames over 16.7 ms. The
check against the other routes stops when the table's time is up; an answer it had no time for
is not called sure.

In the client, drawn by the graphics card (2026-12-26): 77 tries of part 2 over four runs, 5 of
their 301 tables late (2%), verdicts, resets, coach and guard right each time. Many
frames came 2 ms or more late (29 to 57% in the three longer runs), in the Lab as
much as in the drill (49% over two minutes against the Engine), and none of it is the drill's or
the search's: the game's own work is about 2 ms, and the rest is the wait to begin the next
picture (`MELEE_TIMING=1`, "begin"). The card sat at its idle clock (P8, 210 to 315 MHz of
2,130), finding the game too light to speed up for; with other work on it raising the clock
to 1,110 MHz, 12% were late. Measured on a virtual display, not on a desktop.

### A model as the hybrid's body, measured (2026-12-26)

Fox by `hybrid.py` against scripted stand-ins (Fox and Marth: a dash dance, a walk, an
attacker, one who stands still, one who shields), 15 s a run or until a stock, in real time,
the search at a reaction of 18; 30 runs a stand-in and kind, 300 a body. The model: the Fox
pilot v1 with look-ahead on the graphics card (`fox-pilot.md` on its own branch; the merge is
not pushed).

| Body | Damage a minute, dealt / taken | Exchanges won against the attacker | The search has Fox | Taken back within 30 frames | Body's frames at 35 to 65 units | Still player hit |
|-|-|-|-|-|-|-|
| Scripted `approach` | 339 / 25 | 187 of 349 (54%) | 85% | 263 of 530 (50%) | 49% | 60 of 60 |
| Model, go in with a nair | 358 / 14 | 239 of 308 (78%) | 82% | 228 of 444 (51%) | 58% | 56 of 60 |
| Model, dash dance at 40 to 60 | 194 / 19 | 136 of 263 (52%) | 53% | 74 of 404 (18%) | 79% | 6 of 60 |
| Model, dash dance, then in | 234 / 18 | 139 of 255 (55%) | 60% | 58 of 339 (17%) | 73% | 50 of 60 |

- **For keeping a distance and moving there, the model is the better body**; it needs a goal
  that changes, or it never comes to a player who waits. For pressure the script does as well
  as anything but the go goal, which hardly dashes (3% of its frames).
- Against a trained Marth the search had Fox 90% of the time: the body matters little there.
- **Short plans** (`ModelBody.plan` while a choice is worked out): 416 of 614 takeovers, by 2.3
  frames on average, some 16 frames of rest a minute. The search is told of the rest, so its
  first answer still fits: 4 of 614 did not, each time Fox was in another state by then (3 of
  the plans were short, 1 full). Holding the last stick instead changed nothing. Left as it is.

### Staying on the stage (2026-12-25)

A script's opponent could run, slide, hop or walk off the stage by itself. Counted in every
drill opponent that moves (21 drills, 355 scenarios with scripts of their own), against three
stand-ins that never attack (still; a dash dance; walks up and shields), until 60 frames
after the first contact or 600 frames (one seed each, 1,065 tries a row):

| | Falls before | After | Tries that played differently | First contact: tries, median frame |
|-|-|-|-|-|
| From the drill's own places | 26 (2.4%) | 0 | 29 | 603, 112 before; 615, 112 after |
| Moved to begin 25 units from the ledge | 68 (6.4%) | 0 | 98 | 568, 108 before; 596, 109 after |

Most often before, from the drills' own places: `fox-waveshine-usmash` 3 of 21,
`fox-running-shine` 3 of 33, `fox-wavedash-back-punish` 5 of 66, `fox-aerial-confirm` 4 of
60, `universal-asdi` 4 of 72; the drills with `approach`: 3 of 276
(`fox-shine-oos` 1 of 33, `fox-shield-then-punish` 1 of 60, `universal-crouch-cancel` 1 of
153, `fox-anti-air` 0 of 30). The soonest was 92 frames into a try;
19 of 26 came after two seconds or more.

What took it there, and what was done (`footwork.py`, `behave.py`, `script.py`):

- **A dash cut short.** A step ends in the middle of a dash, the plan that would have turned
  it is dropped, the next step stands, shields or plans anew: it slides past the edge
  (`brake`, `Brink`: such a dash is turned back first; a slide it stands in is dashed out
  of).
- **A wavedash slides further than planned.** The model keeps half of the speed the fighter
  had; the game keeps none. Out of a dash the other way Marth was planned at 6 units and
  slid 29. The edge is now judged by the real slide (`slides_off`), and a plan that would
  leave the stage from where the fighter really is is made again. The model itself is left
  as it is everywhere else: putting it right would move where every opponent's wavedashes end.
- **An attack that drifts off** (`approach`: a back air or down air beside the edge) is not
  chosen (`on_stage`: played ahead, 3 ms, within 65 units of an edge); a `move` that would
  end off the stage or within 4 units of the edge is not made.
- **A walk away from a player who keeps coming** (`hold` with the stick and `far`) stops
  before the edge.
- **A hop pressed on a frame the game takes no jump** ran on, the stick held, to the edge:
  let go of and pressed again.

Knocked off the stage, a script's opponent still has no way back: it holds the stick in and
falls, unless a step `recover` or `think` comes next. `tests/engine/script.py`, `edge` and
`edge_drills`.

The other tries of the count played the same frame for frame. The 27 drills whose opponents
use these steps pass `check.py` whole. `check_play.py fox-whiff-punish --runs 30`, a fixed
example against an opponent on the move, is right in 321 of 330 runs, 324 before.
`universal-crouch-cancel`'s last part is right in 1 of 15 there, before and after
(not looked into).

### Sheik's pause in the down throw (2026-12-25)

Measured earlier at 13 frames standing still at real speed. Measured again with the machine
quieter (copies of the game, console speed, 16 throws each, against Fox): 6.5 frames on
average at 100% (26 at most), 6.2 at 0% (17). Headless: 4.3 and 4.2. In every frame of it the
table was ready and its way to wait was to stand until the player's choice shows. So the
search has no gap to play in; the 13 was not seen again and its cause not found.

### When it is made

The answers are wanted before the opponent can first act after its throw, so the table
is asked for as soon as the situation is known: **when its grab connects**. The throw has
not begun; it is played ahead as the opponent's own next pads (the lookahead's `| pads`,
`src/host/ahead.c`; the stick pressed once the grab has settled, since one held from
before is no throw), and every stance begins with it. The search's `fresh=1`
(`src/host/engine.c`) keeps the throw itself from counting as the answer's contact. The
opponent holds its grab until the table is back, 18 frames at most (a held player mashes
out), then throws; the table's frames count from the frame they are thrown, whenever that
is. `chain_grab` with `chase` ends when the grab has them and leaves the throw to `chase`
(its `throw`).

The table is anytime (`early`): its standing row, the answers it must have, is handed
over as soon as it is searched, and the opponent reacts by it if the rest is not back;
the whole table, when it comes, replaces it unless an answer is already being played.

A direction held through the throw changes the fall. The table is for a player who holds
none; one who does is seen to leave the path it was made for (`off_path`), and the table
is made again from there (twice at most).

A missed tech is a second stage of the same kind (`getup_options`): lying there, the
player gets up, rolls either way, attacks or stays. Its table is asked for when the
bounce shows and acted on once the missed tech has been seen; each getup is tabled from
the first frame it can begin, and while the opponent stands waiting the answers hold for
a later one. One who stays down is hit after a patience of 10 to 34 frames.

### What is a tech chase

Hitstun must last to the floor: tumbling without it the player can jump, attack or air
dodge on the way down, and nothing is forced. The lookahead's rows carry the hitstun left
(`a_hitstun`), and `tech_options` gives none where it ends before the landing. Measured
for the top 11's throws on Fox: Falco's down throw and Yoshi's are no tech chase at any
damage; the drill's eleven (`chases.THROWS`: the down throw of Fox, Sheik, Captain
Falcon, Peach, the Ice Climbers, Pikachu and Samus; the forward throw of Marth and
Jigglypuff at 30%, Falco at 55% and Yoshi at 90%) each have all four options.

### Measured

Sheik and Captain Falcon against stand-ins who tech one way (each of the four) and jump
on their first free frame, three chases each (`chases.py`; the first version:
`--ahead 0`):

| Reaction (frames) | The first version | Now |
|-|-|-|
| 15 | 8 of 24 | 24 of 24 |
| 20 | 5 of 24 | 23 of 24 |
| 24 | 7 of 24 | 19 of 24 |
| 30 | 3 of 24 | 14 of 24 |

All four together: 23 of 96 before, 80 of 96 now (Sheik 44 of 48, Captain
Falcon 36 of 48). All eleven with their throws at a reaction of 24, the stand-in
drawing its tech anew each time: caught 44 of 88 (a spot dodge on the first free
frame) and 39 of 88 (a jump). Caught at 15, a mixup at 24 and beyond: the drill's
opponents react in 24 until the player chooses otherwise (CPU reaction).

What it costs, after the work below. Headless, in 16 copies of the game: 20 to 24
searches and 0.10 to 0.14 s for a player who has shown nothing; 0.23 to 0.28 s where
reads are searched too. Beside a game at the console's pace in the window build drawn by
the graphics card: 0.10 s in 12 copies (7 frames), 0.11 to 0.14 s in 6. In the client
(`tests/client/techchase.py --gpu`): the whole table is back 9 to 14 frames after the
grab connects, before the opponent throws (it holds its grab 10 to 15 frames for it);
drawn in software (the tests' virtual display), 15 to 19.

### Beside a game a person plays (2026-11-24)

The first measurements had the whole table 0.8 to 0.9 s in the client on the graphics
card, and frames late while it thought. The owner: "build the optimizations to make it
more optimized beside a live game; this is the entire use-case". Profiled first, one
answer's search alone in a copy:

| | Headless (85 MB) | Window build, graphics card (950 MB) |
|-|-|-|
| One answer's search | 84 ms | 154 ms |
| Of it, rollback's marks and goings back | 39 ms | 107 ms |
| A copy of a copy made ready (its mirror) | 33 ms | 33 ms |

So most of a search was not playing frames. What was done, in the order of what it gave:

1. **Which pages a frame wrote, from the game's own memory alone** (`src/host/rollback.c`).
   Rollback asked the kernel by soft-dirty marks, which can only be cleared for the whole
   process: every mark and every going back cost by all the process has mapped (0.9 ms and
   0.8 ms in the window build). Now the 70 MB followed are write-protected through
   userfaultfd's asynchronous mode (the kernel lifts a page's protection by itself at the
   first write) and one call lists the pages written and protects them again (the
   pagemap's PAGEMAP_SCAN, Linux 6.7). A mark: 0.044 ms in both builds. One answer's
   search: 49 ms in both. Soft-dirty stays for kernels without it (`MELEE_RB=softdirty`
   asks for it; `rb how` says which). Netplay's rollback, which marks every frame, has
   the same gain (0.53 to 0.056 ms a frame headless).
2. **A copy keeps its parent's mirror.** Each copy copied the 70 MB into a mirror of its
   own before its first frame. The parent's is the same memory: started once
   (`recover.copies` asks for it first), it comes with the fork, and only the pages a
   copy goes on to write are copied. 33 ms to 0.2 ms a copy. `host_rb_unsync` says when
   a game's memory has changed behind its mirror (a frame played for real, a command
   that places something): a copy made then makes its own. `MELEE_RB_VERIFY=1` compares
   every mirror kept with the memory, byte for byte; the tests ran with it.
3. **A read is searched only where the player's history could make it the way to wait**
   (`chase.EAGER`, `CLOSE`). A read's line and the answers from inside it were the
   table's longest searches, each waiting for the one before: they, not the number of
   copies, set how long the table took. 37 searches to 24 for a player who has shown
   nothing.
4. **The graphics card's memory is left out of a fork** (`engine.c`, `devices_in_fork`).
   343 of the window build's 581 MB are the driver's device mappings, and a fork copied
   their page tables into copies that draw nothing. A copy of the game: 3.3 ms to 2.0 ms
   of the game's own thread, and 482 MB to 138 MB resident.
5. **Copies are low priority** (nice 10): what the game and its client need of a
   processor comes first. With that, 12 copies beside a game are faster than 6 and made
   no more of its frames late (`Chase.LIVE`: half the machine's processors, 12 at most).
6. The lookaheads that only find the throw's first frame, or a tech's end, play no
   further than that.

| | Before | Now |
|-|-|-|
| The whole table headless, 16 copies | 0.33 to 0.47 s | 0.10 to 0.14 s |
| Beside a game at the console's pace, graphics card | 0.60 to 0.74 s (36 to 44 frames) | 0.10 s (7 frames) |
| In the client, graphics card: the answers / the whole table, frames after the grab | 16 to 23 / 48 to 55 | 9 to 10 / 9 to 14 |
| In the client, drawn in software | 25 to 33 / 68 to 74 | 14 to 15 / 15 to 19 |

Frames over 18.5 ms (a frame has 16.7) in the client while it thinks: drawn by the
graphics card 4 of 61, against 14 of 257 at other times (presenting to a virtual display
is that uneven by itself); drawn in software 9 to 12 of 77 against 1 of 250. Drawn in
software the game's own process is 900 MB of the renderer's buffers: the fork (5 to 9
ms) and the pages the renderer writes after it are what cost there, and what the owner
plays is the graphics card's.

Two readings corrected. `fork.py` said a copy costs more beside the client because the
thinking threads wait for the interpreter: a copy's cost follows the memory of the
process forked, and the client's Python is 0.4 ms of a frame. And this section first said
more than six copies were no faster because "the copies contend for the memory they copy
after the fork": it was the three things above (the marks, the mirrors, the reads'
chain).

Why a copy at all (the owner: "Why do we have to run an entire copy?"). The opponent
thinks by playing the game's own frames ahead, and a frame played changes the game's
memory: the game's state is one set of globals and one heap, and the game a person
watches has to go on meanwhile. So the frames are played in another process. A fork is
that for the least there is: it shares every page with the game and copies only those
it writes (about 135 for a stretch of frames), and costs 2 ms to make. Several, because
one game plays one line at a time. The game can also play ahead in itself and go back
(headless it does: `drill.Here`), but beside a person that has only what is left of each
frame, and a table is half a second of a processor's work.

The drill: `data/drills/fox-escape-techchase.json` (`drill-format.md`), every try begun
in the opponent's grab. Proof: `python tests/native/rollback.py` (9 checks: going back
against full snapshots, which way the written pages are found, copies and their mirrors),
`python tests/engine/chase.py` (17 checks: the options,
the table made held, at the throw's first frame and at its release, the stances, the
read, both chases against all four, the held direction, the getups, which throws are
tech chases, the format), `tools/melee_drills/check.py fox-escape-techchase` (92 cases),
`tests/client/techchase.py` (the drill in the client; `--gpu`: drawn by the graphics
card).

Not yet: thinking without forking the game a person plays at all (a copy kept in step
by the game's inputs, the shadow games above: the fork is still 2 ms of the game's own
thread on the graphics card, and 5 to 9 drawn in software); frame times on the owner's
own display (measured here off screen); the chase going on after a regrab
(a `loop` throws again; the drill's script stops there); several falls tabled at once (a
direction held through the throw is seen only once it has changed the fall); techs on
platforms and walls, knockdowns by a hit (the options are worked out for any fall in
hitstun, tested for throws), ledge options (still the first version). The same tree fits
other small sets of options: what a player does out of shield, from the ledge, out of
hitstun.
