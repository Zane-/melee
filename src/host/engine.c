/** @file
 * The search engine: a chess engine's search, on the real game.
 *
 * "search PORT TARGET HORIZON BUDGET DEPTH [KEY=VALUE ...]": from the frame
 * the command is read at, PORT's possible lines of play are tried in the
 * game itself, frame by frame, against TARGET holding what it holds now
 * (or a given input sequence: "engine player ..."), each line scored, and
 * the best line from each first move reported; then the game is put back
 * as it was. docs/ai/melee-engine.md is the design; tools/melee_engine/ the
 * Python side.
 *
 * Lines are made of macros (a dash, a short hop with a nair on the first
 * airborne frame, a forward smash, a shield grab...), each played from the
 * state it starts in and followed until the fighter can act again: a
 * branch point. At a branch point every macro the state allows is tried
 * once, to rank it; the rest of the node's budget (simulated frames) goes
 * to the best of them by halves (half to the best, a quarter to the next),
 * each searched again from its own branch point, deeper, while the horizon
 * and the depth allow. So the search goes deep where it found something,
 * and always ends (4Stockfish's budget split, `melee-engine.md`).
 *
 * Going back: the rollback records (rollback.c). A mark at each branch
 * point, a rewind to return to it; only the pages the frames wrote are
 * copied. The search code is a coroutine with its own stack: it plays a
 * frame by setting the pads and switching back to the game, which runs the
 * frame through its own scene loop and switches back at the next boundary
 * (lb_80019894, main.c). Frames are run as a lookahead's are (ahead.c):
 * undrawn, unheard, never ending the scene.
 *
 * The score of a line, from PORT's side, at its end: damage dealt and
 * taken, a stock taken or lost, place on the stage (centre good, past the
 * ledge bad, hitstun still left bad), the target's hitstun left, holding
 * the target (a grab is worth something before its throw), and the goal
 * terms a drill asks for (contact, on the shield, a spacing).
 *
 * The reply: "@ ok MS TRIALS FRAMES NLINES CROSSED" (CROSSED: lines front=
 * dropped) and then, per line, best first,
 * "@ line VALUE DMG TAKEN KO CONTACT CONTACT_FRAME ADV POS DIST LEN FIRST
 * AIR STATE SIDE CROSS NAMES PADS": FIRST the frames of the first move (to
 * where the fighter can act again), AIR 1 if the target was in the air at
 * the first contact, STATE PORT's action state then (what hit: an up
 * smash, a dash attack), SIDE the way the target was at the line's start
 * (1 to PORT's right, -1 to its left), CROSS the first frame (from the
 * line's start, 1 its first) PORT was past the target (0: never; with
 * front=, in the frames it checks),
 * NAMES the macros joined by "+", PADS the frames as "N BUTTONS LX LY CX CY
 * L R" segments joined by ",". Then "@ end". KEY=VALUE: the score's
 * weights (dmg taken ko pos adv contact shield hit held close dist),
 * lcancel=0|1, moves=PREFIX,... for the first moves allowed, then=PREFIX,...
 * for the moves allowed after the first (a line made only of a drill's
 * moves; the opponent vocabulary's moves, pivots to wavelands, come in
 * only when a prefix names them: docs/ai/opponent-vocabulary.md), split=N
 * to report the best line from each of the first N moves (by default from
 * each first move; at most LINES_MAX lines), and ms=N to stop after N
 * milliseconds with the best found so far.
 *
 * The timing scan ("scan=STEP"): lines of one shape, [FIRST] + HOLD for K
 * frames + LAST, every K (a multiple of STEP) tried. FIRST one of moves=
 * (a jump; none if moves= is not given or none is possible), HOLD one of
 * hold= (the stick in, none, out, walking in or out; ff_ for a fast fall
 * on the way down), LAST one of then= (an aerial, an up smash). The
 * branch point moves forward along the hold one frame at a time (its
 * rollback records merged into one), so all the timings cost about one
 * playout each. It finds the frames an aerial lands on (a jump-in) or an
 * anti-air meets it, which the macro tree, stepping 6 frames at a time,
 * misses. Its lines are named "FIRST+hold_KIND:K+LAST"; stop=1 ends each
 * at its first contact, trial=N N frames after LAST is pressed, near=D
 * presses only with the fighters within D of each other, from=K only after
 * K frames of the hold, norun=1 ends a hold on the ground where its
 * fighter would be running (Run, TurnRun, RunDirect, RunBrake), has passed
 * the target or is near the ledge (a held dash stays a dash: no run turned
 * round past the player), enough=N stops
 * the scan once N lines connect (an answer exists: enough=1), counting only
 * contacts made in one of PORT's action states want=S,S... if given.
 * With sure=F (the target can act on frame F from the root) enough= is not
 * reached without one that lands before F: past N connecting, only presses
 * that can still land before F are tried, and followed no further.
 * front=N keeps a line only if PORT stays on the side of the target it
 * started from (never past it) from the line's start through its first
 * contact and on until its move is over (it hit in the air and has
 * landed, or on the ground it can act again) and the frame an answer
 * pressed on the target's first frame out of shield stun would hit, N
 * frames counting that one as 1 (a frame-4 shine out of shield: front=4),
 * whichever is later; the frames past the line's end played with PORT
 * letting go, as a committed line ends: an attack on the front of the
 * shield, its fighter never crossing up or overshooting before the answer
 * and its own landing or end. With eval=1 the plan is followed as far and
 * its CROSS reported; in the macro tree a line that crossed in its own
 * frames is dropped.
 * eval=1 scores
 * the pre-roll ("engine preroll") alone as one line, "plan": what a plan
 * does against the target's inputs as given (the lookahead's question,
 * with "engine player").
 * fresh=1: what happens during the pre-roll is no contact of the line's (a
 * throw played out first: the target held, its damage): the pre-roll is
 * played to its end whatever it does, and the line's contacts and damage
 * count from there (answers searched from the first frame of a throw:
 * tools/melee_engine/chase.py).
 *
 * tree=N free=F (with the timing scan): the target has choices too. TARGET
 * can act again on frame F (from the root, 1 the first played). A line that
 * connects before F needs nothing more: whatever they press, it lands.
 * Where none does, the lines that would connect if the target did nothing
 * are played again against every thing it can do on frame F (REPLIES:
 * nothing, a shield, a spot dodge, rolls, jumps, its down special, a jab, a
 * grab). Neither side sees the other's choice in time, so the table of
 * outcomes (caught before the reply is over 1, got away 0, PORT hit first
 * BEATEN) is a matrix game, solved (nash.c): how often to play each line.
 * Then the tree grows where it is weak (a double oracle): the reply that
 * does best against that mix is given an answer of its own, found by a scan
 * against a target making it, which is played against every reply and joins
 * the game; until no reply is left to answer, N lines are in it, or the
 * time (ms=) is up. A line is played to F once, and each reply branches
 * there. A person is not frame-perfect, and an answer a frame late against
 * a perfect player catches most: slack=W,W,... weighs their reply beginning
 * 0, 1, ... frames after F (they do nothing until then; by default all on
 * F), and an outcome is the mean over it: luck, not a choice of theirs, so
 * no column of the game. The reply has, after its lines and before "@ end":
 * "@ tree VALUE GAP MS FRAMES REPLY:SHARE,..." (what the mix is sure of on
 * average, how far from the equilibrium it is; each reply's share of the
 * target's best mix) and for each line in the game
 * "@ answer SHARE OUTCOME,... NAMES PADS".
 *
 * game=1: the general tree, both sides choosing from any position, more
 * than one exchange ahead: engine_game.h.
 *
 * A forked game ("engine fork IN OUT"): the process forks at the frame
 * boundary, and the copy reads its commands from the pipe IN and replies on
 * OUT, the game standing at that frame for as long as it is asked: searches,
 * lookaheads, the state. It plays no frame for real, draws nothing (the
 * scene loop's render calls are skipped in it: a window's graphics are the
 * game's it was forked from), and leaves when IN closes. The game it came
 * from goes on at once: what the opponent thinks about, it thinks about in
 * the copy, while a person plays (tools/melee_engine/fork.py).
 *
 * This file's statics are not the game's state: what the search found
 * survives its rewinds.
 */
#include "host.h"

#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#ifndef _WIN32
#include <sys/mman.h>
#include <sys/resource.h>
#endif
#include <time.h>
#include <ucontext.h>
#include <unistd.h>

#include <melee/ft/fighter.h>
#include <melee/ft/inlines.h>
#include <melee/ft/types.h>
#include <melee/lb/types.h>
#include <melee/mp/mpcoll.h>
#include <melee/mp/mplib.h>
#include <melee/pl/player.h>
#include <sysdolphin/baselib/gobj.h>
#include <sysdolphin/baselib/initialize.h>
#include <sysdolphin/baselib/video.h>

#define HORIZON_MAX 600
#define DEPTH_MAX 8
#define SLACK_MAX 8 /* slack=: frames late a reply may begin, and 0 */
#define PLAYER_MAX 600
#define LINES_MAX 64
#define NAMES_MAX 160
#define STACK_SIZE (512 * 1024)
#define SETTLE_MAX 90 /* frames a macro is followed until its fighter can act */
#define MIN_BUDGET 40 /* a child is searched deeper with at least this many */
/* A move ranked low still gets this much (4Stockfish's reduced budget for
 * late moves): a grab scores little until its throw is found. */
#define REDUCED_BUDGET 160
#define TECH_AHEAD 8.0F /* game=1: a tech is pressed this long before the floor */
#define TECH_WAIT 60 /* and waited for this long at most */
#define WIDE 12 /* moves of a node searched deeper at most */
#define WORLDS_MAX 8 /* "engine solve-worlds" */
#define GAME_MARK_COST 3 /* measured, and what game=1 counts */
#define MARK_COST 8   /* a mark and a rewind cost about as much as 8 frames */
/* A waveland is offered in the air with a floor this close below. */
#define WAVELAND_REACH 40.0F

/* buttons (HostPad.buttons, as the protocol's) */
#define B_A 0x0100
#define B_B 0x0200
#define B_X 0x0400
#define B_Z 0x0010
#define B_R 0x0020
#define B_L 0x0040

/* common action states (src/melee/ft/kinds/ftCommon/forward.h) */
#define MS_DEAD_LAST 10
#define MS_WAIT 14
#define MS_WALK_FIRST 15
#define MS_WALK_LAST 17
#define MS_TURN 18
#define MS_DASH 20
#define MS_RUN 21
#define MS_RUN_BRAKE 23
#define MS_KNEEBEND 24
#define MS_JUMP_FIRST 25
#define MS_FALL_LAST 34
#define MS_SQUAT_FIRST 39
#define MS_SQUAT_LAST 41
#define MS_LANDING 42 /* a normal landing, and LandingFallSpecial: */
#define MS_LANDING_FALL_SPECIAL 43 /* (ftCo_Landing_IASA, both) */
#define MS_ATTACK_FIRST 44    /* Attack11 */
#define MS_ATTACK100_FIRST 47 /* the rapid jab: Attack100Start to End */
#define MS_ATTACK100_LAST 49
#define MS_AIR_ATTACK_FIRST 65
#define MS_AIR_ATTACK_LAST 69
#define MS_ATTACK_LAST 69 /* AttackAirLw */
#define MS_GUARD_ON 178
#define MS_GUARD 179
#define MS_GUARD_OFF 180
#define MS_GUARD_STUN 181
#define MS_GUARD_REFLECT 182
/* Yoshi's shield, his egg, has states of its own: the first five after the
   common ones (ftYs_MS_GuardOn_0 to ftYs_MS_GuardOn_1) */
#define MS_YS_GUARD_ON 341
#define MS_YS_GUARD_HOLD 342
#define MS_YS_GUARD_LAST 345
#define MS_CATCH_WAIT 216
#define MS_DAMAGE_FALL 38    /* tumble */
#define MS_DAMAGE_FIRST 75
#define MS_DAMAGE_LAST 91
#define MS_DOWN_FIRST 183    /* lying down after a missed tech, U and D */
#define MS_DOWN_LAST 198
#define MS_DOWN_BOUND_U 183  /* the bounce before that */
#define MS_DOWN_BOUND_D 191
#define MS_PASS 244          /* dropping through a platform */
#define MS_CLIFF_WAIT 253
#define MS_APPEAL_S_R 264    /* the side taunt */
#define MS_APPEAL_S_L 265
#define MS_CAPTURE_FIRST 223 /* being held: pulled, waiting, pummelled... */
#define MS_CAPTURE_LAST 228

/* ---- macros ------------------------------------------------------------- */

enum {
    /* on the ground */
    M_WAIT, M_WALK_IN, M_WALK_OUT, M_DASH_IN, M_DASH_OUT, M_JAB, M_FTILT,
    M_UTILT, M_DTILT, M_FSMASH, M_USMASH, M_DSMASH, M_GRAB, M_DASH_ATTACK,
    M_SHIELD, M_DOWN_B, M_NEUTRAL_B, M_SIDE_B, M_UP_B, M_WD_IN, M_WD_OUT,
    M_HOP_IN, M_HOP_OUT, M_HOP,
    /* full hops with no aerial yet (drifting in, none, out): the air's
       moves come next, an aerial pressed when the search finds it lands */
    M_JUMP_IN, M_JUMP, M_JUMP_OUT,
    /* short hops: 5 aerials x (in, none) */
    M_SH_FIRST,
    M_SH_LAST = M_SH_FIRST + 9,
    /* full hops, the aerial at the top: 5 aerials, drifting in */
    M_FH_FIRST,
    M_FH_LAST = M_FH_FIRST + 4,
    /* in the air: 5 aerials x (in, none, out), and moves */
    M_AIR_FIRST,
    M_AIR_LAST = M_AIR_FIRST + 14,
    M_DRIFT_IN, M_DRIFT_OUT, M_DRIFT_NONE, M_FASTFALL, M_DJ_IN, M_DJ_OUT,
    /* in shield */
    M_OOS_GRAB, M_OOS_USMASH, M_OOS_JUMP, M_SPOTDODGE, M_ROLL_IN,
    M_ROLL_OUT, M_OOS_DOWN_B, M_OOS_UP_B, M_SHIELD_HOLD, M_SHIELD_DROP,
    /* holding the target */
    M_THROW_F, M_THROW_B, M_THROW_U, M_THROW_D,
    /* hit, in the air: a tech as it lands (in place, toward, away) */
    M_TECH, M_TECH_IN, M_TECH_OUT,
    /* lying down: getting up, attacking, rolling toward or away */
    M_GETUP, M_GETUP_ATTACK, M_GETUP_IN, M_GETUP_OUT,
    /* hanging from the ledge */
    M_LEDGE_GETUP, M_LEDGE_ROLL, M_LEDGE_JUMP, M_LEDGE_ATTACK, M_LEDGE_DROP,
    /* in the air: angled up specials, air dodges */
    M_UP_B_IN, M_UP_B_OUT, M_AIRDODGE_IN, M_AIRDODGE_OUT, M_AIRDODGE_UP,
    M_AIRDODGE_DOWN,
    /* pivots: a dash out, the turn, the attack facing in; 8 attacks x
       (the shortest dash a reversal turns, the longest before a run) */
    M_PIVOT_FIRST,
    M_PIVOT_LAST = M_PIVOT_FIRST + 15,
    /* out of a dash or run: Z; a jump cancelled into Z or an up smash; a
       dash attack cancelled into a grab; a dash out and back */
    M_DASH_GRAB, M_JC_GRAB, M_JC_USMASH, M_BOOST_GRAB, M_DASH_DANCE,
    /* the stick down: a crouch, through a platform */
    M_CROUCH, M_PLATFORM_DROP,
    /* in the air: an air dodge onto the floor below (in, out, straight) */
    M_WAVELAND_IN, M_WAVELAND_OUT, M_WAVELAND,
    /* short hops drifting out: 5 aerials (a spaced aerial) */
    M_SH_OUT_FIRST,
    M_SH_OUT_LAST = M_SH_OUT_FIRST + 4,
    /* a dash toward the target from standing, and its dash attack (the
       plain dash attack is offered only out of a dash or a run) */
    M_RUN_ATTACK,
    M_COUNT
};

static const char* const AERIAL_NAME[5] = { "nair", "fair", "bair", "uair",
                                            "dair" };
static const char* const DRIFT_NAME[3] = { "in", "", "out" };
static const char* const PIVOT_NAME[8] = { "jab",    "ftilt", "fsmash",
                                           "utilt",  "usmash", "dtilt",
                                           "dsmash", "grab" };

static char macro_names[M_COUNT][24];

