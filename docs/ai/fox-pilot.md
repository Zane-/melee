# The Fox pilot: a Fox that can be told what to do

A policy for the native build (10.7M parameters, slippi-ai's network and
controller head, delay 18) that plays Fox from human replays and takes a
goal each frame: how far to stay, how to move, whether to attack, with what.
A script, the engine or a coach's words choose the goal; the pilot presses
the buttons. Code: `tools/melee_pilot/`, tests: `tests/pilot/`. Data,
weights and logs are outside git, in `~/melee-training/`.

Status is at the end. **The definitions below were written on 2026-12-24
before any training run counted; a threshold is not loosened and a measure
not changed after its result is seen.**

## The goal

`goals.py`; each part can be given or left out.

| Part | Values |
|-|-|
| gap | least and most horizontal distance, units |
| stance | dash_dance, stand, shield (crouch was dropped: check 1) |
| commit | hold (no attack, grab or special), go (start one within 45 frames) |
| move | nair, aerial (any other), grab, up_smash, dash_attack, shine, other |
| age | frames since the goal was given |

Labels are hindsight: a segment starts on a frame both are in neutral and
Fox is free to act, and its goal is what Fox went on to do. Shown to the
network 19 frames before the action it is about (delay 18 and one), as in
play. Each part is left out 30% of the time, all of them 12.5% more. The
labeller looks for stances (25 frames or more) and distances kept (within 20
units for 45 frames or more) and starts a segment shortly before or inside
one; a distance is mostly told alone, through the attacks in it.

## Data

