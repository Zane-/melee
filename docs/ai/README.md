# Agent docs index

These docs are written for AI agents (and humans) working on the training build.
Start with the root `CLAUDE.md`, then read only what the task needs.

| Doc | Read it when |
|-|-|
| [codebase-map.md](codebase-map.md) | You need to know which module or file owns something, or how names work |
| [runtime.md](runtime.md) | You need the boot → mode → scene → frame flow, GObjs, fighters, text, memory, files |
| [overlay-build.md](overlay-build.md) | You are adding code that must ship: sections, hooks, state, the layout invariant |
| [modding.md](modding.md) | You want a quick shifted dev build for an experiment |
| [game-modes.md](game-modes.md) | You add or change a Versus game mode: the standard format (a class in `modes.py`, its options), what the client does with it, how its score shows in the HUD's stock icons, the check; skill `add-game-mode` |
| [drill-format.md](drill-format.md) | You make or change a drill: the JSON format every drill is written in, the tutorial and the coach, the proof, how to generate one from a description |
| [training-courses.md](training-courses.md) | You are working on character courses: the hub, the drill engine, any Tech / Neutral / Punish / Defense drill |
| [simulator.md](simulator.md) | You want to run or test game behaviour without Dolphin: the headless simulator, its limits, fixing it when it stops |
| [melee-actor.md](melee-actor.md) | You want a CPU or a test that follows intentions ("approach, up tilt") instead of fixed frames: the Melee Actor, its script format, where it runs, and the slippi-ai research |
| [melee-engine.md](melee-engine.md) | You want an opponent that thinks: the search engine on the real game, a drill's opponent held to a contract (its moves, what must happen, the answer it leaves you), thinking in forks of the live game, slippi-ai as its body and as a model of you |
| [fox-pilot.md](fox-pilot.md) | You want a Fox that plays like a person and does what it is told (stay this far, dash dance, wait, go in with a nair): the goal-conditioned policy, its data, labels, training, and what it must pass |
| [native-port.md](native-port.md) | You are building or running the game natively for Linux (no emulator), comparing it with the console's code, or fixing a difference between the two |
| [linux-setup.md](linux-setup.md) | You set up the native build on Linux without Nix (a Steam Deck): the container, the build in order, the screen's refresh rate, the GameCube adapter, fetching slippi-ai models and how fast they run there |
| [netplay-p2p.md](netplay-p2p.md) | You are asked about our own online play: whether two players can connect with no server of ours, where rollback netcode can live, what it would be built from |
| [ucf.md](ucf.md) | You touch stick reading, UCF, or a function Slippi patches for it: the eight rules, how they are reached without Slippi's addresses, how they are compared against Slippi's own code |
| [native-ai.md](native-ai.md) | You build anything that decides inputs or drives training on the native build: the interface (a frame per exchange, snapshots), what runs on it (actor, policies), the plan to AI-driven training, and why nobody can play it yet |
| [training-mode-port.md](training-mode-port.md) | You are porting anything from `../TrainingMode` |
| [ai-coach.md](ai-coach.md) | You are working on the Claude coach link |
| [slippi-tandem.md](slippi-tandem.md) | You are working on netplay / Slippi direct-connect training |
| [../../data/README.md](../../data/README.md) | You need game knowledge: frame data, character tech, percents, recovery, techniques (the knowledge base under `data/`) |

Skills (task recipes) are in `.claude/skills/`:

| Skill | Use |
|-|-|
| `build-melee` | Configure, build, verify the SHA, run in Dolphin |
| `find-symbol` | Go from an address, a MexTK name or a behaviour to the decomp function |
| `add-native-code` | Add a new translation unit and hook it into vanilla code |
| `port-tm-feature` | Port one Training Mode event, OSD or ASM injection to native C |
| `melee-knowledge` | Look up frame data, attributes, character and technique docs; knockback and on-shield calculators |
| `design-training-scenario` | Turn a prompt into a data-backed scenario spec (player, CPU, inputs, success conditions) |
| `plan-character-course` | Draft or extend a character's curriculum in `data/courses/` |
| `add-course-drill` | Implement one specified drill: code, guide, reference script, automated Dolphin proof |
| `melee-sim` | Run specs and explore interactions in the simulator instead of booting Dolphin |

## Keeping these docs true

- Every claim here was checked against the source at the time of writing, but function names
  change often upstream (renames are the main upstream activity). If a name in a doc no longer
  greps, look it up by address in `config/GALE01/symbols.txt` and fix the doc.
- Mark anything you did not verify as unverified. Do not turn a plan into a statement of fact.