static void name_macros(void)
{
    static const char* const fixed[] = {
        "wait", "walk_in", "walk_out", "dash_in", "dash_out", "jab",
        "ftilt", "utilt", "dtilt", "fsmash", "usmash", "dsmash", "grab",
        "dash_attack", "shield", "down_b", "neutral_b", "side_b", "up_b",
        "wavedash_in", "wavedash_out", "hop_in", "hop_out", "hop", "jump_in",
        "jump", "jump_out",
    };
    for (int i = 0; i < (int) (sizeof fixed / sizeof *fixed); i++) {
        snprintf(macro_names[i], sizeof macro_names[i], "%s", fixed[i]);
    }
    for (int a = 0; a < 5; a++) {
        for (int d = 0; d < 2; d++) {
            snprintf(macro_names[M_SH_FIRST + a * 2 + d], 24, "sh_%s%s%s",
                     AERIAL_NAME[a], d == 0 ? "_" : "", DRIFT_NAME[d]);
        }
        snprintf(macro_names[M_FH_FIRST + a], 24, "fh_%s_in", AERIAL_NAME[a]);
        for (int d = 0; d < 3; d++) {
            snprintf(macro_names[M_AIR_FIRST + a * 3 + d], 24, "%s%s%s",
                     AERIAL_NAME[a], d == 1 ? "" : "_", DRIFT_NAME[d]);
        }
    }
    static const char* const rest[] = {
        "drift_in", "drift_out", "drift_none", "fastfall", "dj_in", "dj_out",
        "oos_grab", "oos_usmash", "oos_jump", "spotdodge", "roll_in",
        "roll_out", "oos_down_b", "oos_up_b", "shield_hold", "shield_drop",
        "fthrow", "bthrow", "uthrow", "dthrow", "tech", "tech_in", "tech_out",
        "getup", "getup_attack", "getup_in", "getup_out", "ledge_getup",
        "ledge_roll", "ledge_jump", "ledge_attack", "ledge_drop", "up_b_in",
        "up_b_out", "airdodge_in", "airdodge_out", "airdodge_up",
        "airdodge_down",
    };
    for (int i = 0; i < (int) (sizeof rest / sizeof *rest); i++) {
        snprintf(macro_names[M_DRIFT_IN + i], 24, "%s", rest[i]);
    }
    /* "pivot_fsmash" and "pivot_fsmash_long": one prefix, both lengths */
    for (int a = 0; a < 8; a++) {
        snprintf(macro_names[M_PIVOT_FIRST + a * 2], 24, "pivot_%s",
                 PIVOT_NAME[a]);
        snprintf(macro_names[M_PIVOT_FIRST + a * 2 + 1], 24, "pivot_%s_long",
                 PIVOT_NAME[a]);
    }
    static const char* const later[] = {
        "dash_grab", "jc_grab",       "jc_usmash",   "boost_grab",
        "dash_dance", "crouch",       "platform_drop", "waveland_in",
        "waveland_out", "waveland",
    };
    for (int i = 0; i < (int) (sizeof later / sizeof *later); i++) {
        snprintf(macro_names[M_DASH_GRAB + i], 24, "%s", later[i]);
    }
    for (int a = 0; a < 5; a++) {
        snprintf(macro_names[M_SH_OUT_FIRST + a], 24, "sh_%s_out",
                 AERIAL_NAME[a]);
    }
    snprintf(macro_names[M_RUN_ATTACK], 24, "run_attack");
}

/* ---- the search's state (not the game's) -------------------------------- */

typedef struct Weights {
    float dmg, taken, ko, pos, adv, contact, shield, hit, close, dist, held;
} Weights;

typedef struct Line {
    float value;
    float dmg, taken, adv, pos, dist;
    int ko, contact, contact_at, contact_air, contact_state, len;
    int first_len; /* frames of the first move, to its branch point */
    int side;  /* the target to PORT's right (1) or left (-1) at the start */
    int cross; /* the first frame PORT was past the target (0: never) */
    char names[NAMES_MAX];
    HostPad pads[HORIZON_MAX];
} Line;

static struct {
    int active, finished, scene_end, from_root;
    int port, target, horizon, depth_max;
    long budget, spent;
    int trials;
    Weights w;
    int lcancel;
    /* the player's inputs from the root, frame by frame (else held) */
    HostPad player[PLAYER_MAX];
    int nplayer;
    /* PORT's inputs before the search branches (its move still playing
       out: the search is for where that move ends), for the next search */
    HostPad preroll[PLAYER_MAX];
    int npreroll;
    int base; /* frames of pre-roll on the current path */
    /* the current path from the root */
    int t;
    HostPad path[HORIZON_MAX];
    int contact_at[HORIZON_MAX + 1]; /* first contact on the path by t */
    int contact_kind[HORIZON_MAX + 1];
    int contact_air[HORIZON_MAX + 1]; /* the target airborne at it */
    int contact_state[HORIZON_MAX + 1]; /* PORT's action state at it */
    /* PORT's action state by t, and whether its allow_interrupt is that
       state's own (follow_interrupt) */
    int ia_state[HORIZON_MAX + 1];
    unsigned char ia_own[HORIZON_MAX + 1];
    int names[DEPTH_MAX + 1];
    int nnames;
    int first_len; /* frames the current line's first move took */
    unsigned char root_allowed[M_COUNT]; /* first moves allowed */
    unsigned char then_allowed[M_COUNT]; /* the moves after the first */
    double ms_limit; /* stop searching after this long (0: no limit) */
    int out_of_time;
    int marks; /* marks made since the root's, the root's included */
    /* the root */
    float pct_t, pct_a;
    int stocks_t, stocks_a;
    HostPad last; /* PORT's pad on the frame before */
    /* the best line from each first move (from each of its first `split`
       moves), the best LINES_MAX of them */
    Line lines[LINES_MAX];
    int keys[LINES_MAX][DEPTH_MAX];
    int nlines, split;
    /* the timing scan (scan=STEP; 0: the macro tree) */
    int scan_step, scan_first, stop_contact;
    int eval; /* eval=1: score the pre-roll alone, as one line */
    unsigned hold_allowed;
    float near;      /* press only with the fighters this close (0: any) */
    int from;        /* press only from this many frames of hold on */
    /* a move followed by another (node's lines it goes deeper from, the
       scan's first move): its settle ends on the frame before its fighter
       can act, not after it (settle_xy). 2: the frame is left played and
       `over` says so, for a caller that goes back anyway (undoing it
       plays the whole move again: a third of the general tree's frames) */
    int exact, over;
    int mark_t; /* eng.t at the last mark (mark, back_to) */
    int trial;       /* frames a pressed move is followed (0: to the end) */
    int trial_end;   /* the frame the current one stops at (0: none) */
    int enough;      /* stop once this many lines connect (0: never) */
    /* sure=F: and one of them before frame F (0: any will do); found? */
    int sure, sure_found;
    /* norun=1: a hold on the ground ends where it would run, past the
       target or near the ledge */
    int norun;
    /* fresh=1: the pre-roll's contacts and damage are not the line's */
    int fresh;
    int connected;
    /* tree=N free=F: the target's replies searched (tree()). `reply`: the
       one it makes from its first free frame on (-1: none), PORT then on
       its side `reply_in`; `oracle`: a scan for an answer to it, each hold
       with `hold_budget` frames */
    int tree, free, reply, reply_in, oracle;
    long hold_budget;
    int reply_at; /* the frame of the path (t) the reply begins on */
    float slack[SLACK_MAX];
    int nslack; /* slack=: the weights, their sum 1 */
    /* want=S,S...: only a contact with PORT in one of these action states
       counts toward enough (what a drill counts as its answer) */
    int want[16], nwant;
    /* front=N: a line only if PORT stays on its side of the target
       (front_ok); the side at the line's start (0: none yet); by t the
       first frame PORT was past the target (from the line's start, 0:
       never), the frame the target first came out of shield stun after
       the contact and the frame PORT's move was over (both from the root,
       0: not yet), PORT in the air at the contact; lines dropped for it */
    int front;
    float front_side;
    int cross_at[HORIZON_MAX + 1];
    int free_at[HORIZON_MAX + 1];
    int done_at[HORIZON_MAX + 1];
    unsigned char me_air[HORIZON_MAX + 1];
    int crossed;
    /* game=1: the general tree (engine_game.h): both sides choose; an
       exchange no shorter than `game_react` frames, `game_width` of a
       side's moves at first, all but the look-alikes (no moves= given) */
    int game, game_react, game_width, game_core, game_home;
    ucontext_t game_co, co;
    char* stack;
    struct timespec t0;
} eng;

/* game=1: what each side (0 PORT, 1 TARGET) does from the root: the pads it
   has played, whether its allow_interrupt is its state's own
   (follow_fighter), and what is decided next: `plan` until frame `end`,
   then `idle`. For the side being played (`game_cur`) eng.path, ia_state
   and ia_own are the ones that count (take_side). */
typedef struct GameSide {
    HostPad path[HORIZON_MAX];
    int ia_state[HORIZON_MAX + 1];
    unsigned char ia_own[HORIZON_MAX + 1];
    HostPad root;
    HostPad plan[HORIZON_MAX + 1];
    int end;
    HostPad idle;
} GameSide;
static GameSide game_side[2];
static int game_cur;

/* tree=: at most this many lines against the replies, each followed this
   many frames past the target's first free one (a spot dodge is 22), and
   what being hit first is worth where catching them is 1 */
#define TREE_LINES 8
#define TREE_AFTER 32
#define TREE_REPLIES 16
#define BEATEN (-0.5F)
/* the scan for an answer to a reply: its frames, every how many of a hold
   it presses, how long a press is followed, and from how many frames
   before the target is free */
#define ORACLE_BUDGET 400
#define ORACLE_STEP 1
#define ORACLE_TRIAL 16
#define ORACLE_EARLY 14
static struct {
    int n;                 /* lines played against the replies */
    Line line[TREE_LINES]; /* each of them */
    float u[TREE_LINES * TREE_REPLIES];
    float p[HOST_NASH_MAX], q[HOST_NASH_MAX];
    float value, gap;
    double ms;
    long frames;
} tree_found;

int host_engine_active(void)
{
    return eng.active;
}

/* ---- a forked game -------------------------------------------------------- */

static int fork_child;
#define FORKS_MAX 16
static pid_t forks[FORKS_MAX];

int host_engine_forked(void)
{
    return fork_child;
}

/* The scene loop's render calls (gmscene.c is built with these names for
   them: tools/native_build.py): none in a forked game. */
void host_scene_start_render(HSD_RenderPass pass)
{
    if (!fork_child) {
        HSD_StartRender(pass);
    }
}

void host_scene_copy_xfb(HSD_RenderPass pass)
{
    if (!fork_child) {
        HSD_VICopyXFBAsync(pass);
    }
}

void GXInvalidateVtxCache(void);
void GXInvalidateTexAll(void);

void host_scene_invalidate_vtx(void)
{
    if (!fork_child) {
        GXInvalidateVtxCache();
    }
}

void host_scene_invalidate_tex(void)
{
    if (!fork_child) {
        GXInvalidateTexAll();
    }
}

#define DEVICES_MAX 256
static struct {
    void* start;
    size_t length;
} devices[DEVICES_MAX];
static int ndevices;

/// The graphics card's memory mapped into this process (the mappings of
/// device files: with one vendor's driver 343 of the window build's 581
/// MB) is nothing to a copy, which draws nothing, and a fork copied its
/// page tables all the same: most of what a copy cost to make (3.3 ms on
/// the game's own thread; the copy 482 MB resident). Left out of the fork
/// (`out`), and put back as it was after it: looked up each time, since
/// the driver maps and unmaps as it goes. A copy that touched that memory
/// would stop (it shared it with the game until now, and would have
/// written into the game's own).
static void devices_in_fork(int out)
{
#ifdef _WIN32
    (void) out; /* (no fork there: its copies are processes of their own) */
#else
    if (out) {
        FILE* f = fopen("/proc/self/maps", "r");
        char text[512];
        ndevices = 0;
        if (f == NULL) {
            return;
        }
        while (fgets(text, sizeof text, f) != NULL && ndevices < DEVICES_MAX)
        {
            unsigned long a = 0, b = 0;
            char path[256] = "";
            if (sscanf(text, "%lx-%lx %*s %*s %*s %*s %255s", &a, &b,
                       path) == 3 &&
                strncmp(path, "/dev/", 5) == 0 &&
                strncmp(path, "/dev/shm", 8) != 0 &&
                strcmp(path, "/dev/zero") != 0 &&
                madvise((void*) a, b - a, MADV_DONTFORK) == 0)
            {
                devices[ndevices].start = (void*) a;
                devices[ndevices].length = b - a;
                ndevices++;
            }
        }
        fclose(f);
        return;
    }
    for (int i = 0; i < ndevices; i++) {
        madvise(devices[i].start, devices[i].length, MADV_DOFORK);
    }
    ndevices = 0;
#endif
}

/// "engine fork IN OUT": a copy of the game, standing at this frame, that
/// reads commands from IN and replies on OUT. Its pid, here; "@ ok fork"
/// on OUT, there.
static const char* engine_fork(const char* line)
{
    char in[256], out[256];
    static char reply[64];
    pid_t pid;
    int slot = -1;
    if (sscanf(line, "%255s %255s", in, out) != 2) {
        return "engine fork IN OUT";
    }
    /* (a forked game may fork too: a decision that plays many routes
       ahead plays them side by side in copies of its copy, and the game a
       person watches pays for one fork: tools/melee_engine/recover.py,
       Team. Its table of copies is its parent's: those are not its
       children, and are dropped below.) */
    /* the copies that have left */
    for (int i = 0; i < FORKS_MAX; i++) {
        if (forks[i] > 0 && waitpid(forks[i], NULL, WNOHANG) != 0) {
            forks[i] = 0;
        }
        if (forks[i] == 0 && slot < 0) {
            slot = i;
        }
    }
    if (slot < 0) {
        return "too many forked games";
    }
    fflush(stdout);
    fflush(stderr);
    if (!fork_child) {
        devices_in_fork(1); /* (a copy has none to pass on) */
    }
    pid = fork();
    if (pid != 0 && !fork_child) {
        devices_in_fork(0);
    }
    if (pid < 0) {
        return "fork failed";
    }
    if (pid == 0) {
        int r = open(in, O_RDONLY), w = open(out, O_WRONLY);
        if (r < 0 || w < 0) {
            _exit(1);
        }
        dup2(r, 0);
        dup2(w, 1);
        close(r);
        close(w);
        fork_child = 1;
        /* it thinks beside the game a person plays: what that game and
           its client need of a processor comes first (its own copies
           are as nice) */
#ifndef _WIN32
        setpriority(PRIO_PROCESS, 0, 10);
#endif
        host_cores_all();
        /* whoever stops it, it goes quietly */
        signal(SIGPIPE, SIG_DFL);
        printf("@ ok fork\n");
        fflush(stdout);
        return "";
    }
    forks[slot] = pid;
    snprintf(reply, sizeof reply, "@ ok %d\n", (int) pid);
    fputs(reply, stdout);
    return "";
}

#ifdef _WIN32
/* Windows has no fork(): a forked game is another process of this program
   (`--fork-child NAME`, main.c), started by whoever drives the game
   (tools/melee_engine/fork.py) and loaded at its own first frame boundary
   with this game's state, which "engine fork-state" leaves in a named
   section of the page file. The game heap and audio RAM are at the same
   fixed addresses in every process (host.h), the code and the statics too
   (no ASLR), so the state means the same there. The child then behaves as
   the Linux one: it stands at that frame, thinks, plays no frame for
   real, draws nothing, and leaves when its input closes. */
void* host_win32_blob_new_named(const char* name, size_t size);
void* host_win32_blob_open(const char* name);
void* host_win32_blob_map(void* blob, size_t size);
void host_win32_blob_unmap(void* view);
void host_win32_blob_free(void* blob);
void host_aram_extent(uint8_t** base, uint32_t* used);
void host_aram_ensure(void);
void host_dvd_keep(void* out);
void host_dvd_put_back(const void* in);
unsigned long host_win32_pid(void);

const char* host_fork_child_name; ///< `--fork-child NAME` (main.c)

#define FORK_MAGIC 0x4B524F46u /* "FORK" */
typedef struct ForkHeader {
    uint32_t magic;
    uint32_t state_size;
    uint32_t heap_length;
    uint32_t aram_used;
} ForkHeader;

/* A section is kept once released, for the next state: a new one's pages
   are made and zeroed as they are first written, in the frame a person is
   watching. The first FORK_VIEWS stay mapped too: mapped anew, their 20000
   pages are each a fault again (80 MB: 20 ms, where the copy itself is 5).
   No more than that: this is a 32-bit program. */
#define FORK_VIEWS 2
#define FORK_ROOM ((size_t) 8 << 20) /* over the state's size: its heap grows */
static struct {
    void* blob;
    uint8_t* view; /* where it is mapped, if it stays so */
    size_t size;
    int busy;
    char name[64];
} fork_states[FORKS_MAX];
static unsigned fork_counter;