`erickfm/slippi-public-dataset-v3.7` on Hugging Face (CC0), its Fox files:
55,846 files, 45,852 of them different. Split by the replay's MD5: 5% test,
5% validation, 90% training. Of the 41,600 used, 37,516 are Slippi 2.0.1
(the rest 2.2 to 3.9):
older than slippi-ai's own minimum (2.1.0) by one field, whether a fighter
is invulnerable. The pilot is never told it, in training or in play. Some
batches hold Slippi 1.7.1 replays too (3,017 of batch_03's 9,000): they do
not say who is in the air or how many jumps are left, and are left out.

## Playing it

`arena.py`: `Agent` (a batch of games), `Table` (games side by side).
Guidance: the network runs with the goal and without, and each part of the
controller is drawn from `without + strength * (with - without)`. The
strength is tuned on tuning seeds and the validation split only.

A script tells it (`tools/melee_engine/pilot.py`, the script step
`{"do": "pilot", "stance": "dash_dance", "gap": [40, 60], "commit": "hold",
"until": "approach"}`), through `policy_server.py` (`"load": "pilot:FILE"`,
a `"goal"` beside each frame). A script with a pilot adds no reaction time of
its own. No drill of the client starts one yet.

## Another plays its fighter for a while

For the hybrid opponent (`tools/melee_engine/hybrid.py`: a body for the
shape of the drill, the search for the interactions) the pilot is a body:
`melee_engine.pilot.ModelBody(goal, FILE)`, over `policy_server.py`, over
`tools/melee_pilot/live.py`.

- The step on frame t reads the game after t and the pad of t + 18, and
  decides the pad of t + 19. Before frame n + 1 is played, 18 pads are fixed:
  one in hand and 17 behind it. A changed goal does not touch them.
- While another plays, its memory follows 19 frames behind, each step fed the
  pad really pressed, read as a replay would hold it (`live.encode`: the
  clamp, the dead zones, L and Z), and shown no goal, as in training outside
  neutral.
- Handed back on frame n, it runs the steps of n - 18 .. n: 19 pads, n + 1 to
  n + 19, decided afresh, the first from the pad really pressed on n. The
  first is worked out ahead; the others come in parts, each before its frame.
- `tests/pilot/live.py` (without a game: the same as the plain agent if never
  taken; the memory against a run fed that history, and against training's
  own on a replay), `tests/pilot/body.py` (in the game at 60 fps),
  `tests/pilot/flood.py` (a turn of 6,000 frames, faster than real time),
  `tests/pilot/server.py` (peek). Whether it plays *well* after a handback is
  not measured.

## Check 1: the labels

- `audit.py --n 100 --seed 1` on all the data: 100 labels judged against the
  parquet files by code that shares nothing with the labeller. **Pass: 95
  right or more.** `tests/pilot/audit_catches.py` shows it can say no.
  (Changed before the check was run: practice audits, seeds 96, 97 and 99,
  gave 96, 97 and 100; six of their seven misses were aerials thrown with a
  light flick of the C-stick, which the audit did not count as pressed.)
- **Every value of every part has 10,000 examples or more** (an example: a
  labelled segment in the training split in one pass, before parts are left
  out at random). One with fewer is merged or dropped, and named.

## Check 2: two runs, up to 2 h each

One from nothing, one going on from `fox_d18_imitation_v3`; the last
weights of each, not the best. A run passes if all three hold:

1. `losses.py --sides 1024` (validation split, whole games, a memory for each
   condition). On frames with a goal: right goals' loss below blank's, with
   the 95% interval of the difference (resampling replays) below 0; another
   segment's goal: loss not below blank's.
2. `respond.py --seed 5000 --moments 200`: 200 moments or more against each
   of fox_d18_imitation_v3 and marth_d18_vs_fox_v3.1, each played on told
   hold and told go from the same state with the same random keys. **Go
   starts an attack in the 45 frames at least twice as often as hold**, both
   opponents together. At the strength of 1, 1.5, 2 and 3 with the largest
   go minus hold on seed 1000; strength 1 is reported too.
3. End to end: the policy server plays it in the native build at 60 frames a
   second, a script's goals reaching it, for a minute, no frame's answer
   missing after the first ones.

The run that goes on is the one that passes; if both do, the one with the
lower validation loss with right goals, unless its go / hold is under half
the other's.

## Acceptance, after the long run

Final Destination, against Fox and Marth (the two opponents above), 200
attempts or more a row, seeds from 9000, which nothing was tuned on. The
pilot, and the steered baseline: `fox_d18_imitation_v3` unchanged, many
futures of it played ahead in the game and the one that fits the goal best
kept. The engine is off.

**The baseline knows the future** (noticed 2026-12-26, after the scoring; the
rows and marks stay as they are): its futures are played with the pads the
opponent has really decided for its next 18 frames (`players.Steered`), and
only guessed after them. No player of a live game has those. So its rows are
what steering reaches with that knowledge, not what could be played against a
person, and they are no fair measure for the pilot, which has none of it:
"no worse on other rows" and the 20 points on Sequence are harder than they
look. "Choosing among its own futures" below has none of it either.

An attempt starts at a moment as in check 2 (both in neutral, Fox free). The
19 frames already decided when a goal is given are not scored. An attempt
Fox is hit, grabbed or knocked off its feet in is scored up to there, and
left out if that is under half its length; how many were is reported.
"Free" frames: both in neutral, Fox free to act.

| Row | What is counted | Pass |
|-|-|-|
| Gap | free frames within 5 units of a band 15 wide asked for, bands from 15 to 70, after 60 frames to get there | 75% |
| Stance | stretches of 120 frames: stand, crouch, shield: in it 80% of the frames; dash dance: two or more turns of direction and dashing, turning or running 70% | 80% of stretches |
| Hold | stretches of 180 frames with no attack, grab or special begun | 90% |
| Go | one begun within 45 frames | 80% |
| Move | told go and a move: the first attack begun within 45 frames is it | 75% |
| Sequence | from 40 units or more: dash dance with no attack until the opening, the first frame the opponent begins an attack or comes within 35 units; then nair as the first attack, within 45 frames of when it can be. An opening in the first 25 frames of the dash dance, or none in 240, does not count as an attempt | 60%, and 20 points above the baseline |
| Contact | an attack begun hits or is shielded within 30 frames, told go: the share, against people's in the validation split from the same distances (10 unit bins, weighted as the pilot's attacks fall) | within 10 points |
| Human or model | a classifier on 3 s of Fox's movement and the distance to the opponent, on Final Destination, trained on half of the games, tested on the other; the pilot is told the goals of people's games | 70% right or less |
| Strength | games of 4 stocks won of 200 against fox_d18_imitation_v3, no goals | 40% |
| Time | 99th percentile of a decision, one game at 60 fps, 5 minutes | 8 ms |

(Sequence, Contact and Human or model were made exact later the same day,
before any run counted: an opponent that is a model gives a clip away, so
its own movement is left out, and one that comes in at once leaves no dash
dance to judge.)

Code: `accept.py` (the goal rows), `players.py` (the pilot told, the steered
baseline: 16 futures, chosen again every 10 frames, the opponent's next 18
frames known), `likeness.py` (contact,
human or model, strength), `tests/pilot/script_goals.py --seconds 300` (time).

"No worse on other rows": the pilot's share on every other goal row is at
or above the baseline's. Every row is reported with its raw counts, and a
row not run is reported as not run.

### Scoring: what the rules above left open

Written 2026-12-25 19:52, after the long run ended and before any
acceptance or tuning test of it. `score.py` does all of it, unattended.

- The version: the rule under Status, the scored file is
  `~/melee-training/share/fox_pilot_v1.pkl` (read-only).
- One goal strength for every row, picked from 1.5, 2, 3 and 4 on seeds from
  4000 (100 attempts a test): the most tests at their pass mark (the goal
  rows, contact, human or model, against each opponent), then the higher
  mean share. Nothing is tuned after a run on seed 9000.
- A test is one goal against one opponent, 200 attempts each: 7 moves
  (nair, another aerial, grab, up smash, dash attack, shine, other), 3
  stances. Crouch was dropped at check 1 and is not run. A row passes only
  if every one of its tests does. Each is reported.
- The baseline is run on the goal rows, as the comparison there needs.
- Strength is played with no goals, so no goal strength enters it. Time is
  taken alone, on the graphics card, after the pilot's rows and before the
  baseline's.

## The trial after the first long run

Written 2026-12-26 00:11, before any label of it was made or anything
trained. The acceptance rows, their marks and their seeds stay as they are.
What is changed is what the pilot is taught:

- **Long goals** (`goals.label`'s `long`, `train.py --long`): some segments
  are 90 to 240 frames in which Fox is not hit, held or down (as an attempt
  of the tests). A distance: a band 10 to 20 wide that
  holds 80% of the frames Fox is free to act on, after 0 to 60 frames of getting there. A
  stance: dash dance 75% of the frames with two turns or more, stand and
  shield 85%. The labels of before stay in the mix.
- **The goal's age** counts to 30 frames and no further, in training and in
  play (`model.Pilot.age_cap`, kept in the run's file; 180 for v1).

**The audit again**, before training: 100 labels as the loader gives them and
100 long ones, 95 right or more of each. Its rules for a goal told for 90
frames or more are the acceptance tests' own words: after 60 frames, 75% of
the free frames within 5 units of the band; the stance's share of its test.
`audit_catches.py` must catch a band moved by 20 units.

**The run**: `runs/trial2`, from `fox_pilot_v1`, 2 h of training at most.

**It passes** if all of these hold on tuning seeds from 6000 (200 attempts a
test, against Fox and Marth, strength 3 and not tuned; v1 is run on the same
seeds first), the run's last weights:

1. gap 50% or more against each, and 15 points above v1 there;
2. dash dance 55% or more against each, and 10 points above v1 there;
3. go 80%, hold 90% against each;
4. nair, aerial, shine and other 75% against each; grab no more than 5
   points under v1 against either;
5. the mean held-out loss (labels of before, all frames, right goals,
   `losses.py`) no more than 0.005 above v1's.

Every other row is run and reported beside v1's. Nothing longer is started
from it without a word.

## Running it

```sh
P=~/Games/Melee/slippi-ai/venv/bin/python     # only read
$P -I tools/melee_pilot/fetch.py batch_00     # then pack.py, verify.py
$P -I tools/melee_pilot/audit.py --n 100 --seed 1
~/melee-training/bin/fpjob NAME $P -I tools/melee_pilot/train.py NAME --start v3 --hours 2
~/melee-training/bin/pause                    # and resume: everything of it
```

A job is a systemd user unit in `foxpilot.slice` (4 cores and 8 GB or more
left to the rest of the computer, low priority): `logs/NAME.log`, and
`logs/NAME.status`, which ends as DONE or FAILED. Training goes on from
`runs/NAME/latest.pkl` when run again.

## Status

Written as it happens; a number here was measured.

- 2026-12-24: 238,658 frames a second on an RTX 3090, 7.29 GB of its memory
  at the peak, 0.6% of the time waiting on data.
- The converted fox_d18_imitation_v3 agrees with the original within 0.00004
  on every logit (`tests/pilot/convert.py`).
- Controls: with a goal encoder that has learned nothing, right, blank and
  scrambled losses are the same number, and go / hold is exactly 1.
- Data: 45,852 different replays; 41,600 kept, 397,873,359 frames (1,842
  hours of play), 43,437 Fox sides in the training split. Left out: 1.7.1
  replays and what slippi-ai's own filter refuses (too short, not 1v1, a CPU).
- **Check 1 passed**: 100 of 100 (seed 1). Labels made wrong on purpose
  score 15 to 36 of 60 where the real ones score 60. Fewest examples: stand
  19,507, dash_attack 53,111, up_smash 60,315, shield 91,611. crouch had
  3,034 and was dropped.
- Three practice runs of 12 minutes on two batches (seeds in the 70s, 300 and
  2000s, not the checks') led to three changes before check 2: labels that
  look for distances really kept, the audit's C-stick threshold, and the
  goal encoder told how far outside the band Fox is and to which side.
- **Check 2, the run from fox_d18_imitation_v3: passed** (2 h, 4.0 passes
  over the data). Loss on goal frames of 967 unseen replays: 0.93688 with the
  right goal, 0.96530 with none, 1.01814 with another's. Attacks told go /
  hold in the same 408 moments: 0.900 / 0.012 at strength 3 (picked on other
  moments), 0.764 / 0.182 at strength 1. 60 s in the native game at 60 fps
  with no frame without an answer. The run from scratch: see
  `~/melee-training/checks/`.
- `tools/melee_pilot/chain.sh` (foxpilot-chain.service) does the rest of
  check 2, `decide.py`'s choice and the long run without anybody.
- **Check 2, the run from scratch: passed too.** Goal frames: 0.99466 right,
  1.02784 none, 1.09572 another's; told go / hold in 402 moments 0.970 /
  0.0075 at strength 3; end to end with no frame missed. The run from v3 has
  the lower loss and its ratio (73) is not under half the other's (130), so
  by the rule it goes on.
- Added on Zane's word: the six FOX master-master archives of
  `erickfm/melee-ranked-replays` (Slippi 3.14 and later): 48,262 games,
  484,516,725 frames, none already held. **Label audit of them (seed 2):
  100 of 100.** Fox-side training frames 415,115,921 before, 914,600,202
  with them. They are `packed/mm_aN.new`: a run reads them only if
  `runs/NAME/extra.txt` names them, and scores them on their own held-out
  games (`val_new`). `tests/pilot/added.py`: tried on a copy, all right.
- The long run (`runs/long`) started 2026-12-24 20:02 Pacific from
  check-v3's end; the added games joined at 2.06 h of its clock. It ends at
  25.5 h (the first 2 are check 2's). best.pkl is by the first games' `val`.
- Written 2026-12-25 05:50, before the long run's end and any acceptance
  test: best.pkl is still check-v3's, since it goes by the first games
  alone. The model that is tested for acceptance is instead the one of
  `runs/long/saves` (hourly), latest.pkl and best.pkl with the lowest mean of
  the two held-out losses, all frames, right goals (`losses.py` on the
  validation split of the first games and of the added ones, 1,024 sides
  each). No acceptance test or pass mark changes.
- **The long run ended 2026-12-25 19:37** (25.5 h). Scored: its last save
  (mean held-out loss 0.81877, the lowest of 16), strength 3 (tuning seeds:
  14, 15, 16 and 15 of 32 tests at their mark for 1.5, 2, 3 and 4).
- **Acceptance: not passed.** Pass: hold (98%, 96% against Fox, Marth), go
  (99%, 98%), contact (9.7 and 8.4 points under people), human or model (56%,
  69%), strength (104 of 200). Fail: gap (28%, 33%), stance (dash dance 36%,
  39%; stand 43%, 26%; shield 7%, 2%), move (dash attack 51%, 47%; up smash
  58%, 56%; grab 79%, 74%; the others 87% or more), sequence (53%, 52%), time
  (10.15 ms on the graphics card, no frame missed). The steered baseline is
  better than the pilot on gap (59%, 75%) and on every stance (it knew the
  opponent's next 18 frames: see Acceptance): so "no worse
  on other rows" fails too. The other baseline rows: `scoring/status.txt`.
- **Why gap and stance fail** (`~/melee-training/diagnosis/`; held-out labels
  and seeds 4700 to 4704 only):
  - The labels are short. Goals with a gap last 31 frames (median; 8% of
    their frames are older than 60), dash dance 32, shield 30 (1% older than
    60). The tests ask for 120 to 180. Of people's runs of 25 frames or more,
    120 or more last: dash dance 1.2%, stand 6.1%, shield 0.2%.
  - Shield is lost late: on goal 54, 56, 25 and 8% of the frames by half
    second. With the goal's age held at 30 frames: 56, 59, 62 and 62%, and
    28% of attempts pass against 7%. So the age, past what training showed,
    is a cause. Dash dance 40 to 50%, stand 42 to 46%: within the noise.
  - Gap is not drift: 20 to 37% from first to last. 31% where no goal at all
    gives 27%: it was hardly learned. Age held: 39%.
  - People's play has the examples: in 47% of random 180-frame stretches some
    band 15 wide holds 75% of the scored frames.
- Long goals and the age that stops (2026-12-26): 5.3% of all frames told a
  long distance; without them the labels are v1's to the bit
  (`tests/pilot/long_goals.py`). **Audits: 100 of 100 as the loader gives
  them (seed 3), 95 of 100 of the long ones alone (seed 4): just enough.**
  The first try gave 92 on a practice seed: the band was judged only on the
  frames both were in neutral; the labeller was changed, not the audit.
- `trial.py` (foxpilot-trial2.service; `trial2/status.txt`) waits for the
  acceptance tests to end, then: the speed test on the processor, v1 on
  seeds 6000 as it is and with its age held at 30 frames, v1 as the source of
  the steered futures and what that costs live, the 2 h run, its tests, the
  verdict.
- **The whole table (2026-12-26 02:46): v1 is not accepted, 5 of 10 rows.**
  `scoring/table.json`. Against the steered baseline, which knew the
  opponent's next 18 frames (Fox, Marth): sequence
  53, 52% to 36, 40%, a lead of 17.5 and 11.5 points where 20 are needed;
  worse on gap (28, 33% to 59, 75%), dash dance (36, 39 to 63, 67), stand
  (43, 26 to 50, 54), shield (7, 2 to 9, 6); better on hold and every move.
- v1 on seeds 6000, no official result: on the processor the speed test gives
  a 99th percentile of 3.22 ms (10.15 on the graphics card). Age held at 30
  frames: sequence 45, 58 to 75, 70%, gap 33, 33 to 38, 41%, shield 8, 10 to
  29, 27%. Contact is 11.8 and 11.1 points under people there: the official
  pass (9.7, 8.4) is a near thing. A choice among 16 futures of it takes 235
  ms in one live game (8: 192 ms), and has 167.
- **The trial: not passed (2026-12-26 06:08), 16 of 19 rules.** 2 h, 1.72
  billion frames, held-out loss 0.8186 (v1 0.8188). Seeds 6000, strength 3,
  Fox and Marth; `trial2/verdict.json`. Missed: gap 35, 46% (50 needed, v1
  33, 33); grab against Marth 63% (v1 77). Met: dash dance 55, 58% (v1 37,
  40), go, hold, nair, aerial, shine, other, the loss.
- What the longer labels gave beside v1 with its age only held at 30 frames:
  gap 35, 46 to 38, 41%; dash dance 55, 58 to 45, 48; sequence 51, 46 to 75,
  70. So little of distance was won by them.
- v1 as the source of the 16 futures (100 attempts): gap 53, 71%, dash dance
  85, 88%. The plain Fox, on the acceptance seeds: 59, 75 and 63, 67%. **Both
  knew the opponent's next 18 frames**, so neither can be had against a
  person; what can is in the next section.
- In play the pilot is told a goal's age up to 0.5 s (`melee_engine/pilot.py`,
  `AGE`; `pilot:FILE:STRENGTH:AGE` to the server; None: as the file says).
  The acceptance scripts load the model themselves and are as they were:
  v1's official rows are of its own 3 s. `tests/pilot/age.py`.

## Choosing among its own futures in a live game (2026-12-26)

`tools/melee_pilot/choose.py`, `copies.py`; "play" in `src/host/ahead.c`.
The steered baseline (`players.Steered`) cannot be played live as it is: it
plays ahead with the pads its opponent has really decided for the next 18
frames, which no person tells. `choose.Mind` guesses them, and nothing else
in it is hidden from a live game.

- **Where the time went** (16 futures, 63 frames, processor): of 524 ms, 408
  the two networks one step at a time, 67 the game, 30 single steps. A
  decided pad is played 19 frames on, so 18 steps can go in one call (`Net`):
  7 ms on the graphics card, about 45 on the processor.
- **The copies** are forked from the live game once a match (8 ms of one of
  its frames) and kept in step by the pads really pressed (`Copies.follow`,
  3 ms), compared with the game at each choice.
- **Nothing waits**: a thread chooses (`Live`), and has 18 frames for it.
- **The opponent** keeps the pad it holds. A model of it did no better (gap
  48% to 47) and costs as much as the pilot.
- **Best: 16 futures, 27 frames past the decided 18, every 5 frames.** Gap
  against Fox, 200 attempts, seed 7100: alone 36%, every 10 frames 47, every
  5 52, every 3 51, 32 futures 53, strength 1.5 52.

Beside a game at 60 frames a second, 40 s (`tests/pilot/choose_live.py`):

| | Graphics card | Processor |
|-|-|-|
| A choice, half / 99% | 48 / 88 ms | 95 / 124 ms |
| Frames it took, half / most | 2 / 16 | 6 / 12 |
| Late pads, copies apart | 0, 0 | 0, 0 |
| Load of the machine (28 threads) | 5 | 11 |

The game was headless; with a window drawing: the next section.

Tuning seeds 6000, 200 attempts, strength 3, age 0.5 s; Fox, Marth. No
acceptance result (those seeds were not touched):

| Row (mark) | v1, age held | Choosing |
|-|-|-|
| gap (75) | 38, 41% | 54, 55% |
| dash dance (80) | 45, 48 | 91, 91 |
| stand (80) | 42, 38 | 70, 64 |
| shield (80) | 29, 27 | 61, 70 |
| sequence (60) | 75, 70 | 75, 68 (138, 145 attempts) |
| go (80) | 98, 99 | 98, 98 |
| hold (90) | 97, 97 | 99, 99 |

Moves have nothing chosen: the pilot itself, pad for pad
(`tests/pilot/choose_same.py`). Up smash came out 57, 57 for 70, 64; again
with 400 each: 58, 54 choosing, 55, 52 alone.

## Playing against it in the client (2026-12-26, experimental)

    python tools/melee_client/client.py --fox-pilot marth

Straight into a Lab match on Final Destination, as Marth or any character
(`--fox-pilot sheik`), once the model has loaded (about 20 s, in the
terminal). D-pad down puts both back, left and right set its damage, START
is the menu. `--fox-pilot-on processor` keeps the graphics card free.
Without the option the client is as before; the crouch cancel drill is not
touched.

- **The script** is `data/pilot/dash_dance.json`, in the conditions scripts
  had already: hold back at 40 to 60 with a dash dance; the opening is the
  player committed (an attack, its landing, a hit) within 55, or within 30,
  or five seconds of neither; close in to 32, then nair (3 of 5) or grab;
  back to 45 to 65 for at least 45 frames. Hit, held, down, on the ledge or
  off the stage, or the player off it: no goal, v1's own play. Told "go"
  from 50 units without closing in first, it attacked where it stood (2 of 18
  met anybody).
- **How it is wired**: `foxpilot.PilotBot` (the client), `script.Opponent`
  with a `ModelBody(..., game=)` as its body, `choose.Guide` in the policy
  server. A goal with a gap or a stance uses look-ahead, every other goal is
  v1. The server asks for its fork of the game over the pipe; the game says
  what pads it read ("pressed": a person's, after the input delay).
- **The engine may take the fighter** and hand it back as before
  (`tests/pilot/body.py --choose --live`, also with the engine side's own
  `hybrid.Driver`): no choice while it plays, the copies follow what it
  presses. While a choice is being made `plan` has fewer than 18 pads (10 to
  16) with `plan_wait=0`, the rest at rest: an engine line made with those is
  dropped when the body plays otherwise. Refused, with the reason: a frame by
  frame `Pilot`, no `game`, Windows (no copies of the game there).
- **A copy is told how each frame began**, besides its pads: the random seed
  and who was off the screen ("pressed" gives them, "play ... began" takes
  them; `HostBegan` in `src/host/host.h`). The game decides who is off the
  screen as it draws, takes 1% a second from them in the next frame's logic,
  and shakes the damage on the screen with the random numbers the fighters
  draw from. A copy draws nothing, so until 2026-12-26 it first missed 1%,
  then had other random numbers, and later flew or tumbled otherwise: damage
  [40, 137] for [40, 138], then another action. Nothing to do with a
  takeover. `tests/pilot/copies_drift.py` compares every frame, drawn
  (`--plain` is the old way and comes apart, seeds 1 and 2; headless it
  never did). The futures looked ahead from there still draw nothing.
  One difference is left alone: a fighter out at the top who falls at the
  screen is placed by the drawing, and is elsewhere in a copy until it is
  back in play (`--knockouts`: the same game again from then on).
- **A pad can be late after a handback** that meets a choice being made
  (`tests/pilot/body.py --live --often`: 3 to 29 in 60 to 90 s of takeovers
  every second or less, before this change as after): the frames in
  hand are gone, and the first pad waits for the model's process.

`tests/client/fox_pilot.py`, the window drawing on the graphics card but on a
virtual display (not on a monitor), 60 s each, the same moving stand-in:

| | Pictures over 20 ms | Worst | Controller read late | A choice, half / 99% |
|-|-|-|-|-|
| No pilot | 95 of 3,540 | 33 ms | 27 | |
| v1, no look-ahead | 34 | 30 ms | 1 | |
| Look-ahead, graphics card | 41 | 30 ms | 1 | 50 / 94 ms, 4 frames, 8 most |
| Look-ahead, processor | 210 | 39 ms | 82 | 74 / 113 ms, 5 frames, 8 most |
| The same, on every core | 949 | 44 ms | 642 | 94 / 134 ms |

No pad of the pilot's was late in any run. On the processor its process
therefore keeps off the first four cores (`leave_the_game_room`); the window
still runs at 57 frames a second there. Making new copies costs one frame of
some 40 ms with a window (8 ms headless). Load 2 to 7 of 28.

**What a person sees**, three minutes each, on the graphics card:

| | A Marth walking to and fro | A Marth model |
|-|-|-|
| Told to hold back, go in, nothing | 53, 34, 14% | 21, 19, 60% |
| Within 35 to 65 after 40 frames of holding back | 64% | 53% |
| Stood still 20 frames or more | 0 | 0 |
| Times it went in, attacked, met the player | 61, 58, 35 | 29, 25, 11 |
| Attacks more than 25 frames after "hold back" | 0 | 0 |
| Stick turned and back within 4 frames | 4 (3 at a new choice) | 1 |

- It misses four attacks in ten against a Marth who only walks, more against
  one who fights: it attacks 19 frames after what it saw.
- Against the Marth model it is grabbed and chained much of the time: 60% of
  the match it has no goal. Nothing in the script gets it out.
- One attack more often follows its first: decided before "back" was told.
- Nothing in the goals says where the stage is: 14 and 18% of its holding
  back is within 20 units of a ledge.