/// "engine fork-state": this game's state into a new named section; "@ ok
/// NAME". It is kept until "engine fork-release NAME", or until FORKS_MAX
/// more are taken and none released.
static const char* engine_fork_state(void)
{
    static char reply[96];
    size_t state_size = host_state_size();
    uint8_t* aram;
    uint32_t aram_used;
    size_t total;
    uint8_t* view;
    ForkHeader* head;
    int slot = -1;

    /* A forked game forks too, as on Linux (tests/native/rollback.py: a
       copy of a copy). Its own rollback, if running, is its process's own
       (the copy is another process: it makes its own mirror). */
    host_aram_extent(&aram, &aram_used);
    total = sizeof(ForkHeader) + state_size + aram_used;
    for (int i = 0; i < FORKS_MAX && slot < 0; i++) {
        if (fork_states[i].blob != NULL && !fork_states[i].busy &&
            fork_states[i].size >= total)
        {
            slot = i;
        }
    }
    if (slot < 0) {
        for (int i = 0; i < FORKS_MAX && slot < 0; i++) {
            if (!fork_states[i].busy) {
                slot = i;
            }
        }
        if (slot < 0) { /* all taken and never released: the oldest */
            slot = (int) (fork_counter % FORKS_MAX);
        }
        if (fork_states[slot].view != NULL) {
            host_win32_blob_unmap(fork_states[slot].view);
            fork_states[slot].view = NULL;
        }
        if (fork_states[slot].blob != NULL) {
            host_win32_blob_free(fork_states[slot].blob);
        }
        snprintf(fork_states[slot].name, sizeof fork_states[slot].name,
                 "Local\\melee-fork-%lu-%u", host_win32_pid(),
                 fork_counter++);
        fork_states[slot].size = total + FORK_ROOM;
        fork_states[slot].blob = host_win32_blob_new_named(
            fork_states[slot].name, fork_states[slot].size);
    }
    if (fork_states[slot].blob == NULL) {
        fork_states[slot].busy = 0;
        return "no memory for a forked game's state";
    }
    fork_states[slot].busy = 1;
    view = fork_states[slot].view;
    if (view == NULL) {
        view = host_win32_blob_map(fork_states[slot].blob,
                                   fork_states[slot].size);
        if (slot < FORK_VIEWS) {
            fork_states[slot].view = view;
        }
    }
    if (view == NULL) {
        fork_states[slot].busy = 0;
        return "cannot map a forked game's state";
    }
    head = (ForkHeader*) view;
    head->magic = FORK_MAGIC;
    head->state_size = (uint32_t) state_size;
    head->heap_length = host_state_copy_out(view + sizeof *head);
    head->aram_used = aram_used;
    if (aram_used != 0) {
        memcpy(view + sizeof *head + state_size, aram, aram_used);
    }
    if (fork_states[slot].view == NULL) {
        host_win32_blob_unmap(view);
    }
    snprintf(reply, sizeof reply, "@ ok %s\n", fork_states[slot].name);
    fputs(reply, stdout);
    return "";
}

static const char* engine_fork_release(const char* line)
{
    char name[64] = "";
    sscanf(line, "%63s", name);
    for (int i = 0; i < FORKS_MAX; i++) {
        if (fork_states[i].blob != NULL &&
            strcmp(fork_states[i].name, name) == 0)
        {
            fork_states[i].busy = 0;
        }
    }
    return NULL;
}

/* The sections a forked game has loaded from, kept mapped: it is used again
   (fork.py's pool), and its next state comes in the same few, whose 20000
   pages would each be a fault again. */
#define FORK_LOADED 2
static struct {
    char name[64];
    void* blob;
    const uint8_t* view;
} fork_loaded[FORK_LOADED];
static unsigned fork_loads;

static const char* fork_load(const char* name)
{
    const uint8_t* view = NULL;
    const ForkHeader* head;
    uint8_t* aram;
    uint32_t aram_used;

    for (int i = 0; i < FORK_LOADED; i++) {
        if (fork_loaded[i].view != NULL &&
            strcmp(fork_loaded[i].name, name) == 0)
        {
            view = fork_loaded[i].view;
        }
    }
    if (view == NULL) {
        int slot = (int) (fork_loads++ % FORK_LOADED);
        if (fork_loaded[slot].view != NULL) {
            host_win32_blob_unmap((void*) fork_loaded[slot].view);
            host_win32_blob_free(fork_loaded[slot].blob);
            fork_loaded[slot].view = NULL;
        }
        fork_loaded[slot].blob = host_win32_blob_open(name);
        if (fork_loaded[slot].blob == NULL) {
            return "no such forked game's state";
        }
        view = host_win32_blob_map(fork_loaded[slot].blob, 0);
        if (view == NULL) {
            host_win32_blob_free(fork_loaded[slot].blob);
            return "cannot map a forked game's state";
        }
        fork_loaded[slot].view = view;
        snprintf(fork_loaded[slot].name, sizeof fork_loaded[slot].name,
                 "%s", name);
    }
    head = (const ForkHeader*) view;
    if (head->magic != FORK_MAGIC ||
        head->state_size != host_state_size_for(head->heap_length))
    {
        return "not this program's state";
    }
    host_aram_ensure(); /* mapped here before `aram` is overwritten */
    {
        /* the disc's table of files is this process's own (dvd.c) */
        uint8_t table[64];
        host_dvd_keep(table);
        host_state_copy_in_changed(view + sizeof *head, head->heap_length);
        host_dvd_put_back(table);
    }
    host_aram_extent(&aram, &aram_used);
    if (head->aram_used != 0) {
        const uint8_t* from = view + sizeof *head + head->state_size;
        for (uint32_t at = 0; at < head->aram_used; at += 4096) {
            uint32_t n = head->aram_used - at < 4096 ? head->aram_used - at
                                                     : 4096;
            if (memcmp(aram + at, from + at, n) != 0) {
                memcpy(aram + at, from + at, n);
            }
        }
    }
    /* what its last decision left behind in the host's side */
    eng.nplayer = 0;
    eng.npreroll = 0;
    host_rb_unsync();
    fork_child = 1;
    host.draw = 0; /* nothing to draw into: no window was made */
    return NULL;
}

/// In a forked game (`--fork-child NAME`), at its first frame boundary:
/// the parent's state, then "@ ok fork". (control.c)
void host_engine_fork_child_load(void)
{
    const char* why = fork_load(host_fork_child_name);
    if (why != NULL) {
        host_fatal("forked game: %s (%s)", why, host_fork_child_name);
    }
    printf("@ ok fork\n");
    fflush(stdout);
}

/// "engine fork-load NAME": a forked game takes another state, and is the
/// game at that frame: no process started, 110 ms saved a copy. "@ ok
/// loaded NAME", or "@ ok refused NAME: why".
static const char* engine_fork_load(const char* line)
{
    char name[64] = "";
    const char* why;
    if (!fork_child) {
        return "not a forked game";
    }
    sscanf(line, "%63s", name);
    why = fork_load(name);
    if (why == NULL) {
        printf("@ ok loaded %s\n", name);
    } else {
        printf("@ ok refused %s: %s\n", name, why);
    }
    return "";
}
#endif /* _WIN32 */

void host_engine_note_scene_end(void)
{
    eng.scene_end = 1;
}

/* ---- what the search sees ------------------------------------------------- */

static Fighter* fighter_of(int slot)
{
    HSD_GObj* gobj = Player_GetEntity(slot);
    if (gobj == NULL || !host_live_fighter(gobj)) {
        return NULL;
    }
    return GET_FIGHTER(gobj);
}

static float hitstun_of(Fighter* fp)
{
    return fp->x221C_b6 ? *(float*) &fp->mv : 0.0F;
}

static int airborne(Fighter* fp)
{
    return fp->ground_or_air != 0;
}

/// Is the fighter's state one of a shield: the common ones, or Yoshi's own?
static int in_shield(Fighter* fp)
{
    int m = (int) fp->motion_id;
    return (m >= MS_GUARD_ON && m <= MS_GUARD_REFLECT) ||
           ((int) fp->kind == Ft_Kind_Yoshi && m >= MS_YS_GUARD_ON &&
            m <= MS_YS_GUARD_LAST);
}

/// Is it holding its shield, able to act out of it (not putting it down,
/// not in shield stun)?
static int holds_shield(Fighter* fp)
{
    int m = (int) fp->motion_id;
    return m == MS_GUARD || m == MS_GUARD_ON ||
           ((int) fp->kind == Ft_Kind_Yoshi &&
            (m == MS_YS_GUARD_HOLD || m == MS_YS_GUARD_ON));
}

/// Whether the game reads Fighter.allow_interrupt in action state `m`: the
/// IASA callbacks of the jabs, the dash attack, the tilts, the smashes, the
/// aerials (ftCo_Attack1.c to ftCo_AttackAir.c) and the side taunt
/// (ftCo_AppealS.c); not the rapid jab's.
static int reads_interrupt(int m)
{
    return (m >= MS_ATTACK_FIRST && m <= MS_ATTACK_LAST &&
            !(m >= MS_ATTACK100_FIRST && m <= MS_ATTACK100_LAST)) ||
           m == MS_APPEAL_S_R || m == MS_APPEAL_S_L;
}

/// After frame `eng.t` of the path (0: the root), whether PORT's
/// allow_interrupt is its state's own.
///
/// A move's script sets the flag at the frame the move may be cancelled
/// (ftaction.c), and only the states that cancel on it read it: the
/// attacks, which clear it as they begin. Nothing else clears it, neither
/// a change of state nor a new match (its fighter is made in the memory of
/// the last one, as it was left): after a fighter's first attack it is 1
/// through everything until the next attack begins. Read as "can act" in
/// every state, a grab (Catch reads nothing) was over on its first frame:
/// once port 1 had jabbed (a match started with A held), no search saw its
/// grab again for the rest of the process (2026-11-15). It counts in a
/// state that reads it, and in any other once it has been seen at 0 since
/// that state began (a character's own attack: Mr. Game & Watch's jab,
/// Ness's smashes, which clear it too).
static void follow_fighter(Fighter* a, int* state, unsigned char* own)
{
    int k = eng.t, m = (int) a->motion_id;
    if (!a->allow_interrupt) {
        own[k] = 1; /* from here a 1 is this state's */
    } else if (k == 0 || m != state[k - 1]) {
        own[k] = (unsigned char) reads_interrupt(m);
    } else {
        own[k] = own[k - 1];
    }
    state[k] = m;
}

static void follow_interrupt(Fighter* a)
{
    follow_fighter(a, eng.ia_state, eng.ia_own);
}

/// Can the fighter take a new action now (not in hitlag, idle, or its move
/// interruptible: `own`, its allow_interrupt is its state's)?
static int can_act_own(Fighter* fp, int own)
{
    int m = (int) fp->motion_id;
    if (fp->dmg.x195c_hitlag_frames > 0) {
        return 0;
    }
    if (fp->allow_interrupt && own) {
        return 1;
    }
    if ((m == MS_LANDING || m == MS_LANDING_FALL_SPECIAL) &&
        fp->mv.co.landing.allow_interrupt &&
        fp->cur_anim_frame >= fp->co_attrs.normal_landing_lag)
    {
        /* a landing's lag is over (ftCo_Landing_IASA): its animation goes
           on (Fox's 30 frames after a short hop), the fighter acts out of
           it once the animation's frame reaches the normal landing lag (4
           for Fox); a landing that does not allow it (an air dodge's)
           ends with its animation */
        return 1;
    }
    return m == MS_WAIT || (m >= MS_WALK_FIRST && m <= MS_WALK_LAST) ||
           m == MS_TURN || m == MS_DASH || m == MS_RUN ||
           (m >= MS_JUMP_FIRST && m <= MS_FALL_LAST) ||
           (m >= MS_SQUAT_FIRST && m <= MS_SQUAT_LAST) || m == MS_GUARD ||
           m == MS_CATCH_WAIT || m == MS_PASS;
}

/// Can PORT's?
static int can_act(Fighter* fp)
{
    return can_act_own(fp, eng.ia_own[eng.t]);
}

/// Does PORT's jump squat end on the coming frame? Fighter_procAnim runs
/// before Fighter_procInput: on the frame KneeBend's animation reaches the
/// jump squat's length (ftCo_KneeBend_Anim) the fighter enters the jump,
/// and that frame's input is read in the air. An aerial, an air dodge or
/// down-B pressed then comes out on the first airborne frame (frame J + 1
/// of the jump); pressed once the fighter is seen in the air, a frame
/// later.
static int squat_ends(Fighter* fp)
{
    return (int) fp->motion_id == MS_KNEEBEND &&
           fp->cur_anim_frame + 1.0F >=
               (float) fp->co_attrs.jump_startup_time;
}

/// How far the floor below the fighter's feet (its ECB's bottom) is, or
/// -1 with none within `reach` (the platform it dropped through not
/// counted).
static float floor_below(Fighter* fp, float reach)
{
    Vec3 hit, normal;
    int line = -1;
    u32 flags = 0;
    float x = fp->cur_pos.x, y = fp->cur_pos.y + fp->coll_data.ecb.bottom.y;
    if (!mpCheckFloor(x, y, x, y - reach, 0.0F, &hit, &line, &flags,
                      &normal, fp->coll_data.floor_skip, -1, -1, NULL, NULL))
    {
        return -1.0F;
    }
    return y - hit.y;
}

static float toward(void)
{
    Fighter* a = fighter_of(eng.port);
    Fighter* t = fighter_of(eng.target);
    if (a == NULL || t == NULL) {
        return 1.0F;
    }
    return t->cur_pos.x >= a->cur_pos.x ? 1.0F : -1.0F;
}

/// Where a fighter stands, as 4Stockfish scores it: centre stage best, the
/// ledge nothing, past it worse and worse, each frame of hitstun left a
/// little worse, dead worst.
static float place_of(Fighter* fp, float half)
{
    float x = fabsf(fp->cur_pos.x), v;
    if ((int) fp->motion_id <= MS_DEAD_LAST) {
        return -1200.0F;
    }
    if (x <= half) {
        v = 200.0F * (1.0F - x / half);
    } else {
        v = -300.0F - 250.0F * (x - half) / half;
    }
    if (fp->cur_pos.y < -10.0F) {
        v -= 3.0F * (-10.0F - fp->cur_pos.y);
    }
    return v - 4.0F * hitstun_of(fp);
}

static float stage_half(void)
{
    float x = 0, y = 0;
    if (host_left_ledge(&x, &y)) {
        return fabsf(x) > 1.0F ? fabsf(x) : 60.0F;
    }
    return 60.0F;
}

/// The score of the path so far, from PORT's side.
static Line score(void)
{
    Line l;
    Fighter* a = fighter_of(eng.port);
    Fighter* t = fighter_of(eng.target);
    float half = stage_half();
    memset(&l, 0, sizeof l);
    l.len = eng.t - eng.base;
    l.contact = eng.contact_kind[eng.t];
    l.contact_at = eng.contact_at[eng.t];
    l.contact_air = eng.contact_air[eng.t];
    l.contact_state = eng.contact_state[eng.t];
    l.side = eng.front_side < 0.0F ? -1 : 1;
    l.cross = eng.cross_at[eng.t];
    if (a == NULL || t == NULL) {
        l.value = -1e6F;
        return l;
    }
    l.dmg = t->dmg.x1830_percent - eng.pct_t;
    l.taken = a->dmg.x1830_percent - eng.pct_a;
    l.ko = (Player_GetStocks(eng.target) < eng.stocks_t ||
            (int) t->motion_id <= MS_DEAD_LAST) -
           (Player_GetStocks(eng.port) < eng.stocks_a ||
            (int) a->motion_id <= MS_DEAD_LAST);
    l.adv = hitstun_of(t) - hitstun_of(a);
    l.pos = place_of(a, half) - place_of(t, half);
    l.dist = fabsf(t->cur_pos.x - a->cur_pos.x);
    l.value = eng.w.dmg * l.dmg - eng.w.taken * l.taken + eng.w.ko * l.ko +
              eng.w.adv * l.adv + eng.w.pos * l.pos +
              eng.w.held * ((int) t->motion_id >= MS_CAPTURE_FIRST &&
                            (int) t->motion_id <= MS_CAPTURE_LAST) +
              eng.w.contact * (l.contact == 1 || l.contact == 2 ||
                               l.contact == 4) +
              eng.w.shield * (l.contact == 2) + eng.w.hit * (l.contact == 1);
    if (eng.w.close != 0) {
        l.value -= eng.w.close * fabsf(l.dist - eng.w.dist);
    }
    return l;
}

/* ---- playing frames --------------------------------------------------------- */

static HostPad pad_of(int buttons, int lx, int ly, int cx, int cy, int rt)
{
    HostPad p;
    memset(&p, 0, sizeof p);
    p.buttons = (uint16_t) buttons;
    p.lx = (int8_t) lx;
    p.ly = (int8_t) ly;
    p.cx = (int8_t) cx;
    p.cy = (int8_t) cy;
    p.rt = (uint8_t) rt;
    p.connected = 1;
    return p;
}

static HostPad neutral(void)
{
    return pad_of(0, 0, 0, 0, 0, 0);
}

/* what the target can do on its first free frame, standing */
enum {
    RP_NOTHING,
    RP_SHIELD,
    RP_SPOTDODGE,
    RP_ROLL_IN,
    RP_ROLL_AWAY,
    RP_JUMP_IN,
    RP_JUMP_AWAY,
    RP_DOWN_B,
    RP_JAB,
    RP_GRAB,
    RP_COUNT
};
static const char* const REPLY_NAME[RP_COUNT] = {
    "nothing", "shield",    "spotdodge", "roll_in", "roll_away",
    "jump_in", "jump_away", "down_b",    "jab",     "grab",
};

/// The target's pad `k` frames into reply `r` (0: its first free frame),
/// PORT on its side `in` (1 right, -1 left) as it begins.
static HostPad reply_pad(int r, int k, int in)
{
    int press = k < 3;
    HostPad p = neutral();
    switch (r) {
    case RP_SHIELD:
        return pad_of(B_R, 0, 0, 0, 0, 255);
    case RP_SPOTDODGE:
        return press ? pad_of(B_R, 0, -127, 0, 0, 255) : p;
    case RP_ROLL_IN:
        return press ? pad_of(B_R, 127 * in, 0, 0, 0, 255) : p;
    case RP_ROLL_AWAY:
        return press ? pad_of(B_R, -127 * in, 0, 0, 0, 255) : p;
    case RP_JUMP_IN:
        return pad_of(k < 8 ? B_X : 0, 127 * in, 0, 0, 0, 0);
    case RP_JUMP_AWAY:
        return pad_of(k < 8 ? B_X : 0, -127 * in, 0, 0, 0, 0);
    case RP_DOWN_B:
        return press ? pad_of(B_B, 0, -127, 0, 0, 0) : p;
    case RP_JAB:
        return press ? pad_of(B_A, 0, 0, 0, 0, 0) : p;
    case RP_GRAB:
        return press ? pad_of(B_Z, 0, 0, 0, 0, 0) : p;
    default:
        return p;
    }
}

/// Whether the target stands free again once reply `r` is over (a shield is
/// held on, a jump is in the air, nothing never began).
static int reply_ends(int r)
{
    return r != RP_NOTHING && r != RP_SHIELD && r != RP_JUMP_IN &&
           r != RP_JUMP_AWAY;
}

/// Run one frame with PORT holding `pad`: back to the game, which plays it
/// and comes back at the next boundary. Returns 0 when the line must stop
/// (horizon, the scene would have ended, a fighter is gone).
static int play(HostPad pad)
{
    Fighter* a;
    Fighter* t;
    if (eng.t >= eng.horizon || eng.scene_end ||
        (eng.trial_end > 0 && eng.t >= eng.trial_end))
    {
        return 0;
    }
    pad.connected = 1;
    /* not drawn; set every frame, after the marks, so that going back to
       the root brings the draw flag back as it was (set before the root's
       mark, a search once left a shadow game undrawn for good: it then
       drew random numbers differently, and fell out of step) */
    host.draw = 0;
    host.pads[eng.port] = pad;
    if (eng.nplayer > 0 && !eng.game) {
        host.pads[eng.target] =
            eng.player[eng.t < eng.nplayer ? eng.t : eng.nplayer - 1];
    }
    if (eng.reply >= 0 && eng.t >= eng.reply_at) {
        if (eng.t == eng.reply_at) {
            eng.reply_in = toward() > 0.0F ? -1 : 1; /* PORT, from them */
        }
        host.pads[eng.target] =
            reply_pad(eng.reply, eng.t - eng.reply_at, eng.reply_in);
    }
    if (eng.game) {
        GameSide* o = &game_side[!game_cur];
        HostPad p = eng.t < o->end ? o->plan[eng.t] : o->idle;
        p.connected = 1;
        o->path[eng.t] = p;
        host.pads[eng.target] = p;
    }
    eng.path[eng.t] = pad;
    eng.last = pad;
    swapcontext(&eng.co, &eng.game_co);
    /* the frame has been played */
    eng.over = 0;
    eng.t++;
    eng.spent++;
    a = fighter_of(eng.port);
    t = fighter_of(eng.target);
    eng.contact_at[eng.t] = eng.contact_at[eng.t - 1];
    eng.contact_kind[eng.t] = eng.contact_kind[eng.t - 1];
    eng.contact_air[eng.t] = eng.contact_air[eng.t - 1];
    eng.contact_state[eng.t] = eng.contact_state[eng.t - 1];
    eng.ia_state[eng.t] = eng.ia_state[eng.t - 1];
    eng.ia_own[eng.t] = eng.ia_own[eng.t - 1];
    eng.cross_at[eng.t] = eng.cross_at[eng.t - 1];
    eng.free_at[eng.t] = eng.free_at[eng.t - 1];
    eng.done_at[eng.t] = eng.done_at[eng.t - 1];
    eng.me_air[eng.t] = eng.me_air[eng.t - 1];
    if (a == NULL || t == NULL) {
        return 0;
    }
    follow_interrupt(a);
    if (eng.game) {
        follow_fighter(t, game_side[!game_cur].ia_state,
                       game_side[!game_cur].ia_own);
    }
    if (eng.cross_at[eng.t] == 0 && eng.front_side != 0.0F &&
        (t->cur_pos.x - a->cur_pos.x) * eng.front_side < 0.0F)
    {
        eng.cross_at[eng.t] = eng.t - eng.base; /* past the target */
    }
    if (eng.contact_kind[eng.t] == 0) {
        int m = (int) t->motion_id;
        if (t->dmg.x1830_percent > eng.pct_t) {
            eng.contact_kind[eng.t] = 1; /* hit */
            eng.contact_at[eng.t] = eng.t;
        } else if (m >= MS_CAPTURE_FIRST && m <= MS_CAPTURE_LAST) {
            eng.contact_kind[eng.t] = 4; /* grabbed */
            eng.contact_at[eng.t] = eng.t;
        } else if (t->dmg.x195c_hitlag_frames > 0 && in_shield(t)) {
            eng.contact_kind[eng.t] = 2; /* on the shield */
            eng.contact_at[eng.t] = eng.t;
        }
    }
    if (a->dmg.x1830_percent > eng.pct_a && eng.contact_kind[eng.t] == 0) {
        eng.contact_kind[eng.t] = 3; /* hit first */
        eng.contact_at[eng.t] = eng.t;
    }
    if (eng.contact_at[eng.t] == eng.t && eng.contact_kind[eng.t] != 0) {
        eng.contact_air[eng.t] = airborne(t);
        eng.contact_state[eng.t] = (int) a->motion_id;
        eng.me_air[eng.t] = (unsigned char) airborne(a);
    }
    if (eng.contact_kind[eng.t] != 0 && eng.done_at[eng.t] == 0 &&
        eng.t > eng.contact_at[eng.t] &&
        (eng.me_air[eng.t] ? !airborne(a) : can_act(a)))
    {
        /* its move over: it hit in the air and has landed (able to act in
           the air, it still falls: Pikachu's up air over the player), or on
           the ground it can act */
        eng.done_at[eng.t] = eng.t;
    }
    if (eng.contact_kind[eng.t] == 2 && eng.free_at[eng.t] == 0 &&
        eng.t > eng.contact_at[eng.t] && t->dmg.x195c_hitlag_frames <= 0 &&
        holds_shield(t))
    {
        /* shield stun over: this frame's input was read in the shield
           (stun_over, behave.py), the first an answer can be pressed on */
        eng.free_at[eng.t] = eng.t;
    }
    if (eng.stop_contact && eng.contact_kind[eng.t] != 0) {
        return 0; /* the line is decided */
    }
    if (eng.reply >= 0 && eng.t >= eng.reply_at + 5 && reply_ends(eng.reply) &&
        (int) t->motion_id == MS_WAIT)
    {
        return 0; /* their reply is over, and they can act again */
    }
    return !eng.scene_end;
}

static void mark(void);
static void back_to(int at, int t);

/// Undo the frame just played: back to the last mark and the frames from
/// it played again (the path's own pads), none counted against the budget.
static void unplay(void)
{
    int target = eng.t - 1, t0 = eng.mark_t;
    long spent = eng.spent;
    back_to(eng.marks, t0);
    for (int k = t0; k < target; k++) {
        if (!play(eng.path[k])) {
            break;
        }
    }
    eng.spent = spent - 1;
}

/// Follow the fighter until it can act again, the stick held at (`lx`,
/// `ly`), L pulsed during an aerial if L-cancelling. 0 if the line must
/// stop.
///
/// With `eng.exact` (another move follows this one), until the frame
/// before it can act. A state that ends with its animation (landing lag,
/// shield stun, a jump squat, an attack, a grab's or throw's end) ends in
/// Fighter_procAnim, before Fighter_procInput reads the frame's input in
/// the state it ended into, and an attack's interrupt flag is set there
/// too, by its script: the first frame the fighter can act on is the frame
/// after which it is first seen able to, and that frame is undone so that
/// the next move's first input goes on it (seen able to act and pressed on
/// the frame after, a move began a frame late). A line that ends with this
/// move needs no undoing: what follows is waiting.
static int settle_xy(int lx, int ly)
{
    for (int i = 0; i < SETTLE_MAX; i++) {
        Fighter* a = fighter_of(eng.port);
        HostPad p;
        int m;
        if (a == NULL) {
            return 0;
        }
        if (i > 0 && can_act(a)) {
            return 1;
        }
        m = (int) a->motion_id;
        p = pad_of(0, airborne(a) ? lx : 0, airborne(a) ? ly : 0, 0, 0, 0);
        if (eng.lcancel && airborne(a) && m >= MS_AIR_ATTACK_FIRST &&
            m <= MS_AIR_ATTACK_LAST && i % 6 == 3)
        {
            p.buttons |= B_R;
            p.rt = 255;
        }
        if (!play(p)) {
            return 0;
        }
        if (eng.exact && i > 0) {
            a = fighter_of(eng.port);
            if (a != NULL && can_act(a)) {
                if (eng.exact == 2) {
                    eng.over = 1;
                    return 1;
                }
                unplay(); /* this frame was the first it could act on */
                return 1;
            }
        }
    }
    return 1;
}

static int settle(int lx)
{
    return settle_xy(lx, 0);
}

/// The aerial's input, `a` 0..4 (nair fair bair uair dair), facing `f`.
static HostPad aerial_pad(int a, float f, int lx)
{
    switch (a) {
    case 0:
        return pad_of(B_A, 0, 0, 0, 0, 0);
    case 1:
        return pad_of(0, lx, 0, (int) (127 * f), 0, 0);
    case 2:
        return pad_of(0, lx, 0, (int) (-127 * f), 0, 0);
    case 3:
        return pad_of(0, lx, 0, 0, 127, 0);
    default:
        return pad_of(0, lx, 0, 0, -127, 0);
    }
}

/// Press one input for a frame, then settle.
static int press(HostPad p)
{
    return play(p) && settle(0);
}

/// PORT in the air and further from a floor than TECH_AHEAD frames of its
/// fall (or still rising): too early to press for a tech.
static int tech_early(void)
{
    Fighter* fp = fighter_of(eng.port);
    float down;
    if (fp == NULL || !airborne(fp)) {
        return 0;
    }
    down = -(fp->self_vel.y + fp->x8c_kb_vel.y);
    return down <= 0.0F || floor_below(fp, down * TECH_AHEAD) < 0.0F;
}

/// The general tree's getups wait for the bounce to end (pressed in it they
/// do nothing). The other searches press at once, as they did.
static int bounced(void)
{
    for (int i = 0; eng.game && i < TECH_WAIT; i++) {
        Fighter* fp = fighter_of(eng.port);
        int m = fp != NULL ? (int) fp->motion_id : 0;
        if (fp == NULL || (m != MS_DOWN_BOUND_U && m != MS_DOWN_BOUND_D &&
                           !airborne(fp)))
        {
            break; /* (in the air: moves_for looks a frame ahead) */
        }
        if (!play(neutral())) {
            return 0;
        }
    }
    return 1;
}

/// A dash needs the stick from the middle: a frame of nothing first if it
/// was held.
static int from_middle(void)
{
    if (eng.last.lx > 20 || eng.last.lx < -20) {
        return play(neutral());
    }
    return 1;
}

static int hold(HostPad p, int frames)
{
    for (int i = 0; i < frames; i++) {
        if (!play(p)) {
            return 0;
        }
    }
    return 1;
}

/// A hop (`full`: held through the squat), drifting `d` (-1 out, 0, 1 in),
/// the aerial `a` (-1: none) on the first airborne frame (the frame the
/// squat ends: squat_ends) or at the top.
static int hop(int a, int d, int full)
{
    float t = toward();
    Fighter* me = fighter_of(eng.port);
    float f = me != NULL ? me->facing_dir : t;
    int lx = (int) (d * 127 * t), pressed = a < 0;
    for (int i = 0; i < SETTLE_MAX; i++) {
        Fighter* fp = fighter_of(eng.port);
        HostPad p = pad_of(i < (full ? 9 : 1) ? B_X : 0, lx, 0, 0, 0, 0);
        if (fp == NULL) {
            return 0;
        }
        if (!pressed &&
            (full ? airborne(fp) && fp->self_vel.y <= 0.0F
                  : airborne(fp) || squat_ends(fp)))
        {
            HostPad q = aerial_pad(a, f, lx);
            q.buttons |= p.buttons;
            p = q;
            pressed = 1;
        }
        if (!play(p)) {
            return 0;
        }
        fp = fighter_of(eng.port);
        if (fp == NULL) {
            return 0;
        }
        if (a < 0 && (airborne(fp) || (!full && squat_ends(fp)))) {
            /* a hop with no aerial: on to the air's moves, from the first
               airborne frame (a full jump's own, once in the air: its X
               is held on) */
            return 1;
        }
        if (pressed && a >= 0 && i > 2) {
            return settle(lx);
        }
    }
    return 1;
}

/// A wavedash toward (`d` 1) or away (-1).
static int wavedash(int d)
{
    float t = toward();
    for (int i = 0; i < 20; i++) {
        Fighter* fp = fighter_of(eng.port);
        HostPad p = pad_of(i == 0 ? B_X : 0, 0, 0, 0, 0, 0);
        if (fp == NULL) {
            return 0;
        }
        if (airborne(fp) || (i > 0 && squat_ends(fp))) {
            /* the air dodge on the first airborne frame */
            p = pad_of(B_R, (int) (d * 100 * t), -80, 0, 0, 255);
            if (!play(p)) {
                return 0;
            }
            return settle(0);
        }
        if (!play(p)) {
            return 0;
        }
    }
    return settle(0);
}

/* How far a dash goes before the move made out of it (dash_to). */
enum { DASH_STARTED, DASH_TURNABLE, DASH_LAST };

/* Each character's dash: the animation frame after which a stick still
   held starts the run on the next frame (0: not measured yet). Not the
   game's state: it survives the search's rewinds. */
#define KINDS_MAX 64
static float run_at[KINDS_MAX];

static void mark(void);
static void back_to(int at, int t);

/// Is this the dash's last frame before a run: would a stick still held
/// on the next frame start the run? The dash's script sets its run flag
/// (cmd_vars[0]) in the next frame's animation, which the game runs
/// before that frame's input, so the flag cannot be read a frame early.
/// Measured once per character instead: the next frame played with the
/// stick held, and undone (not counted against the budget).
static int dash_ends(Fighter* fp, int stick)
{
    int kind = (int) fp->kind, at, t = eng.t, ran = 0;
    float frame = fp->cur_anim_frame;
    long spent = eng.spent;
    if (kind >= 0 && kind < KINDS_MAX && run_at[kind] > 0.0F) {
        return frame + 0.5F >= run_at[kind];
    }
    mark();
    at = eng.marks;
    if (play(pad_of(0, stick, 0, 0, 0, 0))) {
        Fighter* after = fighter_of(eng.port);
        ran = after != NULL && (int) after->motion_id == MS_RUN;
    }
    back_to(at, t);
    eng.spent = spent;
    if (ran && kind >= 0 && kind < KINDS_MAX) {
        run_at[kind] = frame;
    }
    return ran;
}

/// Dash `dir` (+1 or -1 along the stage), the stick held full that way,
/// until the dash is far enough: started; past the frames in which a
/// reversal does nothing (the game's p_ftCommonData->x44: a dash's first
/// 4; then a dash attack comes out too: the next frame's input is read
/// after its animation has moved on, so one frame on); or at its last
/// frame before it becomes a run (dash_ends). From standing, walking or
/// turning; out of a dash either way (a dash the other way is reversed: a
/// turn, then a dash back). `run_ok`: a run that way will do (a dash grab
/// out of a run). 0 if it never gets there (a run, the air).
static int dash_to(float dir, int how, int run_ok)
{
    int stick = (int) (127 * dir);
    for (int i = 0; i < 40; i++) {
        Fighter* fp = fighter_of(eng.port);
        int m;
        if (fp == NULL || airborne(fp)) {
            return 0;
        }
        m = (int) fp->motion_id;
        if (m == MS_DASH && fp->facing_dir * dir > 0.0F) {
            if (how == DASH_STARTED ||
                (how == DASH_TURNABLE &&
                 fp->cur_anim_frame + 1.0F > p_ftCommonData->x44) ||
                (how == DASH_LAST && dash_ends(fp, stick)))
            {
                return 1;
            }
        } else if (m >= MS_RUN && m <= MS_RUN_BRAKE) {
            return run_ok && m != MS_RUN_BRAKE && fp->facing_dir * dir > 0.0F;
        } else if (i == 0 && m != MS_DASH && m != MS_TURN &&
                   (eng.last.lx > 20 || eng.last.lx < -20))
        {
            /* a dash needs the stick from the middle */
            if (!play(neutral())) {
                return 0;
            }
        }
        if (!play(pad_of(0, stick, 0, 0, 0, 0))) {
            return 0;
        }
    }
    return 0;
}

/// The attack `a` (PIVOT_NAME) on the frame after a pivot's turn, facing
/// `t`: the stick under 0.8 (a tilt's angle, or none), else the turn
/// would become a dash back.
static HostPad pivot_attack(int a, float t)
{
    switch (a) {
    case 0:
        return pad_of(B_A, 0, 0, 0, 0, 0);
    case 1:
        return pad_of(B_A, (int) (50 * t), 0, 0, 0, 0);
    case 2:
        return pad_of(0, 0, 0, (int) (127 * t), 0, 0);
    case 3:
        return pad_of(B_A, 0, 50, 0, 0, 0);
    case 4:
        return pad_of(0, 0, 0, 0, 127, 0);
    case 5:
        return pad_of(B_A, 0, -50, 0, 0, 0);
    case 6:
        return pad_of(0, 0, 0, 0, -127, 0);
    default:
        return pad_of(B_Z, 0, 0, 0, 0, 0);
    }
}

/// A pivot into attack `a`: a dash away from the target (`longest`: to
/// its last frame before a run; else the shortest a reversal turns), the
/// stick flicked full toward it for one frame (a smash turn: the fighter
/// faces the target, standing), and on the next the attack, which leaves
/// the turn before it can become a dash back. As the pivot drill measured
/// it: 0.8 reached within 2 frames of crossing the middle, under it the
/// frame after the turn; full held for 2 frames dashes back.
static int pivot(int a, int longest)
{
    float t = toward();
    return dash_to(-t, longest ? DASH_LAST : DASH_TURNABLE, 0) &&
           play(pad_of(0, (int) (127 * t), 0, 0, 0, 0)) &&
           press(pivot_attack(a, t));
}

/// A waveland: in the air, falling onto a floor (a platform, the stage),
/// an air dodge down and `d` (1 in, -1 out, 0 straight down) on the last
/// frame before the fall would land by itself, so the dodge lands: its
/// landing lag (LandingFallSpecial) and its slide. Waits for the fall
/// first (a jump's rise, the top), at most SETTLE_MAX frames.
static int waveland(int d)
{
    float t = toward();
    for (int i = 0; i < SETTLE_MAX; i++) {
        Fighter* fp = fighter_of(eng.port);
        float below, vy;
        if (fp == NULL) {
            return 0;
        }
        if (!airborne(fp)) {
            return settle(0); /* down already */
        }
        below = floor_below(fp, 200.0F);
        vy = fp->self_vel.y + fp->x8c_kb_vel.y;
        if (below >= 0.0F && vy <= 0.0F && below <= 0.5F - vy) {
            HostPad p = d == 0 ? pad_of(B_R, 0, -127, 0, 0, 255)
                               : pad_of(B_R, (int) (d * 100 * t), -80, 0,
                                        0, 255);
            return play(p) && settle(0);
        }
        if (!play(neutral())) {
            return 0;
        }
    }
    return 1;
}

/// Play macro `m` from where the line is. 0 if the line must stop.
static int run_macro(int m)
{
    float t = toward();
    int in = (int) (127 * t);
    if (m >= M_SH_FIRST && m <= M_SH_LAST) {
        int k = m - M_SH_FIRST;
        return hop(k / 2, k % 2 == 0 ? 1 : 0, 0);
    }
    if (m >= M_FH_FIRST && m <= M_FH_LAST) {
        return hop(m - M_FH_FIRST, 1, 1);
    }
    if (m >= M_SH_OUT_FIRST && m <= M_SH_OUT_LAST) {
        return hop(m - M_SH_OUT_FIRST, -1, 0); /* drifting away */
    }
    if (m >= M_AIR_FIRST && m <= M_AIR_LAST) {
        int k = m - M_AIR_FIRST, d = 1 - k % 3;
        Fighter* fp = fighter_of(eng.port);
        float f = fp != NULL ? fp->facing_dir : t;
        int lx = (int) (d * 127 * t);
        return play(aerial_pad(k / 3, f, lx)) && settle(lx);
    }
    if (m >= M_PIVOT_FIRST && m <= M_PIVOT_LAST) {
        int k = m - M_PIVOT_FIRST;
        return pivot(k / 2, k % 2);
    }
    switch (m) {
    case M_DASH_GRAB:
        /* a dash toward the target (from standing: its first frame), Z */
        return dash_to(t, DASH_STARTED, 1) &&
               press(pad_of(B_Z, in, 0, 0, 0, 0));
    case M_JC_GRAB:
    case M_JC_USMASH:
        /* out of a dash toward the target, the jump, and in its squat's
           first frame Z (a standing grab) or up on the C-stick: either
           keeps the dash's slide */
        return dash_to(t, DASH_STARTED, 1) &&
               play(pad_of(B_X, in, 0, 0, 0, 0)) &&
               press(m == M_JC_GRAB ? pad_of(B_Z, 0, 0, 0, 0, 0)
                                    : pad_of(0, 0, 0, 0, 127, 0));
    case M_RUN_ATTACK:
        /* a dash toward the target until a dash attack comes out of it
           (past its first 4 frames; a run will do), then A */
        return dash_to(t, DASH_TURNABLE, 1) &&
               press(pad_of(B_A, in, 0, 0, 0, 0));
    case M_BOOST_GRAB:
        /* a dash attack (out of a dash past its first 4 frames, or a run),
           Z on its next frame: a dash grab with the dash attack's speed
           (Z on its 2nd to 4th frame grabs: p_ftCommonData->x68) */
        return dash_to(t, DASH_TURNABLE, 1) &&
               play(pad_of(B_A, in, 0, 0, 0, 0)) &&
               press(pad_of(B_Z, in, 0, 0, 0, 0));
    case M_DASH_DANCE:
        /* a dash out and one back in, 8 frames each (the reversal a turn
           and a dash back), let go */
        return from_middle() && hold(pad_of(0, -in, 0, 0, 0, 0), 8) &&
               hold(pad_of(0, in, 0, 0, 0, 0), 8) && settle(0);
    case M_CROUCH: {
        /* on a platform a stick smashed down drops through it: there it
           goes down slowly (out of the dead zone for 6 frames first) */
        Fighter* fp = fighter_of(eng.port);
        if (fp != NULL && !airborne(fp) &&
            mpColl_IsOnPlatform(&fp->coll_data) &&
            !hold(pad_of(0, 0, -30, 0, 0, 0), 6))
        {
            return 0;
        }
        return hold(pad_of(0, 0, -127, 0, 0, 0), 8);
    }
    case M_PLATFORM_DROP: {
        /* the stick smashed down from the middle: a crouch, and through */
        if ((eng.last.ly < -20 || eng.last.lx > 20 || eng.last.lx < -20) &&
            !play(neutral()))
        {
            return 0;
        }
        for (int i = 0; i < 12; i++) {
            Fighter* fp = fighter_of(eng.port);
            if (fp == NULL) {
                return 0;
            }
            if (airborne(fp)) {
                break;
            }
            if (!play(pad_of(0, 0, -127, 0, 0, 0))) {
                return 0;
            }
        }
        return settle(0);
    }
    case M_WAVELAND_IN:
        return waveland(1);
    case M_WAVELAND_OUT:
        return waveland(-1);
    case M_WAVELAND:
        return waveland(0);
    case M_WAIT:
        return hold(neutral(), 6);
    case M_WALK_IN:
    case M_WALK_OUT:
        return hold(pad_of(0, (int) ((m == M_WALK_IN ? 45 : -45) * t), 0,
                           0, 0, 0),
                    8) &&
               settle(0);
    case M_DASH_IN:
    case M_DASH_OUT:
        return from_middle() &&
               hold(pad_of(0, m == M_DASH_IN ? in : -in, 0, 0, 0, 0), 8) &&
               settle(0);
    case M_JAB:
        return press(pad_of(B_A, 0, 0, 0, 0, 0));
    case M_FTILT:
        return hold(pad_of(0, (int) (50 * t), 0, 0, 0, 0), 3) &&
               press(pad_of(B_A, (int) (50 * t), 0, 0, 0, 0));
    case M_UTILT:
        return hold(pad_of(0, 0, 50, 0, 0, 0), 3) &&
               press(pad_of(B_A, 0, 50, 0, 0, 0));
    case M_DTILT:
        return hold(pad_of(0, 0, -50, 0, 0, 0), 3) &&
               press(pad_of(B_A, 0, -50, 0, 0, 0));
    case M_FSMASH:
        return press(pad_of(0, 0, 0, in, 0, 0));
    case M_USMASH:
        return press(pad_of(0, 0, 0, 0, 127, 0));
    case M_DSMASH:
        return press(pad_of(0, 0, 0, 0, -127, 0));
    case M_GRAB:
        return press(pad_of(B_Z, 0, 0, 0, 0, 0));
    case M_DASH_ATTACK:
        return press(pad_of(B_A, in, 0, 0, 0, 0));
    case M_SHIELD:
        return hold(pad_of(B_R, 0, 0, 0, 0, 255), 8);
    case M_DOWN_B:
        return press(pad_of(B_B, 0, -127, 0, 0, 0));
    case M_NEUTRAL_B:
        return press(pad_of(B_B, 0, 0, 0, 0, 0));
    case M_SIDE_B:
        return press(pad_of(B_B, in, 0, 0, 0, 0));
    case M_UP_B:
        return press(pad_of(B_B, 0, 127, 0, 0, 0));
    case M_WD_IN:
        return wavedash(1);
    case M_WD_OUT:
        return wavedash(-1);
    case M_HOP_IN:
        return hop(-1, 1, 0);
    case M_HOP_OUT:
        return hop(-1, -1, 0);
    case M_JUMP_IN:
        return hop(-1, 1, 1);
    case M_JUMP:
        return hop(-1, 0, 1);
    case M_JUMP_OUT:
        return hop(-1, -1, 1);
    case M_DRIFT_IN:
        return hold(pad_of(0, in, 0, 0, 0, 0), 6);
    case M_DRIFT_OUT:
        return hold(pad_of(0, -in, 0, 0, 0, 0), 6);
    case M_DRIFT_NONE:
        return hold(neutral(), 6);
    case M_FASTFALL: {
        for (int i = 0; i < SETTLE_MAX; i++) {
            Fighter* fp = fighter_of(eng.port);
            if (fp == NULL) {
                return 0;
            }
            if (fp->self_vel.y < 0.0F) {
                return play(pad_of(0, 0, -127, 0, 0, 0)) && settle(0);
            }
            if (!play(neutral())) {
                return 0;
            }
        }
        return 1;
    }
    case M_DJ_IN:
    case M_DJ_OUT:
        return play(pad_of(B_X, m == M_DJ_IN ? in : -in, 0, 0, 0, 0)) &&
               settle(m == M_DJ_IN ? in : -in);
    case M_OOS_GRAB:
        return press(pad_of(B_R | B_A, 0, 0, 0, 0, 255));
    /* Out of shield the jump is pressed with the shield still held: X with
       R let go is the shield dropped (and a spot dodge after). */
    case M_OOS_USMASH:
        return play(pad_of(B_X | B_R, 0, 0, 0, 0, 255)) &&
               press(pad_of(0, 0, 0, 0, 127, 0));
    case M_OOS_JUMP:
        return press(pad_of(B_X | B_R, 0, 0, 0, 0, 255));
    case M_SPOTDODGE:
        return press(pad_of(B_R, 0, -127, 0, 0, 255));
    case M_ROLL_IN:
        return press(pad_of(B_R, in, 0, 0, 0, 255));
    case M_ROLL_OUT:
        return press(pad_of(B_R, -in, 0, 0, 0, 255));
    case M_SHIELD_HOLD:
        return hold(pad_of(B_R, 0, 0, 0, 0, 255), 6);
    case M_SHIELD_DROP:
        return press(neutral());
    case M_THROW_F:
        return press(pad_of(0, in, 0, 0, 0, 0));
    case M_THROW_B:
        return press(pad_of(0, -in, 0, 0, 0, 0));
    case M_THROW_U:
        return press(pad_of(0, 0, 127, 0, 0, 0));
    case M_THROW_D:
        return press(pad_of(0, 0, -127, 0, 0, 0));
    case M_HOP:
        return hop(-1, 0, 0);
    case M_OOS_DOWN_B: {
        /* the jump, then down-B on the frame its squat ends (squat_ends:
           Fox and Falco's shine out of shield, on frame 4 of the jump;
           waiting until the fighter was seen in the air, it came on
           frame 5) */
        Fighter* fp;
        if (!play(pad_of(B_X | B_R, 0, 0, 0, 0, 255))) {
            return 0;
        }
        for (int i = 0; i < 10; i++) {
            fp = fighter_of(eng.port);
            if (fp == NULL) {
                return 0;
            }
            if ((int) fp->motion_id != MS_KNEEBEND || squat_ends(fp)) {
                break;
            }
            if (!play(neutral())) {
                return 0;
            }
        }
        return press(pad_of(B_B, 0, -127, 0, 0, 0));
    }
    case M_OOS_UP_B:
        return press(pad_of(B_B, 0, 127, 0, 0, 0));
    case M_TECH:
    case M_TECH_IN:
    case M_TECH_OUT: {
        int lx = m == M_TECH ? 0 : m == M_TECH_IN ? in : -in;
        /* (the general tree: pressed as the floor comes. Pressed at once a
           tech lasts 20 frames, and a throw that lands on the 22nd was
           never teched. The stick is held till the floor, where the game
           reads which way it rolls. The other searches press at once and
           let go, as they did) */
        if (!eng.game) {
            return press(pad_of(B_R, lx, 0, 0, 0, 255));
        }
        for (int i = 0; i < TECH_WAIT && tech_early(); i++) {
            if (!play(neutral())) {
                return 0;
            }
        }
        return play(pad_of(B_R, lx, 0, 0, 0, 255)) && settle(lx);
    }
    case M_GETUP:
        return bounced() && press(pad_of(0, 0, 127, 0, 0, 0));
    case M_GETUP_ATTACK:
        return bounced() && press(pad_of(B_A, 0, 0, 0, 0, 0));
    case M_GETUP_IN:
        return bounced() && press(pad_of(0, in, 0, 0, 0, 0));
    case M_GETUP_OUT:
        return bounced() && press(pad_of(0, -in, 0, 0, 0, 0));
    case M_LEDGE_GETUP:
    case M_LEDGE_ROLL:
    case M_LEDGE_JUMP:
    case M_LEDGE_ATTACK:
    case M_LEDGE_DROP: {
        /* toward the stage: where the fighter faces, hanging */
        Fighter* fp = fighter_of(eng.port);
        int st = (int) (127 * (fp != NULL ? fp->facing_dir : 1.0F));
        HostPad p = m == M_LEDGE_GETUP   ? pad_of(0, st, 0, 0, 0, 0)
                    : m == M_LEDGE_ROLL  ? pad_of(B_R, 0, 0, 0, 0, 255)
                    : m == M_LEDGE_JUMP  ? pad_of(B_X, 0, 0, 0, 0, 0)
                    : m == M_LEDGE_ATTACK ? pad_of(B_A, 0, 0, 0, 0, 0)
                                          : pad_of(0, 0, -127, 0, 0, 0);
        return press(p);
    }
    case M_UP_B_IN:
    case M_UP_B_OUT: {
        /* the angle held through the move (Fire Fox's is read at the end
           of its charge) */
        int lx = (int) ((m == M_UP_B_IN ? 90 : -90) * t);
        return play(pad_of(B_B, 0, 127, 0, 0, 0)) && settle_xy(lx, 90);
    }
    case M_AIRDODGE_IN:
        return press(pad_of(B_R, in, 0, 0, 0, 255));
    case M_AIRDODGE_OUT:
        return press(pad_of(B_R, -in, 0, 0, 0, 255));
    case M_AIRDODGE_UP:
        return press(pad_of(B_R, 0, 127, 0, 0, 255));
    case M_AIRDODGE_DOWN:
        return press(pad_of(B_R, 0, -127, 0, 0, 255));
    default:
        return hold(neutral(), 6);
    }
}

/// The macros the fighter's state allows now.
static int moves_here(int* out)
{
    Fighter* a = fighter_of(eng.port);
    int n = 0, m;
    if (a == NULL) {
        return 0;
    }
    m = (int) a->motion_id;
    if (m == MS_CATCH_WAIT) {
        for (int i = M_THROW_F; i <= M_THROW_D; i++) {
            out[n++] = i;
        }
    } else if (m == MS_GUARD || m == MS_GUARD_ON || m == MS_GUARD_REFLECT) {
        /* (a shield's first frames are its reflecting window) */
        for (int i = M_OOS_GRAB; i <= M_SHIELD_DROP; i++) {
            out[n++] = i;
        }
    } else if (m == MS_CLIFF_WAIT) {
        out[n++] = M_WAIT;
        for (int i = M_LEDGE_GETUP; i <= M_LEDGE_DROP; i++) {
            out[n++] = i;
        }
    } else if (m >= MS_DOWN_FIRST && m <= MS_DOWN_LAST) {
        out[n++] = M_WAIT;
        for (int i = M_GETUP; i <= M_GETUP_OUT; i++) {
            out[n++] = i;
        }
    } else if (!can_act(a)) {
        out[n++] = M_WAIT;
        if (airborne(a) &&
            (m == MS_DAMAGE_FALL ||
             (m >= MS_DAMAGE_FIRST && m <= MS_DAMAGE_LAST)))
        {
            for (int i = M_TECH; i <= M_TECH_OUT; i++) {
                out[n++] = i;
            }
        }
    } else if (airborne(a)) {
        for (int i = M_AIR_FIRST; i <= M_DJ_OUT; i++) {
            if ((i == M_DJ_IN || i == M_DJ_OUT) && a->x1968_jumpsUsed >= 2) {
                continue;
            }
            out[n++] = i;
        }
        /* specials and air dodges: recovering, escaping */
        out[n++] = M_UP_B;
        out[n++] = M_SIDE_B;
        out[n++] = M_DOWN_B;
        out[n++] = M_NEUTRAL_B;
        for (int i = M_UP_B_IN; i <= M_AIRDODGE_DOWN; i++) {
            out[n++] = i;
        }
        /* a waveland: with a floor below within reach */
        {
            float below = floor_below(a, WAVELAND_REACH);
            if (below >= 0.0F) {
                for (int i = M_WAVELAND_IN; i <= M_WAVELAND; i++) {
                    out[n++] = i;
                }
            }
        }
        if (m == MS_DAMAGE_FALL) {
            for (int i = M_TECH; i <= M_TECH_OUT; i++) {
                out[n++] = i;
            }
        }
    } else {
        int running = m == MS_DASH || m == MS_RUN;
        for (int i = M_WAIT; i <= M_FH_LAST; i++) {
            if (i == M_DASH_ATTACK && !running) {
                continue;
            }
            if (running && (i == M_JAB || i == M_FTILT || i == M_UTILT ||
                            i == M_DTILT))
            {
                continue; /* out of a run, A is a dash attack */
            }
            out[n++] = i;
        }
        {
            /* a run cannot pivot or dash dance (it turns slowly), and the
               dash moves go toward the target: not out of a run away */
            int run = m >= MS_RUN && m <= MS_RUN_BRAKE;
            int away = run && a->facing_dir * toward() < 0.0F;
            if (!run) {
                for (int i = M_PIVOT_FIRST; i <= M_PIVOT_LAST; i++) {
                    out[n++] = i;
                }
            }
            if (!away && m != MS_RUN_BRAKE) {
                for (int i = M_DASH_GRAB; i <= M_BOOST_GRAB; i++) {
                    out[n++] = i;
                }
                out[n++] = M_RUN_ATTACK;
            }
            if (!run) {
                out[n++] = M_DASH_DANCE;
            }
            out[n++] = M_CROUCH;
            if (mpColl_IsOnPlatform(&a->coll_data)) {
                out[n++] = M_PLATFORM_DROP;
            }
            for (int i = M_SH_OUT_FIRST; i <= M_SH_OUT_LAST; i++) {
                out[n++] = i;
            }
        }
    }
    return n;
}

/// Would moves_here offer only waiting (and techs): the fighter cannot
/// act, and is not in a state with moves of its own (holding a grab, the
/// shield, the ledge, lying down)?
static int stuck_own(Fighter* a, int own)
{
    int m = (int) a->motion_id;
    return !(m == MS_CATCH_WAIT || m == MS_GUARD || m == MS_GUARD_ON ||
             m == MS_GUARD_REFLECT || m == MS_CLIFF_WAIT ||
             (m >= MS_DOWN_FIRST && m <= MS_DOWN_LAST)) &&
           !can_act_own(a, own);
}

static int stuck(Fighter* a)
{
    return stuck_own(a, eng.ia_own[eng.t]);
}

/// The macros PORT may begin at this branch point, the game exactly as it
/// was marked (`at`, `t` frames from the root): a move begun here plays
/// its first input on the coming frame. A fighter that cannot act now but
/// whose state ends on the coming frame into one that can (its animation
/// ending in Fighter_procAnim, its hitlag in Fighter_procHitlag, both
/// before Fighter_procInput reads the frame's input: shield stun into the
/// shield, landing lag, a jump squat, an attack, a grab, a throw or a
/// getup into standing or the air) is offered the moves of the state it
/// ends into. Found by playing the coming frame ahead with the pad held on
/// the one before (the shield still held in shield stun: let go, it would
/// end into the shield's drop) and going back; not counted against the
/// budget, as dash_ends' look is not.
static int moves_for(int* out, int at, int t)
{
    Fighter* a = fighter_of(eng.port);
    long spent = eng.spent;
    int n = 0;
    if (a == NULL) {
        return 0;
    }
    if (!stuck(a)) {
        return moves_here(out);
    }
    if (eng.t < eng.horizon && !eng.scene_end) {
        HostPad held = eng.last;
        int played;
        play(held);
        played = eng.t > t;
        a = fighter_of(eng.port);
        if (played && a != NULL && !stuck(a)) {
            n = moves_here(out);
        }
        if (played) {
            back_to(at, t);
            eng.last = held; /* (at the root: the pad the game held) */
        }
        eng.spent = spent;
    }
    return n > 0 ? n : moves_here(out);
}

/* ---- the search ------------------------------------------------------------- */

/// Past the search's time limit: what has been found is the answer.
static int out_of_time(void)
{
    struct timespec now;
    if (eng.ms_limit <= 0 || eng.out_of_time) {
        return eng.out_of_time;
    }
    clock_gettime(CLOCK_MONOTONIC, &now);
    if ((now.tv_sec - eng.t0.tv_sec) * 1000.0 +
            (now.tv_nsec - eng.t0.tv_nsec) / 1e6 >
        eng.ms_limit)
    {
        eng.out_of_time = 1;
    }
    return eng.out_of_time;
}

static void mark(void)
{
    host_rb_mark();
    eng.marks++;
    eng.mark_t = eng.t;
}

/// Back to the branch point marked as `at` (marks counted from the root's,
/// 1), `t` frames from the root.
static void back_to(int at, int t)
{
    host_rb_mark();
    eng.marks++;
    if (host_rb_rewind(eng.marks - at) < 0) {
        host_fatal("engine: could not go back %d", eng.marks - at);
    }
    eng.marks = at;
    eng.t = t;
    eng.scene_end = 0;
    eng.last = t > 0 ? eng.path[t - 1] : neutral();
    eng.from_root = at == 1;
    eng.mark_t = t;
    eng.spent += eng.game ? GAME_MARK_COST : MARK_COST;
}

/// The path so far as a line, named `name` (NULL: its macros joined),
/// kept if it is the best of its key (`key`, DEPTH_MAX numbers) and the
/// table has room or it beats the worst kept.
static void keep_as(Line* l, const int* key, const char* name)
{
    char* s;
    int slot = -1;
    for (int i = 0; i < eng.nlines; i++) {
        if (memcmp(eng.keys[i], key, sizeof eng.keys[i]) == 0) {
            slot = i;
            break;
        }
    }
    if (slot >= 0 && l->value <= eng.lines[slot].value) {
        return;
    }
    if (slot < 0) {
        if (eng.nlines < LINES_MAX) {
            slot = eng.nlines++;
        } else {
            int worst = 0;
            for (int i = 1; i < eng.nlines; i++) {
                if (eng.lines[i].value < eng.lines[worst].value) {
                    worst = i;
                }
            }
            if (l->value <= eng.lines[worst].value) {
                return;
            }
            slot = worst;
        }
        memcpy(eng.keys[slot], key, sizeof eng.keys[slot]);
    }
    s = l->names;
    s[0] = 0;
    if (name != NULL) {
        snprintf(s, NAMES_MAX, "%s", name);
    }
    for (int i = 0; name == NULL && i < eng.nnames; i++) {
        size_t used = strlen(s);
        snprintf(s + used, NAMES_MAX - used, "%s%s", i ? "+" : "",
                 macro_names[eng.names[i]]);
    }
    memcpy(l->pads, eng.path + eng.base, sizeof(HostPad) * (size_t) l->len);
    l->first_len = eng.first_len;
    eng.lines[slot] = *l;
}

/// A line of the tree: its key is its first `split` moves (-1 past the end
/// of a shorter one).
static void keep(Line* l)
{
    int key[DEPTH_MAX];
    if (eng.front > 0 && l->cross != 0) {
        eng.crossed++; /* past the target in its own frames (front=) */
        return;
    }
    for (int i = 0; i < DEPTH_MAX; i++) {
        key[i] = i < eng.split && i < eng.nnames ? eng.names[i] : -1;
    }
    keep_as(l, key, NULL);
}

/// From the branch point marked `at`, `depth` macros deep: try every move
/// once, then search the best deeper with the rest of `budget`. Returns
/// the best score found below.
static float node(int at, int depth, long budget)
{
    int moves[M_COUNT], t0 = eng.t, n = moves_for(moves, at, t0),
                        order[M_COUNT];
    float val[M_COUNT], best = -1e9F;
    long start = eng.spent, left;

    {
        /* the moves the drill allows here; a fighter that cannot act
           still waits */
        const unsigned char* allowed =
            depth == 0 ? eng.root_allowed : eng.then_allowed;
        int k = 0;
        for (int i = 0; i < n; i++) {
            if (allowed[moves[i]] ||
                (depth > 0 && n == 1 && moves[i] == M_WAIT))
            {
                moves[k++] = moves[i];
            }
        }
        n = k;
    }
    if (n == 0) {
        return score().value;
    }
    for (int i = 0; i < n; i++) {
        Line l;
        if (i > 0 && out_of_time()) {
            n = i; /* the moves ranked so far */
            break;
        }
        if (i > 0) {
            back_to(at, t0);
        }
        eng.names[depth] = moves[i];
        eng.nnames = depth + 1;
        run_macro(moves[i]);
        if (depth == 0) {
            eng.first_len = eng.t - eng.base;
        }
        eng.trials++;
        l = score();
        val[i] = l.value;
        order[i] = i;
        keep(&l);
        if (l.value > best) {
            best = l.value;
        }
    }
    left = budget - (eng.spent - start);
    if (depth + 1 >= eng.depth_max || left < MIN_BUDGET) {
        return best;
    }
    /* the best first */
    for (int i = 1; i < n; i++) {
        int k = order[i], j = i;
        while (j > 0 && val[order[j - 1]] < val[k]) {
            order[j] = order[j - 1];
            j--;
        }
        order[j] = k;
    }
    /* Each of the best (up to WIDE) gets a reduced share first, the rest
       of the budget goes to the best by halves. */
    long wide = left / REDUCED_BUDGET, extra;
    if (wide > WIDE) {
        wide = WIDE;
    }
    if (wide > n) {
        wide = n;
    }
    if (wide == 0) {
        wide = 1;
    }
    extra = left - wide * REDUCED_BUDGET;
    if (extra < 0) {
        extra = 0;
    }
    for (int r = 0; r < wide; r++) {
        int i = order[r];
        long share = (wide == 1 && extra == 0 ? left : REDUCED_BUDGET) +
                     (extra >> (r + 1));
        int child;
        float v;
        if (share < MIN_BUDGET || out_of_time()) {
            break;
        }
        back_to(at, t0);
        eng.names[depth] = moves[i];
        eng.nnames = depth + 1;
        eng.exact = 1; /* (deeper from it: its settle exact) */
        if (!run_macro(moves[i]) || eng.t >= eng.horizon) {
            eng.exact = 0;
            left -= share;
            continue;
        }
        eng.exact = 0;
        if (depth == 0) {
            eng.first_len = eng.t - eng.base;
        }
        mark();
        child = eng.marks;
        v = node(child, depth + 1, share);
        if (v > best) {
            best = v;
        }
        left -= share;
    }
    return best;
}

/* ---- the timing scan --------------------------------------------------- */

enum { H_IN, H_NONE, H_OUT, H_WALK_IN, H_WALK_OUT, H_FF_IN, H_FF_NONE,
       H_FF_OUT, H_DOWN, H_UP, H_UP_IN, H_UP_OUT, H_DOWN_IN, H_DOWN_OUT,
       H_COUNT };
static const char* const HOLD_NAME[H_COUNT] = {
    "in", "none", "out", "walk_in", "walk_out", "ff_in", "ff_none", "ff_out",
    "down", "up", "up_in", "up_out", "down_in", "down_out",
};

/// This frame's pad of hold `h`: the stick toward the target (as it is
/// now), none, or away; walking; ff_: and down once, the first frame the
/// fighter falls (`*ff` then set); down (a crouch), up and the diagonals
/// (DI, a drift).
static HostPad hold_pad(int h, int* ff)
{
    static const int lx_of[H_COUNT] = { 127, 0,  -127, 45, -45, 127, 0,
                                        -127, 0, 0,    90, -90, 90,  -90 };
    static const int ly_of[H_COUNT] = { 0, 0,   0,   0,  0,   0,  0,
                                        0, -127, 127, 90, 90, -90, -90 };
    Fighter* a = fighter_of(eng.port);
    HostPad p = pad_of(0, (int) (lx_of[h] * toward()), ly_of[h], 0, 0, 0);
    if (h >= H_FF_IN && !*ff && a != NULL && airborne(a) &&
        a->self_vel.y < 0.0F)
    {
        p.ly = -127;
        *ff = 1;
    }
    return p;
}

/// sure=F: do enough lines connect, none of them before F?
static int only_sure(void)
{
    return eng.sure > 0 && !eng.oracle && !eng.sure_found &&
           eng.enough > 0 && eng.connected >= eng.enough;
}

static int out_of_budget(void)
{
    return out_of_time() || (eng.budget > 0 && eng.spent > eng.budget) ||
           (eng.enough > 0 && eng.connected >= eng.enough && !only_sure());
}

/// Are the two fighters within `near` of each other (always, with 0)?
static int near_enough(void)
{
    Fighter* a = fighter_of(eng.port);
    Fighter* t = fighter_of(eng.target);
    float dx, dy;
    if (eng.near <= 0.0F) {
        return 1;
    }
    if (a == NULL || t == NULL) {
        return 0;
    }
    dx = a->cur_pos.x - t->cur_pos.x;
    dy = a->cur_pos.y - t->cur_pos.y;
    return dx * dx + dy * dy <= eng.near * eng.near;
}

/* A ledge this close (units) ends a hold (norun). */
#define HOLD_EDGE 10.0F

/// Whether a hold played this far has gone where a drill's approach should
/// not (norun=1): on the ground, its fighter running (a dash held past the
/// initial dash: TurnRun 19, Run, RunDirect, RunBrake), past the target
/// (`side` the way it was at the hold's start: the stick, toward the target
/// each frame, would now turn it round) or near the ledge.
static int hold_strayed(float side)
{
    Fighter* a = fighter_of(eng.port);
    int m;
    if (!eng.norun || a == NULL || airborne(a)) {
        return 0;
    }
    m = (int) a->motion_id;
    return m == MS_TURN + 1 || (m >= MS_RUN && m <= MS_RUN_BRAKE) ||
           toward() != side ||
           fabsf(a->cur_pos.x) > stage_half() - HOLD_EDGE;
}

/* front=N: frames after the contact a line is followed at most (a hit
   into tumble, a grab, a move whose end never comes) */
#define FRONT_MOST 60

/// front=N: the last frame front= checks (as eng.t counts them), once it
/// is known and has been played: the later of the frame PORT's move was
/// over (done_at) and the frame the target's answer would hit (its first
/// frame out of shield stun + N - 1; a contact not on a shield: none); 0
/// before.
static int front_end(void)
{
    int t = eng.t, w = eng.done_at[t];
    if (w == 0) {
        return 0;
    }
    if (eng.contact_kind[t] == 2) {
        if (eng.free_at[t] == 0) {
            return 0;
        }
        if (eng.free_at[t] + eng.front - 1 > w) {
            w = eng.free_at[t] + eng.front - 1;
        }
    }
    return t >= w ? w : 0;
}

/// front=N: has PORT stayed on the side of the target its line started
/// from (eng.front_side), from the line's start through its first contact
/// and on to front_end: its move over (it hit in the air and has landed,
/// or on the ground it can act again) and the frame an answer pressed on
/// the target's first frame out of shield stun would hit (eng.front
/// frames, that one counted as 1: a frame-4 shine out of shield,
/// front=4), whichever is later? The frames past the line's end are
/// played with PORT letting go,
/// as a committed line ends (`rest` first: a plan's own pads after its
/// contact, eval=1); they are not the line's, and its caller goes back to
/// its branch point after. 1 with no front= or no contact.
static int front_ok(const HostPad* rest, int nrest)
{
    int stop = eng.stop_contact, trial = eng.trial_end;
    int horizon = eng.horizon, w;
    if (eng.front <= 0 || eng.contact_kind[eng.t] == 0) {
        return 1;
    }
    eng.stop_contact = 0;
    eng.trial_end = 0;
    eng.horizon = HORIZON_MAX;
    for (int i = 0; front_end() == 0 && eng.cross_at[eng.t] == 0 &&
                    eng.t < eng.contact_at[eng.t] + FRONT_MOST;
         i++)
    {
        if (!play(i < nrest ? rest[i] : neutral())) {
            break;
        }
    }
    w = front_end();
    if (w == 0) {
        w = eng.t; /* not over by FRONT_MOST, or past the target first */
    }
    eng.stop_contact = stop;
    eng.trial_end = trial;
    eng.horizon = horizon;
    return eng.cross_at[eng.t] == 0 || eng.base + eng.cross_at[eng.t] > w;
}

static void scan(void)
{
    int firsts[M_COUNT], nf = 0, root = eng.marks, t_root = eng.t;
    if (eng.scan_first) {
        int moves[M_COUNT], n = moves_for(moves, root, t_root);
        for (int i = 0; i < n; i++) {
            if (eng.root_allowed[moves[i]]) {
                firsts[nf++] = moves[i];
            }
        }
    }
    if (nf == 0) {
        firsts[nf++] = -1;
    }
    for (int fi = 0; fi < nf && !out_of_budget(); fi++) {
        int f = firsts[fi], at_f, t_f;
        back_to(root, t_root);
        eng.nnames = 0;
        if (f >= 0) {
            eng.names[0] = f;
            eng.nnames = 1;
            eng.exact = 1; /* (the hold and a move follow it) */
            if (!run_macro(f)) {
                eng.exact = 0;
                continue;
            }
            eng.exact = 0;
        }
        eng.first_len = eng.t - eng.base;
        mark();
        at_f = eng.marks;
        t_f = eng.t;
        for (int h = 0; h < H_COUNT && !out_of_budget(); h++) {
            int at_k = 0, ff = 0, flew = 0;
            float side;
            long hold_from;
            if (!(eng.hold_allowed & (1u << h))) {
                continue;
            }
            back_to(at_f, t_f);
            side = toward();
            hold_from = eng.spent;
            for (int k = 0; eng.t < eng.horizon && !out_of_budget(); k++) {
                Fighter* a = fighter_of(eng.port);
                if (a == NULL ||
                    (eng.oracle && eng.spent - hold_from > eng.hold_budget))
                {
                    break;
                }
                if (only_sure() && eng.t + 1 >= eng.sure) {
                    break; /* pressed here it lands too late */
                }
                if (k > 0 && hold_strayed(side)) {
                    break;
                }
                if (airborne(a)) {
                    flew = 1;
                } else if (flew) {
                    break; /* landed: nothing more to press in the air */
                }
                if (k >= eng.from && k % eng.scan_step == 0 &&
                    near_enough())
                {
                    int moves[M_COUNT], n, t_k, tried = 0;
                    /* the branch point, here: one record from at_f */
                    mark();
                    if (at_k == 0) {
                        at_k = eng.marks;
                    } else {
                        host_rb_merge();
                        eng.marks--;
                    }
                    t_k = eng.t;
                    n = moves_for(moves, at_k, t_k);
                    for (int i = 0; i < n && !out_of_budget(); i++) {
                        int m = moves[i], key[DEPTH_MAX];
                        char name[NAMES_MAX];
                        Line l;
                        if (!eng.then_allowed[m]) {
                            continue;
                        }
                        if (tried++ > 0) {
                            back_to(at_k, t_k);
                        }
                        eng.names[eng.nnames] = m;
                        eng.trial_end = eng.trial > 0 ? eng.t + eng.trial : 0;
                        if (only_sure() && (eng.trial_end == 0 ||
                                            eng.trial_end > eng.sure - 1))
                        {
                            eng.trial_end = eng.sure - 1;
                        }
                        run_macro(m);
                        eng.trial_end = 0;
                        eng.trials++;
                        l = score();
                        if (!front_ok(NULL, 0)) {
                            eng.crossed++; /* crossed up, overshot */
                            continue;
                        }
                        if (eng.front > 0) {
                            l.cross = 0; /* (any later: past what it checks) */
                        }
                        if (l.contact == 1 || l.contact == 2 || l.contact == 4) {
                            int counts = eng.nwant == 0;
                            for (int w = 0; w < eng.nwant; w++) {
                                counts |= l.contact_state == eng.want[w];
                            }
                            if (eng.oracle &&
                                (l.contact == 2 || l.taken > 0.0F))
                            {
                                counts = 0; /* (no answer to a reply) */
                            }
                            eng.connected += counts;
                            if (counts && l.contact != 2 && l.taken <= 0.0F &&
                                l.contact_at < eng.sure)
                            {
                                eng.sure_found = 1;
                            }
                        }
                        snprintf(name, sizeof name, "%s%shold_%s:%d+%s",
                                 f >= 0 ? macro_names[f] : "",
                                 f >= 0 ? "+" : "", HOLD_NAME[h], k,
                                 macro_names[m]);
                        memset(key, -1, sizeof key);
                        key[0] = f;
                        key[1] = h;
                        key[2] = k;
                        key[3] = m;
                        keep_as(&l, key, name);
                    }
                    if (tried > 0) {
                        back_to(at_k, t_k);
                    }
                }
                if (!play(hold_pad(h, &ff))) {
                    break;
                }
            }
        }
    }
}

/* ---- the target's replies ----------------------------------------------- */

/// What the path so far came to, for PORT.
static float outcome(void)
{
    int c = eng.contact_kind[eng.t];
    return c == 1 || c == 4 ? 1.0F : c == 3 ? BEATEN : 0.0F;
}

/// Moves that catch the same way: the grabs are one.
static int kind_of(int m)
{
    return m == M_DASH_GRAB || m == M_JC_GRAB || m == M_BOOST_GRAB ? M_GRAB
                                                                   : m;
}

/// The scan's best lines that catch, `most` at most and each another kind
/// of move, into `out`. -1: one lands before the target can act (sure).
static int tree_lines(int* out, int most, int sure)
{
    int order[LINES_MAX], n = 0, got = 0;
    for (int i = 0; i < eng.nlines; i++) {
        Line* l = &eng.lines[i];
        int j;
        if ((l->contact != 1 && l->contact != 4) || l->taken > 0.0F) {
            continue;
        }
        if (sure && l->contact_at < eng.free) {
            return -1;
        }
        for (j = n++; j > 0 && eng.lines[order[j - 1]].value < l->value; j--) {
            order[j] = order[j - 1];
        }
        order[j] = i;
    }
    for (int i = 0; i < n && got < most; i++) {
        int seen = 0;
        for (int j = 0; j < got; j++) {
            seen |=
                kind_of(eng.keys[out[j]][3]) == kind_of(eng.keys[order[i]][3]);
        }
        if (!seen) {
            out[got++] = order[i];
        }
    }
    return got;
}

/// Line `l` into the game: played from the branch point marked `at` (`t0`
/// frames from the root) to the target's first free frame, then on against
/// each reply. 0: one like it is there already.
static int tree_add(const Line* l, int at, int t0)
{
    float* row = tree_found.u + tree_found.n * RP_COUNT;
    int branch = eng.free - 1, at_free, on = 1;
    float left; /* the weight of the delays not played yet */
    for (int i = 0; i < tree_found.n; i++) {
        const Line* had = &tree_found.line[i];
        if (had->len == l->len &&
            memcmp(had->pads, l->pads, sizeof(HostPad) * (size_t) l->len) == 0)
        {
            return 0;
        }
    }
    tree_found.line[tree_found.n] = *l;
    l = &tree_found.line[tree_found.n++];
    eng.reply = -1;
    back_to(at, t0);
    while (on && eng.t < branch) {
        int k = eng.t - t0;
        on = play(k < l->len ? l->pads[k] : neutral());
    }
    if (!on) {
        for (int r = 0; r < RP_COUNT; r++) {
            row[r] = outcome(); /* (decided before they could act) */
        }
        return 1;
    }
    memset(row, 0, sizeof(float) * RP_COUNT);
    left = 1.0F;
    for (int d = 0, first = 1; d < eng.nslack; d++) {
        /* they have done nothing for `d` frames: caught already, no reply
           this late or later comes in time */
        if (d > 0) {
            int k = eng.t - t0;
            if (!play(k < l->len ? l->pads[k] : neutral())) {
                for (int r = first ? RP_NOTHING : RP_NOTHING + 1; r < RP_COUNT;
                     r++)
                {
                    row[r] += left * outcome();
                }
                break;
            }
        }
        if (eng.slack[d] <= 0.0F) {
            continue;
        }
        mark();
        at_free = eng.marks;
        /* (nothing is the same however late: once) */
        for (int r = first ? RP_NOTHING : RP_NOTHING + 1; r < RP_COUNT; r++) {
            back_to(at_free, branch + d);
            eng.reply = r;
            eng.reply_at = branch + d;
            while (eng.t < eng.horizon) {
                int k = eng.t - t0;
                if (!play(k < l->len ? l->pads[k] : neutral())) {
                    break;
                }
            }
            row[r] += (r == RP_NOTHING ? 1.0F : eng.slack[d]) * outcome();
        }
        first = 0;
        left -= eng.slack[d];
        eng.reply = -1;
        back_to(at_free, branch + d);
    }
    return 1;
}

/// An answer to reply `r`: a scan against a target that makes it, from the
/// same branch point; the best line found into the game. Whether one was.
static int tree_answer(int r, int at, int t0)
{
    int best, late = 0;
    for (int d = 1; d < eng.nslack; d++) {
        if (eng.slack[d] > eng.slack[late]) {
            late = d; /* (against the likeliest of them) */
        }
    }
    eng.reply_at = eng.free - 1 + late;
    eng.nlines = 0;
    eng.connected = 0;
    eng.budget = eng.spent + ORACLE_BUDGET;
    back_to(at, t0);
    eng.reply = r;
    scan();
    eng.reply = -1;
    return tree_lines(&best, 1, 0) == 1 && tree_add(&eng.lines[best], at, t0);
}

/// From the branch point marked `at` (where the scan's lines start, `t0`
/// frames from the root): the lines against the target's replies, and an
/// answer to each reply that beats them, solved.
static void tree(int at, int t0)
{
    static Line lines[LINES_MAX];
    int nlines = eng.nlines, stop = eng.stop_contact, horizon = eng.horizon;
    int step = eng.scan_step, from = eng.from, enough = eng.enough;
    int trial = eng.trial, holds = 0, chosen[2], n;
    int asked[RP_COUNT] = { 0 };
    long budget = eng.budget, spent = eng.spent;
    struct timespec a, b;

    n = tree_lines(chosen, eng.tree < 2 ? 1 : 2, 1);
    if (n <= 0 || eng.free - 1 < t0) {
        return;
    }
    clock_gettime(CLOCK_MONOTONIC, &a);
    for (int h = 0; h < H_COUNT; h++) {
        holds += (eng.hold_allowed >> h) & 1u;
    }
    eng.horizon = eng.free + TREE_AFTER;
    eng.stop_contact = 1;
    eng.trial_end = 0;
    for (int i = 0; i < n; i++) {
        tree_add(&eng.lines[chosen[i]], at, t0);
    }
    /* (the scans below use the lines' table) */
    memcpy(lines, eng.lines, sizeof(Line) * (size_t) nlines);
    eng.oracle = 1;
    eng.scan_step = ORACLE_STEP;
    eng.enough = 1;
    eng.trial = ORACLE_TRIAL;
    eng.hold_budget = ORACLE_BUDGET / (holds > 0 ? holds : 1);
    eng.from = eng.free - 1 - ORACLE_EARLY - t0;
    if (eng.from < 0) {
        eng.from = 0;
    }
    for (;;) {
        int r = -1;
        float least = 0.0F;
        tree_found.value =
            host_nash(tree_found.u, tree_found.n, RP_COUNT, 4000, 0.005F,
                      tree_found.p, tree_found.q, &tree_found.gap);
        if (tree_found.n >= eng.tree || out_of_time()) {
            break;
        }
        for (int c = 0; c < RP_COUNT; c++) {
            float v = 0.0F;
            for (int i = 0; i < tree_found.n; i++) {
                v += tree_found.p[i] * tree_found.u[i * RP_COUNT + c];
            }
            if (!asked[c] && (r < 0 || v < least)) {
                r = c;
                least = v;
            }
        }
        /* (a reply the mix already does better against is no way out) */
        if (r < 0 || least > tree_found.value + 0.05F || least > 0.95F) {
            break;
        }
        asked[r] = 1;
        tree_answer(r, at, t0);
    }
    eng.oracle = 0;
    memcpy(eng.lines, lines, sizeof(Line) * (size_t) nlines);
    eng.nlines = nlines;
    eng.horizon = horizon;
    eng.stop_contact = stop;
    eng.scan_step = step;
    eng.from = from;
    eng.enough = enough;
    eng.trial = trial;
    eng.budget = budget;
    clock_gettime(CLOCK_MONOTONIC, &b);
    tree_found.ms =
        (b.tv_sec - a.tv_sec) * 1000.0 + (b.tv_nsec - a.tv_nsec) / 1e6;
    tree_found.frames = eng.spent - spent;
}

/* ---- the general tree --------------------------------------------------- */

static void print_pads(const Line* l);
static float parse_weight(const char* line, const char* key, float def);
#include "engine_game.h"

/// A line's pads: "N BUTTONS LX LY CX CY L R" segments joined by ",".
static void print_pads(const Line* l)
{
    for (int i = 0; i < l->len;) {
        int j = i;
        while (j < l->len &&
               memcmp(&l->pads[j], &l->pads[i], sizeof(HostPad)) == 0)
        {
            j++;
        }
        printf("%s%d %x %d %d %d %d %d %d", i ? "," : "", j - i,
               l->pads[i].buttons, l->pads[i].lx, l->pads[i].ly, l->pads[i].cx,
               l->pads[i].cy, l->pads[i].lt, l->pads[i].rt);
        i = j;
    }
    printf("\n");
}

static void print_tree(void)
{
    if (tree_found.n == 0) {
        return;
    }
    printf("@ tree %.4f %.4f %.3f %ld ", tree_found.value, tree_found.gap,
           tree_found.ms, tree_found.frames);
    for (int r = 0; r < RP_COUNT; r++) {
        printf("%s%s:%.4f", r ? "," : "", REPLY_NAME[r], tree_found.q[r]);
    }
    printf("\n");
    for (int i = 0; i < tree_found.n; i++) {
        const Line* l = &tree_found.line[i];
        printf("@ answer %.4f ", tree_found.p[i]);
        for (int r = 0; r < RP_COUNT; r++) {
            printf("%s%.2f", r ? "," : "", tree_found.u[i * RP_COUNT + r]);
        }
        printf(" %s ", l->names);
        print_pads(l);
    }
}

static void reply(void)
{
    struct timespec t1;
    int order[LINES_MAX], n = 0;
    double ms;
    clock_gettime(CLOCK_MONOTONIC, &t1);
    ms = (t1.tv_sec - eng.t0.tv_sec) * 1000.0 +
         (t1.tv_nsec - eng.t0.tv_nsec) / 1e6;
    for (int i = 0; i < eng.nlines; i++) {
        int j = n++;
        while (j > 0 && eng.lines[order[j - 1]].value < eng.lines[i].value) {
            order[j] = order[j - 1];
            j--;
        }
        order[j] = i;
    }
    printf("@ ok %.3f %d %ld %d %d\n", ms, eng.trials, eng.spent, n,
           eng.crossed);
    for (int r = 0; r < n; r++) {
        Line* l = &eng.lines[order[r]];
        printf("@ line %.3f %.2f %.2f %d %d %d %.2f %.2f %.2f %d %d %d %d %d "
               "%d %s ",
               l->value, l->dmg, l->taken, l->ko, l->contact, l->contact_at,
               l->adv, l->pos, l->dist, l->len, l->first_len,
               l->contact_air, l->contact_state, l->side, l->cross,
               l->names);
        print_pads(l);
    }
    print_tree();
    if (eng.game) {
        print_game();
    }
    printf("@ end\n");
    fflush(stdout);
}

static void search_main(void)
{
    Fighter* a = fighter_of(eng.port);
    Fighter* t = fighter_of(eng.target);
    eng.pct_a = a->dmg.x1830_percent;
    eng.pct_t = t->dmg.x1830_percent;
    eng.stocks_a = Player_GetStocks(eng.port);
    eng.stocks_t = Player_GetStocks(eng.target);
    eng.last = host.pads[eng.port];
    eng.t = 0;
    eng.contact_at[0] = 0;
    eng.contact_kind[0] = 0;
    eng.contact_air[0] = 0;
    eng.contact_state[0] = 0;
    eng.cross_at[0] = 0;
    eng.free_at[0] = 0;
    eng.done_at[0] = 0;
    eng.me_air[0] = 0;
    follow_interrupt(a);
    eng.marks = 0;
    eng.base = 0;
    eng.front_side = toward(); /* a plan's (eval=1) side: from the root */
    mark(); /* the root: 1 */
    eng.from_root = 1;
    if (eng.game) {
        game_main();
    } else if (eng.npreroll > 0) {
        /* PORT's move still playing out first; the branching starts where
           it ends */
        int ok = 1, i, np = eng.npreroll;
        int stop = eng.stop_contact;
        if (eng.fresh && !eng.eval) {
            eng.stop_contact = 0; /* played to its end */
        }
        for (i = 0; i < np && ok; i++) {
            ok = play(eng.preroll[i]);
        }
        eng.stop_contact = stop;
        eng.npreroll = 0;
        if (eng.fresh && !eng.eval && ok) {
            /* the line's contacts and damage count from here */
            a = fighter_of(eng.port);
            t = fighter_of(eng.target);
            if (a != NULL && t != NULL) {
                eng.pct_a = a->dmg.x1830_percent;
                eng.pct_t = t->dmg.x1830_percent;
            }
            eng.contact_at[eng.t] = 0;
            eng.contact_kind[eng.t] = 0;
            eng.contact_air[eng.t] = 0;
            eng.contact_state[eng.t] = 0;
        }
        if (eng.eval) {
            /* a plan, scored as it is (against the target's inputs as
               given): "plan"; with front=, followed on (its own pads, then
               letting go) to see whether it stays on its side */
            int key[DEPTH_MAX];
            Line l;
            eng.base = 0;
            eng.first_len = eng.t;
            l = score();
            memset(key, -1, sizeof key);
            keep_as(&l, key, "plan");
            if (eng.front > 0) {
                int ok_front = front_ok(eng.preroll + i, np - i);
                eng.lines[eng.nlines - 1].cross =
                    ok_front ? 0 : eng.cross_at[eng.t];
            }
        } else if (ok) {
            /* the line starts here: its side from here */
            eng.base = eng.t;
            eng.front_side = toward();
            eng.cross_at[eng.t] = 0;
            eng.free_at[eng.t] = 0;
            eng.done_at[eng.t] = 0;
            eng.me_air[eng.t] = 0;
            mark();
            if (eng.scan_step > 0) {
                int at = eng.marks, t_at = eng.t;
                scan();
                if (eng.tree > 0) {
                    tree(at, t_at);
                }
            } else {
                node(eng.marks, 0, eng.budget);
            }
        }
    } else if (eng.scan_step > 0) {
        scan();
        if (eng.tree > 0) {
            tree(1, 0);
        }
    } else {
        node(1, 0, eng.budget);
    }
    if (eng.game && game_ask.what == ASK_GO) {
        /* it stays where it was played to: the mirror catches up, and
           there is nothing to go back to before it */
        host_rb_unsync();
        host_rb_start();
    } else {
        back_to(1, 0);
    }
    reply();
    eng.finished = 1;
    /* returns to eng.game_co (uc_link) */
}

/// "KEY=VALUE" in `line`, KEY a word of its own: "shield" is not found in
/// "moves=shield_hold" (it once was, and its weight then ignored).
static float parse_weight(const char* line, const char* key, float def)
{
    size_t n = strlen(key);
    float v = def;
    for (const char* p = strstr(line, key); p != NULL;
         p = strstr(p + 1, key))
    {
        if ((p == line || p[-1] == ' ') && p[n] == '=') {
            sscanf(p + n + 1, "%f", &v);
            break;
        }
    }
    return v;
}

/// "KEY=PREFIX,PREFIX...": the macros whose names start with one of them
/// into `allowed`; with no KEY, all of them but the opponent vocabulary's
/// (M_PIVOT_FIRST on: pivots, dash and jump-cancelled grabs, the dash
/// dance, crouch, platform drop, wavelands, short hops drifting out), which
/// come in when a prefix names them. A search with no moves= or then= keeps the action set it
/// had (22 more moves on the ground would take half again as long to rank
/// at every branch point, and leave a budgeted search its depth no more).
static void parse_moves(const char* line, const char* key,
                        unsigned char* allowed)
{
    const char* m = NULL;
    size_t n = strlen(key);
    for (const char* p = strstr(line, key); p != NULL;
         p = strstr(p + 1, key))
    {
        if ((p == line || p[-1] == ' ') && p[n] == '=') {
            m = p + n + 1;
            break;
        }
    }
    memset(allowed, m == NULL, M_COUNT);
    if (m == NULL) {
        memset(allowed + M_PIVOT_FIRST, 0, M_COUNT - M_PIVOT_FIRST);
    } else {
        char list[512];
        sscanf(m, "%511s", list);
        for (char* tok = strtok(list, ","); tok != NULL;
             tok = strtok(NULL, ","))
        {
            for (int i = 0; i < M_COUNT; i++) {
                if (strncmp(macro_names[i], tok, strlen(tok)) == 0) {
                    allowed[i] = 1;
                }
            }
        }
    }
}

/// "search ..." read at a frame boundary (control.c). NULL when the
/// search is under way: the command loop lets the frame go; the reply
/// comes when it is over and undone. Else why not.
const char* host_engine_begin(const char* line)
{
    int used = 0;
    Fighter *a, *t;
    if (eng.active || host_ahead_active()) {
        return "a search or lookahead is already running";
    }
    if (host_net_active()) {
        return "not during a netplay session";
    }
    if (macro_names[0][0] == 0) {
        name_macros();
    }
    if (sscanf(line, "%d %d %d %ld %d%n", &eng.port, &eng.target,
               &eng.horizon, &eng.budget, &eng.depth_max, &used) < 5 ||
        eng.port < 0 || eng.port > 3 || eng.target < 0 || eng.target > 3)
    {
        return "search PORT TARGET HORIZON BUDGET DEPTH [KEY=VALUE ...]";
    }
    line += used;
    if (eng.horizon > HORIZON_MAX) {
        eng.horizon = HORIZON_MAX;
    }
    if (eng.depth_max > DEPTH_MAX) {
        eng.depth_max = DEPTH_MAX;
    }
    eng.w.dmg = parse_weight(line, "dmg", 1.0F);
    eng.w.taken = parse_weight(line, "taken", 1.2F);
    eng.w.ko = parse_weight(line, "ko", 1000.0F);
    eng.w.pos = parse_weight(line, "pos", 0.05F);
    eng.w.adv = parse_weight(line, "adv", 0.5F);
    eng.w.contact = parse_weight(line, "contact", 0.0F);
    eng.w.shield = parse_weight(line, "shield", 0.0F);
    eng.w.hit = parse_weight(line, "hit", 0.0F);
    eng.w.close = parse_weight(line, "close", 0.0F);
    eng.w.dist = parse_weight(line, "dist", 0.0F);
    /* holding the target: what a grab is worth before its throw */
    eng.w.held = parse_weight(line, "held", 20.0F);
    eng.lcancel = (int) parse_weight(line, "lcancel", 1.0F);
    /* "split=2": the best line from each pair of first moves */
    eng.split = (int) parse_weight(line, "split", 1.0F);
    if (eng.split < 1) {
        eng.split = 1;
    }
    if (eng.split > DEPTH_MAX) {
        eng.split = DEPTH_MAX;
    }
    /* "ms=N": stop after N milliseconds, with what has been found */
    eng.ms_limit = parse_weight(line, "ms", 0.0F);
    eng.out_of_time = 0;
    /* "moves=dash_,sh_,wait": the first moves allowed, by name prefix;
       "then=...": the moves after them */
    parse_moves(line, "moves", eng.root_allowed);
    parse_moves(line, "then", eng.then_allowed);
    /* the timing scan: "scan=STEP hold=in,none stop=1" */
    eng.scan_step = (int) parse_weight(line, "scan", 0.0F);
    eng.stop_contact = (int) parse_weight(line, "stop", 0.0F);
    eng.eval = (int) parse_weight(line, "eval", 0.0F);
    eng.scan_first = strstr(line, "moves=") != NULL;
    eng.near = parse_weight(line, "near", 0.0F);
    eng.from = (int) parse_weight(line, "from", 0.0F);
    eng.trial = (int) parse_weight(line, "trial", 0.0F);
    eng.enough = (int) parse_weight(line, "enough", 0.0F);
    eng.sure = (int) parse_weight(line, "sure", 0.0F);
    eng.sure_found = 0;
    eng.norun = (int) parse_weight(line, "norun", 0.0F);
    eng.fresh = (int) parse_weight(line, "fresh", 0.0F);
    /* "front=4": a line only if PORT stays on its side of the target
       until its move is over and a frame-4 answer out of the shield hits
       (front_ok) */
    eng.front = (int) parse_weight(line, "front", 0.0F);
    eng.crossed = 0;
    eng.front_side = 0.0F;
    eng.nwant = 0;
    {
        const char* w = strstr(line, " want=");
        if (w != NULL) {
            const char* p = w + 6;
            int v, used = 0;
            while (eng.nwant < 16 && sscanf(p, "%d%n", &v, &used) == 1) {
                eng.want[eng.nwant++] = v;
                p += used;
                if (*p != ',') {
                    break;
                }
                p++;
            }
        }
    }
    eng.connected = 0;
    eng.reply = -1;
    eng.oracle = 0;
    eng.nslack = 0;
    {
        const char* w = strstr(line, " slack=");
        const char* p = w != NULL ? w + 7 : "1";
        float sum = 0.0F, v;
        int len = 0;
        while (eng.nslack < SLACK_MAX && sscanf(p, "%f%n", &v, &len) == 1) {
            v = v > 0.0F ? v : 0.0F;
            eng.slack[eng.nslack++] = v;
            sum += v;
            p += len;
            if (*p != ',') {
                break;
            }
            p++;
        }
        if (!(sum > 0.0F)) {
            return "slack=W,W,...: how likely a reply 0, 1, ... frames late "
                   "is";
        }
        for (int i = 0; i < eng.nslack; i++) {
            eng.slack[i] /= sum;
        }
    }
    eng.tree = (int) parse_weight(line, "tree", 0.0F);
    eng.free = (int) parse_weight(line, "free", 0.0F);
    if (eng.tree > TREE_LINES) {
        eng.tree = TREE_LINES;
    }
    if (eng.tree > 0 && (eng.scan_step <= 0 || eng.nplayer <= 0 ||
                         eng.free < 1 || eng.free + TREE_AFTER > HORIZON_MAX))
    {
        return "tree= needs scan=, the target's inputs (engine player) and "
               "free=, the frame it can act on";
    }
    tree_found.n = 0;
    eng.game = (int) parse_weight(line, "game", 0.0F);
    if (eng.game) {
        if (eng.npreroll > 0 || eng.scan_step > 0 || eng.eval) {
            return "game=1: no preroll, scan= or eval=";
        }
        eng.stop_contact = 0;
        if (eng.horizon > HORIZON_MAX - GAME_SPAN - 1) {
            eng.horizon = HORIZON_MAX - GAME_SPAN - 1;
        }
        eng.game_react = (int) parse_weight(line, "react", 18.0F);
        eng.game_width = (int) parse_weight(line, "width", 6.0F);
        eng.game_core = strstr(line, " moves=") == NULL;
        if (eng.game_react < 1) {
            eng.game_react = 1;
        }
        if (eng.game_width < 2 || eng.game_width > 12) {
            eng.game_width = eng.game_width < 2 ? 2 : 12;
        }
        /* (stocks beside damage, the two sides alike) */
        eng.w.ko = parse_weight(line, "ko", 100.0F);
        eng.w.taken = parse_weight(line, "taken", 1.0F);
        eng.w.held = parse_weight(line, "held", 8.0F);
        /* "home=0": no asking whether a side off the stage gets back */
        eng.game_home = parse_weight(line, "home", 1.0F) != 0.0F;
        {
            const char* why = game_parse(line);
            if (why != NULL) {
                return why;
            }
        }
    }
    eng.trial_end = 0;
    eng.hold_allowed = (1u << H_IN) | (1u << H_NONE);
    {
        const char* h = strstr(line, "hold=");
        if (h != NULL) {
            char list[256];
            eng.hold_allowed = 0;
            sscanf(h + 5, "%255s", list);
            for (char* tok = strtok(list, ","); tok != NULL;
                 tok = strtok(NULL, ","))
            {
                for (int i = 0; i < H_COUNT; i++) {
                    if (strcmp(HOLD_NAME[i], tok) == 0) {
                        eng.hold_allowed |= 1u << i;
                    }
                }
            }
        }
    }
    a = fighter_of(eng.port);
    t = fighter_of(eng.target);
    if (a == NULL || t == NULL) {
        return "no fighter there";
    }
    {
        /* (in a process restored from a snapshot it starts over) */
        const char* why = host_rb_start();
        if (why != NULL) {
            return why;
        }
    }
    if (eng.stack == NULL) {
        eng.stack = malloc(STACK_SIZE);
    }
    eng.nlines = 0;
    eng.trials = 0;
    eng.spent = 0;
    eng.finished = 0;
    eng.scene_end = 0;
    clock_gettime(CLOCK_MONOTONIC, &eng.t0);
    getcontext(&eng.co);
    eng.co.uc_stack.ss_sp = eng.stack;
    eng.co.uc_stack.ss_size = STACK_SIZE;
    eng.co.uc_link = &eng.game_co;
    makecontext(&eng.co, search_main, 0);
    eng.active = 1;
    swapcontext(&eng.game_co, &eng.co);
    /* the first frame's rest of the boundary comes as usual
       (host_frame_tick_rest) */
    eng.from_root = 0;
    if (eng.finished) {
        eng.active = 0; /* nothing was played; the reply is out */
    }
    return NULL;
}

/// Whether "search" left frames to play (so the command loop lets one go).
int host_engine_playing(void)
{
    return eng.active && !eng.finished;
}

/// A frame boundary while a search runs (lb_80019894). 1 when another
/// frame is to be played (its pads are set); 0 when the search is over:
/// the game is back where the command was read and the reply printed.
int host_engine_boundary(void)
{
    /* the game's timeline, as host_frame_tick runs it, without what
       happens in real time */
    host.int_enabled = 1;
    host_deliver();
    host.frame++;
    host_advance(HOST_TICKS_PER_FRAME);
    host_match_install();
    host_anchor_frame();
    host_rng_frame();
    swapcontext(&eng.game_co, &eng.co);
    if (eng.finished) {
        eng.active = 0;
        return 0;
    }
    if (eng.from_root) {
        /* back at the root, which is part-way through its boundary: the
           rest of it comes first, as it did the first time */
        eng.from_root = 0;
        host_anchor_frame();
        host_rng_frame();
    }
    return 1;
}

/// "engine player N BUTTONS LX LY CX CY L R ...": the target's inputs for
/// the next searches, frame by frame from the root ("engine player" alone:
/// it holds its pad). "engine preroll ...": PORT's inputs for the next
/// search's first frames, before it branches (the move it is still
/// playing); lines then start where they end.
const char* host_engine_command(const char* line)
{
    char what[16] = "";
    int used = 0;
    sscanf(line, "%15s%n", what, &used);
    line += used;
    if (strcmp(what, "player") == 0 || strcmp(what, "preroll") == 0) {
        int pre = what[1] == 'r';
        HostPad* out = pre ? eng.preroll : eng.player;
        int* count = pre ? &eng.npreroll : &eng.nplayer;
        *count = 0;
        for (;;) {
            int n = 0, lx, ly, cx, cy, lt, rt;
            unsigned buttons;
            if (sscanf(line, "%d %x %d %d %d %d %d %d%n", &n, &buttons, &lx,
                       &ly, &cx, &cy, &lt, &rt, &used) < 8)
            {
                break;
            }
            line += used;
            for (int i = 0; i < n && *count < PLAYER_MAX; i++) {
                HostPad* p = &out[(*count)++];
                p->buttons = (uint16_t) buttons;
                p->lx = (int8_t) lx;
                p->ly = (int8_t) ly;
                p->cx = (int8_t) cx;
                p->cy = (int8_t) cy;
                p->lt = (uint8_t) lt;
                p->rt = (uint8_t) rt;
                p->connected = 1;
            }
        }
        return NULL;
    }
    if (strcmp(what, "fork") == 0) {
        return engine_fork(line);
    }
#ifdef _WIN32
    if (strcmp(what, "fork-state") == 0) {
        return engine_fork_state();
    }
    if (strcmp(what, "fork-load") == 0) {
        return engine_fork_load(line);
    }
    if (strcmp(what, "fork-release") == 0) {
        return engine_fork_release(line);
    }
#endif
    if (strcmp(what, "solve") == 0) {
        /* "engine solve ROWS COLS U...": a matrix game, row by row:
           "@ ok VALUE GAP ROW,... COLUMN,..." (the two mixes) */
        static float u[HOST_NASH_MAX * HOST_NASH_MAX];
        float p[HOST_NASH_MAX], q[HOST_NASH_MAX], gap, value;
        int rows = 0, cols = 0;
        if (sscanf(line, "%d %d%n", &rows, &cols, &used) < 2 || rows < 1 ||
            cols < 1 || rows > HOST_NASH_MAX || cols > HOST_NASH_MAX)
        {
            return "engine solve ROWS COLS U... (32 of each at most)";
        }
        for (int i = 0; i < rows * cols; i++) {
            line += used;
            if (sscanf(line, "%f%n", &u[i], &used) < 1 || !isfinite(u[i])) {
                return "engine solve: too few numbers";
            }
        }
        value = host_nash(u, rows, cols, 4000, 0.002F, p, q, &gap);
        printf("@ ok %.5f %.5f ", value, gap);
        for (int i = 0; i < rows; i++) {
            printf("%s%.5f", i ? "," : "", p[i]);
        }
        for (int i = 0; i < cols; i++) {
            printf("%s%.5f", i ? "," : " ", q[i]);
        }
        printf("\n");
        return "";
    }
    if (strcmp(what, "solve-worlds") == 0) {
        /* "engine solve-worlds ROWS WORLDS COLS... U...": host_nash_worlds,
           the reply as solve's */
        static float u[HOST_NASH_MAX * HOST_NASH_MAX];
        float p[HOST_NASH_MAX], q[HOST_NASH_MAX], gap, value;
        int cols[WORLDS_MAX], rows = 0, worlds = 0, all = 0;
        if (sscanf(line, "%d %d%n", &rows, &worlds, &used) < 2 || rows < 1 ||
            rows > HOST_NASH_MAX || worlds < 1 || worlds > WORLDS_MAX)
        {
            return "engine solve-worlds ROWS WORLDS COLS... U...";
        }
        for (int w = 0; w < worlds; w++) {
            line += used;
            if (sscanf(line, "%d%n", &cols[w], &used) < 1 || cols[w] < 1 ||
                cols[w] > HOST_NASH_MAX - all)
            {
                return "engine solve-worlds: 32 columns at most in all";
            }
            all += cols[w];
        }
        for (int i = 0; i < rows * all; i++) {
            line += used;
            if (sscanf(line, "%f%n", &u[i], &used) < 1 || !isfinite(u[i])) {
                return "engine solve-worlds: too few numbers";
            }
        }
        value = host_nash_worlds(u, rows, worlds, cols, 2000, 0.01F, p, q,
                                 &gap);
        printf("@ ok %.5f %.5f ", value, gap);
        for (int i = 0; i < rows; i++) {
            printf("%s%.5f", i ? "," : "", p[i]);
        }
        for (int i = 0; i < all; i++) {
            printf("%s%.5f", i ? "," : " ", q[i]);
        }
        printf("\n");
        return "";
    }
    if (strcmp(what, "macros") == 0) {
        if (macro_names[0][0] == 0) {
            name_macros();
        }
        printf("@ ok");
        for (int i = 0; i < M_COUNT; i++) {
            printf(" %s", macro_names[i]);
        }
        printf("\n");
        return "";
    }
    return "engine player ... | engine preroll ... | engine macros | "
           "engine solve ROWS COLS U... | engine fork IN OUT";
}
