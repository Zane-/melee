/** @file
 * The general search tree: both fighters choose, from any position, more
 * than one exchange ahead. Part of engine.c (included there: it works on
 * the search's own state).
 *
 * "search PORT TARGET HORIZON BUDGET DEPTH game=1 [react=N width=N ...]".
 * At a node each side that can act within `react` frames has the macros its
 * fighter's state allows (moves_for: on the ground, in the air, in shield,
 * holding a grab, on the ledge, lying down...), each begun on its own first
 * free frame; a side that cannot goes on with what it does. Neither sees
 * the other's choice, so the outcomes are a matrix game (nash.c).
 *
 * - A candidate is a macro played once, the other side finishing what it is
 *   doing: its pads are kept, and played as they are against the other's.
 *   `width` of a side's candidates are in the game at first, the best of
 *   each kind (KIND_*: to defend, to retreat, to strike...), since what a
 *   move does against a fighter that does nothing says little of a shield;
 *   those left out come in, one by one, until none beats the other side's
 *   mix (game_settle).
 * - An exchange ends when a side can act again, but not before `react`
 *   frames unless something has connected: until then neither could have
 *   seen what the other chose, so neither may answer it. A fighter that has
 *   been hit, or hit something, drops the rest of its pads.
 * - The cells the two mixes meet in most are then searched deeper, one at a
 *   time, the game solved again after each: so there is always an answer,
 *   and time and budget go where both would play.
 *
 * Values are PORT's side's; TARGET wants them small. A leaf is scored by
 * damage, stocks, place, hitstun and the lag each has left.
 *
 * The reply, after "@ ok" (its lines none): "@ game VALUE GAP OPEN0 OPEN1
 * NODES DEEPEST MS" (GAP: how far the mixes are from the solution of the
 * matrix; OPEN: what each side could still gain by a move left out of it,
 * -1 if there was no time to ask them all), for each side's candidates in
 * the game "@ choice SIDE SHARE NAME FRAMES PADS" (SIDE 0 PORT,
 * 1 TARGET), the matrix row by row "@ row VALUE,...", each followed by
 * "@ cells FRAMES:HURT0:HURT1,..." (that row's exchanges: how long, the
 * damage each side has taken by its end), and "@ end". Or one part of it,
 * for a search spread over copies of the game (ASK_*, below).
 */

#define GAME_DEPTH 4  /* exchanges at most */
#define GAME_POOL 48  /* candidates of a side at a node */
#define GAME_MAX 28   /* of them in the matrix (HOST_NASH_MAX at most) */
#define GAME_ROUNDS 24 /* times a side is asked for something better */
#define GAME_SPAN 120 /* frames of an exchange at most */
#define GAME_LEFT 500 /* a node deeper needs this many frames of budget */
#define GAME_DOWN 24.0F /* lying down is worth this many frames of lag */
#define GAME_BOUNCE 26.0F /* a missed tech's bounce, before that */
#define GAME_FALL 20.0F /* a floor this close below is about to be hit */
#define GAME_HOME 150 /* frames a way back to the stage may take */
#define GAME_LOST (-120.0F) /* lower than this is not come back from */
#define GAME_LOW (-35.0F)  /* drifting in, up B is kept until here */
#define GAME_NEAR 25.0F    /* past the ledge by less: a jump is enough */
#define MS_CLIFF_CATCH 252
#define GAME_SEEN 0.02F /* a cell played less often is not searched deeper */

enum { KIND_DEFEND, KIND_STRIKE, KIND_GRAB, KIND_RETREAT, KIND_APPROACH,
       KIND_WAIT, KIND_COUNT };

typedef struct Candidate {
    int move; /* a macro, or -1: goes on with what it does */
    int len;  /* frames from the node to where it can act again */
    float solo;
    HostPad pads[GAME_SPAN];
} Candidate;

typedef struct GameNode {
    int at, t0;
    /* as it was entered: what each side is still doing */
    HostPad plan[2][GAME_SPAN];
    int left[2];
    HostPad idle[2];
    Candidate c[2][GAME_POOL];
    int n[2];
    int in[2][GAME_MAX], ni[2]; /* the candidates in the matrix */
    /* every pair of candidates played so far, in the matrix or not: what it
       came to (searched deeper: what that came to), its frames (0: not
       played), damage since the root to each side */
    float u[GAME_POOL][GAME_POOL];
    unsigned char settled[GAME_POOL][GAME_POOL]; /* over, or searched deeper */
    short ends[GAME_POOL][GAME_POOL];
    float hurt[2][GAME_POOL][GAME_POOL];
    float p[HOST_NASH_MAX], q[HOST_NASH_MAX];
    float value, gap, still; /* still: as it was entered */
    float open[2]; /* what each side's best answer to the mixes gains */
} GameNode;

static GameNode game_nodes[GAME_DEPTH];
static int game_count, game_deepest;
static float game_pct[2];
static int game_stocks[2];

/// Side `s` is the one the search's own functions play (PORT) from here.
static void take_side(int s)
{
    GameSide *was = &game_side[game_cur], *now = &game_side[s];
    size_t n = (size_t) eng.t;
    int port = eng.port;
    if (s == game_cur) {
        return;
    }
    memcpy(was->path, eng.path, n * sizeof *was->path);
    memcpy(was->ia_state, eng.ia_state, (n + 1) * sizeof *was->ia_state);
    memcpy(was->ia_own, eng.ia_own, (n + 1) * sizeof *was->ia_own);
    memcpy(eng.path, now->path, n * sizeof *was->path);
    memcpy(eng.ia_state, now->ia_state, (n + 1) * sizeof *was->ia_state);
    memcpy(eng.ia_own, now->ia_own, (n + 1) * sizeof *was->ia_own);
    eng.port = eng.target;
    eng.target = port;
    game_cur = s;
    eng.last = eng.t > 0 ? eng.path[eng.t - 1] : now->root;
}

static void game_back(int at, int t)
{
    back_to(at, t);
    if (t == 0) {
        eng.last = game_side[game_cur].root;
    }
}

static Fighter* side_fighter(int s)
{
    return fighter_of(s == game_cur ? eng.port : eng.target);
}

static int side_stuck(int s)
{
    Fighter* fp = side_fighter(s);
    return fp == NULL ||
           stuck_own(fp, s == game_cur ? eng.ia_own[eng.t]
                                       : game_side[s].ia_own[eng.t]);
}

/// Hit and falling onto a floor it will reach before long, with nothing
/// planned: a missed tech.
static int game_falls(Fighter* fp)
{
    int m = (int) fp->motion_id;
    return airborne(fp) && fp->self_vel.y + fp->x8c_kb_vel.y < 0.0F &&
           (m == MS_DAMAGE_FALL ||
            (m >= MS_DAMAGE_FIRST && m <= MS_DAMAGE_LAST)) &&
           floor_below(fp, GAME_FALL) >= 0.0F;
}

/// Half the stage. (stage_half takes a ledge on floor line 0 for none, and
/// Final Destination's is: it says 60 there, not 85.6, and everything past
/// 60 counts as off the stage. The other searches are still scored so.)
static float game_half(void)
{
    float x = 0.0F, y = 0.0F;
    if (host_left_ledge(&x, &y) >= 0 && fabsf(x) > 1.0F) {
        return fabsf(x);
    }
    return 60.0F;
}

/// Where a fighter stands: place_of, but on the stage with the other past
/// the ledge, that ledge is the place to be and not the centre.
static float game_place(Fighter* fp, Fighter* other, float half)
{
    float x = fp->cur_pos.x, edge;
    if (other == NULL || fabsf(x) > half ||
        fabsf(other->cur_pos.x) <= half ||
        (int) fp->motion_id <= MS_DEAD_LAST)
    {
        return place_of(fp, half);
    }
    edge = other->cur_pos.x > 0.0F ? half : -half;
    return 200.0F * (1.0F - fabsf(x - edge) / (2.0F * half)) -
           4.0F * hitstun_of(fp);
}

/// The position now, from side 0's view.
static float game_value(void)
{
    float v[2], half = game_half(), dist = 0.0F, lag[2], reach;
    Fighter* f[2];
    for (int s = 0; s < 2; s++) {
        int port = s == game_cur ? eng.port : eng.target;
        int lost = game_stocks[s] - Player_GetStocks(port);
        f[s] = fighter_of(port);
        v[s] = 0.0F;
        lag[s] = 0.0F;
        if (f[s] == NULL || (int) f[s]->motion_id <= MS_DEAD_LAST) {
            lost = lost > 0 ? lost : 1;
        }
        if (lost > 0) {
            v[s] = -eng.w.ko;
            continue;
        }
        v[s] = -(s == 0 ? eng.w.taken : eng.w.dmg) *
                   (f[s]->dmg.x1830_percent - game_pct[s]) +
               eng.w.pos * game_place(f[s], fighter_of(s == game_cur
                                                           ? eng.target
                                                           : eng.port),
                                      half);
        if ((int) f[s]->motion_id >= MS_CAPTURE_FIRST &&
            (int) f[s]->motion_id <= MS_CAPTURE_LAST)
        {
            v[s] -= eng.w.held;
        }
        lag[s] = hitstun_of(f[s]);
        if ((int) f[s]->motion_id >= MS_DOWN_FIRST &&
            (int) f[s]->motion_id <= MS_DOWN_LAST)
        {
            lag[s] = GAME_DOWN; /* (whatever it does next is that slow) */
            if ((int) f[s]->motion_id == MS_DOWN_BOUND_U ||
                (int) f[s]->motion_id == MS_DOWN_BOUND_D)
            {
                lag[s] += GAME_BOUNCE;
            }
        } else if (game_side[s].end <= eng.t && game_falls(f[s])) {
            lag[s] += GAME_BOUNCE + GAME_DOWN; /* about to lie there */
        }
        if ((float) (game_side[s].end - eng.t) > lag[s]) {
            lag[s] = (float) (game_side[s].end - eng.t);
        }
    }
    if (f[0] != NULL && f[1] != NULL) {
        dist = fabsf(f[0]->cur_pos.x - f[1]->cur_pos.x) +
               fabsf(f[0]->cur_pos.y - f[1]->cur_pos.y);
    }
    /* (lag costs what the other is near enough to do about it) */
    reach = 1.0F - dist / 100.0F;
    reach = reach > 0.0F ? reach : 0.0F;
    return v[0] - v[1] + eng.w.adv * reach * (lag[1] - lag[0]);
}

static int game_way; /* frames the last game_returns looked at */

/// The stick from a fighter to the ledge on its side: what a Firefox or a
/// vanish is aimed by.
static HostPad game_aim(const Fighter* fp, float half, int buttons)
{
    float dx = (fp->cur_pos.x > 0.0F ? half : -half) - fp->cur_pos.x;
    float dy = 6.0F - fp->cur_pos.y;
    float d = sqrtf(dx * dx + dy * dy);
    d = d > 1.0F ? d : 1.0F;
    return pad_of(buttons, (int) (120.0F * dx / d), (int) (120.0F * dy / d),
                  0, 0, 0);
}

/// One plain way home for side `s`: the rest of its own pads, then the
/// stick at the stage, a jump whenever it falls below the stage's height,
/// and once there is none left up B, as soon as it falls (`late` 0) or
/// first drifting in until it is low. 1: over the stage or on the ledge.
static int game_way_home(int s, float half, int late)
{
    int t0 = eng.t, up = -1, press = -99, end = game_side[s].end;
    while (eng.t - t0 < GAME_HOME) {
        Fighter* fp = side_fighter(s);
        int m = fp != NULL ? (int) fp->motion_id : 0;
        HostPad pad;
        if (fp == NULL || m <= MS_DEAD_LAST || fp->cur_pos.y < GAME_LOST) {
            return 0;
        }
        if (m == MS_CLIFF_CATCH || m == MS_CLIFF_WAIT ||
            (fabsf(fp->cur_pos.x) <= half && fp->cur_pos.y > -1.0F))
        {
            return 1;
        }
        if (eng.t >= end && !side_stuck(s) && fp->co_attrs.max_jumps > 2 &&
            fp->x1968_jumpsUsed < fp->co_attrs.max_jumps &&
            fp->cur_pos.y > -70.0F)
        {
            return 1; /* Jigglypuff, Kirby: free, with a jump left */
        }
        pad = pad_of(0, fp->cur_pos.x > 0.0F ? -127 : 127, 0, 0, 0, 0);
        if (fp->cur_pos.y < -20.0F && fabsf(fp->cur_pos.x) < half + 6.0F) {
            pad.lx = (int8_t) -pad.lx; /* not in under the stage */
        }
        if (eng.t < end) {
            pad = game_side[s].plan[eng.t];
        } else if (up >= 0 && eng.t - up < 60) {
            pad = game_aim(fp, half, 0);
            if (eng.t - up < 2) {
                pad = pad_of(B_B, pad.lx > 0 ? 40 : -40, 120, 0, 0, 0);
            }
        } else if (!side_stuck(s) && eng.t - press > 5 &&
                   fp->self_vel.y <= 0.0F)
        {
            if (fp->x1968_jumpsUsed < fp->co_attrs.max_jumps) {
                if (fp->cur_pos.y < 5.0F) {
                    press = eng.t;
                }
            } else if (up < 0 && fp->kind != Ft_Kind_Purin &&
                       (!late || fp->cur_pos.y < GAME_LOW))
            {
                up = eng.t;
                pad = pad_of(B_B, pad.lx > 0 ? 40 : -40, 120, 0, 0, 0);
            }
        }
        if (eng.t - press < 2) {
            pad.buttons |= B_X;
        }
        if (!play(pad)) {
            return 0;
        }
    }
    return 0;
}

/* Answers of game_returns, by where and how the fighter was: the pairs of
   one search end in the same few places off the stage, and playing one home
   costs as much as 100 frames. Kept from one part of a search to the next
   (the same position has the same answer), not from one whole search to
   the next. */
#define GAME_KNOWN 512
static struct GameKnown {
    int is[9];
    int back;
} game_known[GAME_KNOWN];

static struct GameKnown* game_known_at(int s, const Fighter* fp)
{
    float speed[2] = { fp->self_vel.x + fp->x8c_kb_vel.x,
                       fp->self_vel.y + fp->x8c_kb_vel.y };
    int left = game_side[s].end - eng.t;
    int is[9] = { (int) fp->kind + 1,
                  (int) fp->motion_id,
                  (int) floorf(fp->cur_pos.x / 4.0F),
                  (int) floorf(fp->cur_pos.y / 4.0F),
                  (int) floorf(speed[0] * 2.0F),
                  (int) floorf(speed[1] * 2.0F),
                  fp->x1968_jumpsUsed,
                  (int) (hitstun_of((Fighter*) fp) / 4.0F),
                  left > 0 ? left / 4 + 1 : 0 };
    unsigned h = 0;
    struct GameKnown* k;
    for (int i = 0; i < 9; i++) {
        h = h * 1000003u + (unsigned) is[i];
    }
    k = &game_known[(h ^ h >> 15) % GAME_KNOWN];
    if (memcmp(k->is, is, sizeof is) != 0) {
        memcpy(k->is, is, sizeof is);
        k->back = -1;
    }
    return k;
}

/// Side `s` is off the stage: does it get back, the other doing nothing?
/// A plain way home or two (game_way_home), played and undone. Without
/// this a move that ends past the ledge was worth its damage, and the fall
/// after it nothing: a fighter that plays by the search jumped off after
/// the other and died.
static int game_returns(int s)
{
    /* (deep in a line the search's own horizon is nearer than the ledge) */
    int horizon = eng.horizon;
    int t0 = eng.t, was = game_cur, at, back = 0;
    int end[2] = { game_side[0].end, game_side[1].end };
    HostPad idle[2] = { game_side[0].idle, game_side[1].idle };
    long spent = eng.spent;
    float half = game_half();
    Fighter* fp = side_fighter(s);
    struct GameKnown* known;
    game_way = 0;
    if (fp != NULL && end[s] <= eng.t && !side_stuck(s) &&
        fp->x1968_jumpsUsed < fp->co_attrs.max_jumps &&
        fabsf(fp->cur_pos.x) < half + GAME_NEAR && fp->cur_pos.y > -15.0F &&
        fp->self_vel.y > -3.0F)
    {
        return 1; /* free, by the ledge and with its jump: everyone does */
    }
    if (fp == NULL) {
        return 0;
    }
    known = game_known_at(s, fp);
    if (known->back >= 0) {
        return known->back;
    }
    mark();
    at = eng.marks;
    eng.horizon = HORIZON_MAX;
    take_side(s);
    game_side[!s].end = eng.t;
    game_side[!s].idle = neutral();
    for (int late = 0; late < 2 && !back; late++) {
        back = game_way_home(s, half, late);
        game_way += eng.t - t0;
        game_back(at, t0);
    }
    eng.horizon = horizon;
    take_side(was);
    for (int k = 0; k < 2; k++) {
        game_side[k].end = end[k];
        game_side[k].idle = idle[k];
    }
    eng.spent = spent;
    known->back = back;
    return back;
}

/// game_value, a side off the stage that does not get back being as good
/// as dead.
static float game_worth(void)
{
    float v = game_value(), half = game_half();
    if (!eng.game_home) {
        return v;
    }
    for (int s = 0; s < 2; s++) {
        Fighter* fp = side_fighter(s);
        if (fp == NULL || (int) fp->motion_id <= MS_DEAD_LAST ||
            !airborne(fp) ||
            (fabsf(fp->cur_pos.x) <= half && fp->cur_pos.y > -5.0F))
        {
            continue; /* (below that it has fallen under the stage) */
        }
        if (!game_returns(s)) {
            v += s == 0 ? -eng.w.ko : eng.w.ko;
        }
    }
    return v;
}

static int game_over_here(void)
{
    for (int s = 0; s < 2; s++) {
        Fighter* fp = side_fighter(s);
        if (fp == NULL || (int) fp->motion_id <= MS_DEAD_LAST) {
            return 1;
        }
    }
    return eng.scene_end || eng.t >= eng.horizon;
}

static int kind_of_move(int m)
{
    if ((m >= M_JAB && m <= M_DSMASH) || m == M_DASH_ATTACK ||
        (m >= M_DOWN_B && m <= M_UP_B) ||
        (m >= M_SH_FIRST && m <= M_AIR_LAST) ||
        m == M_OOS_USMASH || m == M_OOS_DOWN_B || m == M_OOS_UP_B ||
        m == M_GETUP_ATTACK || m == M_LEDGE_ATTACK || m == M_JC_USMASH ||
        (m >= M_SH_OUT_FIRST && m <= M_SH_OUT_LAST) || m == M_RUN_ATTACK ||
        (m >= M_PIVOT_FIRST && m <= M_PIVOT_LAST) ||
        (m >= M_THROW_F && m <= M_THROW_D))
    {
        return KIND_STRIKE;
    }
    switch (m) {
    case M_GRAB:
    case M_OOS_GRAB:
    case M_DASH_GRAB:
    case M_JC_GRAB:
    case M_BOOST_GRAB:
        return KIND_GRAB;
    case M_SHIELD:
    case M_SHIELD_HOLD:
    case M_SPOTDODGE:
    case M_CROUCH:
    case M_TECH:
    case M_GETUP:
    case M_LEDGE_GETUP:
        return KIND_DEFEND;
    case M_WALK_OUT:
    case M_DASH_OUT:
    case M_WD_OUT:
    case M_HOP_OUT:
    case M_HOP:
    case M_JUMP:
    case M_JUMP_OUT:
    case M_DRIFT_OUT:
    case M_DJ_OUT:
    case M_OOS_JUMP:
    case M_ROLL_OUT:
    case M_TECH_OUT:
    case M_GETUP_OUT:
    case M_LEDGE_JUMP:
    case M_LEDGE_DROP:
    case M_UP_B_OUT:
    case M_AIRDODGE_OUT:
    case M_AIRDODGE_UP:
    case M_WAVELAND_OUT:
        return KIND_RETREAT;
    case M_WAIT:
    case -1:
        return KIND_WAIT;
    default:
        return KIND_APPROACH;
    }
}

/// With no moves= given, not every macro of the ground is a candidate: the
/// ones much like another are left out (a trial of each is most of a
/// node's cost).
static int game_allows(int m)
{
    if (!eng.game_core) {
        return eng.root_allowed[m];
    }
    return !((m >= M_FH_FIRST && m <= M_FH_LAST) || m == M_HOP_IN ||
             m == M_WALK_OUT || m == M_HOP ||
             (m >= M_PIVOT_FIRST && m <= M_PIVOT_LAST) || m == M_JUMP ||
             m == M_DASH_GRAB || m == M_BOOST_GRAB || m == M_DASH_DANCE);
}

/// The moves tried past the first exchange, where they are standing or in
/// the air: one or two of a kind (trying every move there was most of a
/// search's time, to keep three). In any other state all of them.
static int game_deep(int m)
{
    static const short deep[] = {
        M_WAIT, M_SHIELD, M_JAB, M_USMASH, M_GRAB, M_DOWN_B, M_DASH_IN,
        M_DASH_OUT, M_JUMP_OUT, M_RUN_ATTACK, M_DASH_ATTACK, M_JC_GRAB,
        M_SH_FIRST, M_SH_FIRST + 8, /* nair and dair, drifting in */
        M_AIR_FIRST, M_AIR_FIRST + 6, M_AIR_FIRST + 9,
        M_AIR_FIRST + 12, /* nair, bair, uair and dair, drifting in */
        M_DRIFT_IN, M_DRIFT_OUT, M_DJ_IN, M_DJ_OUT, M_UP_B_IN,
        M_AIRDODGE_DOWN,
    };
    if (!eng.game_core || m >= M_COUNT ||
        (m >= M_OOS_GRAB && m <= M_LEDGE_DROP))
    {
        return 1;
    }
    for (int i = 0; i < (int) (sizeof deep / sizeof *deep); i++) {
        if (deep[i] == m) {
            return 1;
        }
    }
    return 0;
}

/// Side `s` at node `nd`, taken to the first frame it can choose on, that
/// frame marked (eng.marks): how many macros it may begin there (`moves`),
/// or 0 where it cannot before frame `limit`.
static int game_ready(GameNode* nd, int s, int limit, int* moves)
{
    GameSide* me = &game_side[s];
    int waited = 0;
    game_back(nd->at, nd->t0);
    take_side(s);
    for (int k = 0; k < 2; k++) {
        memcpy(game_side[k].plan + nd->t0, nd->plan[k],
               sizeof(HostPad) * (size_t) nd->left[k]);
        game_side[k].end = nd->t0 + nd->left[k];
        game_side[k].idle = nd->idle[k];
    }
    while (eng.t < me->end && eng.t < limit) {
        if (!play(me->plan[eng.t])) {
            break;
        }
    }
    while (eng.t >= me->end && !eng.scene_end) {
        int n;
        mark();
        if (waited++ > 0) {
            /* (one record for the wait, not one a frame: rollback keeps
               24, and a reaction can be longer) */
            host_rb_merge();
            eng.marks--;
        }
        n = moves_for(moves, eng.marks, eng.t);
        if (n > 1) {
            return n;
        }
        if (eng.t >= limit || !play(me->idle)) {
            break;
        }
    }
    return 0;
}

/// Macro `m` of side `s` tried alone from the frame it can choose on
/// (marked `at`, `t` frames from the root), into `c`.
static void game_try(GameNode* nd, int s, int m, int at, int t, Candidate* c)
{
    game_back(at, t);
    eng.exact = 2;
    eng.over = 0;
    run_macro(m);
    eng.exact = 0;
    eng.trials++;
    c->move = m;
    /* (over: the last frame is the next move's first) */
    c->len = eng.t - nd->t0 - eng.over;
    if (c->len > GAME_SPAN) {
        c->len = GAME_SPAN;
    }
    memcpy(c->pads, eng.path + nd->t0, sizeof(HostPad) * (size_t) c->len);
    game_side[s].end = eng.t;
    {
        float v = game_worth();
        c->solo = s == 0 ? v : -v;
    }
}

/// What side `s` may do at node `nd`: its macros, or the one candidate of
/// going on as it was.
static void game_gather(GameNode* nd, int s, int limit, int depth)
{
    int moves[M_COUNT], n = game_ready(nd, s, limit, moves);
    int at = eng.marks, t = eng.t;
    long spent = eng.spent;
    nd->n[s] = 0;
    for (int i = 0; i < n; i++) {
        int slot = nd->n[s];
        if (!game_allows(moves[i]) || (depth > 0 && !game_deep(moves[i]))) {
            continue;
        }
        if (slot >= GAME_POOL ||
            (slot > 0 &&
             (out_of_time() || eng.spent - spent > eng.budget / 4)))
        {
            break;
        }
        game_try(nd, s, moves[i], at, t, &nd->c[s][slot]);
        nd->n[s]++;
    }
    if (nd->n[s] == 0) {
        Candidate* c = &nd->c[s][0];
        c->move = -1;
        c->len = nd->left[s];
        c->solo = s == 0 ? nd->still : -nd->still;
        memcpy(c->pads, nd->plan[s], sizeof(HostPad) * (size_t) c->len);
        nd->n[s] = 1;
    }
}

/// The first candidates of side `s` in the game: the best of each kind,
/// then the best of the rest, `width` at most.
static void game_pick(GameNode* nd, int s, int width)
{
    int had[GAME_POOL] = { 0 };
    nd->ni[s] = 0;
    for (int k = 0; k <= KIND_COUNT && nd->ni[s] < width; k++) {
        for (;;) {
            int best = -1;
            for (int i = 0; i < nd->n[s]; i++) {
                if (!had[i] &&
                    (k == KIND_COUNT ||
                     kind_of_move(nd->c[s][i].move) == k) &&
                    (best < 0 || nd->c[s][i].solo > nd->c[s][best].solo))
                {
                    best = i;
                }
            }
            if (best < 0 || nd->ni[s] >= width) {
                break;
            }
            had[best] = 1;
            nd->in[s][nd->ni[s]++] = best;
            if (k < KIND_COUNT) {
                break; /* one of a kind first */
            }
        }
    }
}

/// Candidates `i` and `j` against each other from node `nd`, to where a
/// side may choose again: the position's value there; `*over`: nothing
/// comes after it. The game stands there, and `game_side` says what each
/// is still doing.
static float game_cell(GameNode* nd, int i, int j, int* over)
{
    const Candidate* c[2] = { &nd->c[0][i], &nd->c[1][j] };
    int dropped[2] = { 0, 0 }, met = 0, held[2];
    float pct[2];
    game_back(nd->at, nd->t0);
    take_side(0);
    for (int s = 0; s < 2; s++) {
        Fighter* fp = side_fighter(s);
        int m = fp != NULL ? (int) fp->motion_id : 0;
        memcpy(game_side[s].plan + nd->t0, c[s]->pads,
               sizeof(HostPad) * (size_t) c[s]->len);
        game_side[s].end = nd->t0 + c[s]->len;
        game_side[s].idle = c[s]->move < 0 ? nd->idle[s] : neutral();
        pct[s] = fp != NULL ? fp->dmg.x1830_percent : 0.0F;
        held[s] = m >= MS_CAPTURE_FIRST && m <= MS_CAPTURE_LAST;
    }
    while (eng.t - nd->t0 < GAME_SPAN) {
        int k = eng.t - nd->t0, ok;
        for (int s = 0; s < 2 && met; s++) {
            /* what it goes on with: nothing (a shield held on), an
               aerial's landing cancelled */
            Fighter* fp = side_fighter(s);
            int m = fp != NULL ? (int) fp->motion_id : 0;
            HostPad p = neutral();
            if (fp != NULL && in_shield(fp)) {
                p = pad_of(B_R, 0, 0, 0, 0, 255);
            } else if (fp != NULL && airborne(fp) && eng.lcancel &&
                       m >= MS_AIR_ATTACK_FIRST && m <= MS_AIR_ATTACK_LAST &&
                       k % 6 == 3)
            {
                p = pad_of(B_R, 0, 0, 0, 0, 255);
            }
            game_side[s].idle = p;
        }
        ok = play(eng.t < game_side[0].end ? game_side[0].plan[eng.t]
                                           : game_side[0].idle);
        k = eng.t - nd->t0;
        if (!ok || game_over_here()) {
            break;
        }
        for (int s = 0; s < 2 && !met; s++) {
            Fighter* fp = side_fighter(s);
            int m = (int) fp->motion_id;
            if (fp->dmg.x1830_percent > pct[s] ||
                (!held[s] && m >= MS_CAPTURE_FIRST && m <= MS_CAPTURE_LAST) ||
                (fp->dmg.x195c_hitlag_frames > 0 && in_shield(fp)))
            {
                met = 1;
            }
        }
        if (met && !dropped[0]) {
            /* (both stop: the one that hit is in hitlag its pads were not
               made for) */
            for (int s = 0; s < 2; s++) {
                dropped[s] = 1;
                game_side[s].end = eng.t;
            }
        }
        if (met || k >= eng.game_react) {
            int able = 0;
            for (int s = 0; s < 2; s++) {
                /* (a macro's pads end where the next may begin, a frame
                   before its fighter is seen able to act) */
                able |= (dropped[s] || eng.t >= game_side[s].end) &&
                        ((!dropped[s] && c[s]->move >= 0) || !side_stuck(s));
            }
            if (able) {
                break;
            }
        }
    }
    *over = game_over_here();
    for (int s = 0; s < 2; s++) {
        Fighter* fp = side_fighter(s);
        if (dropped[s]) {
            game_side[s].idle = fp != NULL && in_shield(fp)
                                    ? pad_of(B_R, 0, 0, 0, 0, 255)
                                    : neutral();
        }
    }
    return *over ? game_value() : game_worth();
}

static void game_solve(GameNode* nd)
{
    static float u[HOST_NASH_MAX * HOST_NASH_MAX];
    int rows = nd->ni[0], cols = nd->ni[1];
    float low = 1e9F, high = -1e9F;
    for (int i = 0; i < rows; i++) {
        for (int j = 0; j < cols; j++) {
            float v = nd->u[nd->in[0][i]][nd->in[1][j]];
            u[i * cols + j] = v;
            low = v < low ? v : low;
            high = v > high ? v : high;
        }
    }
    nd->value = host_nash(u, rows, cols, 2000, 0.005F * (high - low) + 1e-4F,
                          nd->p, nd->q, &nd->gap);
}

/// Out of what a node may spend?
static int game_spent(long start, long budget)
{
    return out_of_time() || eng.spent - start > budget;
}

/// Candidates `i` and `j` against each other, played unless they were
/// (`ends`): what it comes to; with no time for it, a guess.
static float game_pair(GameNode* nd, int i, int j, long start, long budget)
{
    int over;
    if (nd->ends[i][j] > 0) {
        return nd->u[i][j];
    }
    if (game_spent(start, budget)) {
        /* what each came to against a side that does nothing, halfway */
        nd->u[i][j] = 0.5F * (nd->c[0][i].solo - nd->c[1][j].solo);
        return nd->u[i][j];
    }
    nd->u[i][j] = game_cell(nd, i, j, &over);
    nd->settled[i][j] = (unsigned char) over;
    nd->ends[i][j] = (short) (eng.t > nd->t0 ? eng.t - nd->t0 : 1);
    for (int k = 0; k < 2; k++) {
        Fighter* fp = side_fighter(k);
        nd->hurt[k][i][j] =
            fp != NULL ? fp->dmg.x1830_percent - game_pct[k] : 0.0F;
    }
    return nd->u[i][j];
}

/// The candidate `x` of side `s` into the matrix.
static void game_enter(GameNode* nd, int s, int x, long start, long budget)
{
    nd->in[s][nd->ni[s]++] = x;
    for (int o = 0; o < nd->ni[!s]; o++) {
        int y = nd->in[!s][o];
        game_pair(nd, s == 0 ? x : y, s == 0 ? y : x, start, budget);
    }
}

/// The candidate of side `s` outside the matrix that does best against the
/// other's mix, or -1 where none does better than the game's value;
/// nd->open[s]: by how much (-1: not every one could be asked).
static int game_better(GameNode* nd, int s, long start, long budget)
{
    const float* mix = s == 0 ? nd->q : nd->p;
    float most = 0.25F + 0.01F * fabsf(nd->value);
    int best = -1;
    nd->open[s] = 0.0F;
    for (int x = 0; x < nd->n[s]; x++) {
        float gain = 0.0F, sum = 0.0F;
        int there = 0;
        for (int i = 0; i < nd->ni[s]; i++) {
            there |= nd->in[s][i] == x;
        }
        if (there) {
            continue;
        }
        for (int o = 0; o < nd->ni[!s]; o++) {
            int y = nd->in[!s][o];
            float v;
            if (mix[o] < 0.03F) {
                continue;
            }
            if (game_spent(start, budget)) {
                nd->open[s] = -1.0F;
                return best;
            }
            v = game_pair(nd, s == 0 ? x : y, s == 0 ? y : x, start, budget);
            gain += mix[o] * (s == 0 ? v : -v);
            sum += mix[o];
        }
        if (sum <= 0.0F) {
            continue;
        }
        gain = gain / sum - (s == 0 ? nd->value : -nd->value);
        if (gain > nd->open[s]) {
            nd->open[s] = gain;
        }
        if (gain > most) {
            most = gain;
            best = x;
        }
    }
    return best;
}

/// What was left out and beats the mixes comes in, a side at a time, until
/// nothing does: then the game is that of all the candidates, not only of
/// those that began in it (nd->open).
static void game_settle(GameNode* nd, long start, long budget)
{
    int still = 0;
    for (int k = 0; k < GAME_ROUNDS && still < 2; k++) {
        int s = k % 2, x = game_better(nd, s, start, budget);
        if (x < 0 || nd->ni[s] >= GAME_MAX) {
            still++;
            continue;
        }
        still = 0;
        game_enter(nd, s, x, start, budget);
        game_solve(nd);
    }
}

/// Node `nd` is the position here, marked `at`, `t0` frames from the root.
static void game_enter_node(GameNode* nd, int at, int t0)
{
    nd->at = at;
    nd->t0 = t0;
    nd->still = game_worth();
    for (int s = 0; s < 2; s++) {
        int left = game_side[s].end - t0;
        left = left < 0 ? 0 : left > GAME_SPAN ? GAME_SPAN : left;
        nd->left[s] = left;
        memcpy(nd->plan[s], game_side[s].plan + t0,
               sizeof(HostPad) * (size_t) left);
        nd->idle[s] = game_side[s].idle;
    }
}

/// The position here (marked `at`, `t0` frames from the root), `depth`
/// exchanges from it: its value to side 0, both playing their best.
static float game_node(int depth, int at, int t0, long budget)
{
    GameNode* nd = &game_nodes[depth];
    long start = eng.spent;
    int width = depth == 0 ? eng.game_width : (eng.game_width + 1) / 2;
    int rows;
    game_count++;
    if (depth + 1 > game_deepest) {
        game_deepest = depth + 1;
    }
    game_enter_node(nd, at, t0);
    for (int s = 0; s < 2; s++) {
        game_gather(nd, s, t0 + eng.game_react, depth);
    }
    if (nd->n[0] == 1 && nd->n[1] == 1 && nd->c[0][0].move < 0 &&
        nd->c[1][0].move < 0)
    {
        /* neither can do anything for now */
        nd->ni[0] = nd->ni[1] = 0;
        nd->value = nd->still;
        nd->gap = nd->open[0] = nd->open[1] = 0.0F;
        return nd->still;
    }
    memset(nd->ends, 0, sizeof nd->ends);
    memset(nd->settled, 1, sizeof nd->settled); /* (none played yet) */
    nd->open[0] = nd->open[1] = -1.0F;
    game_pick(nd, 1, width);
    game_pick(nd, 0, width);
    /* (the columns are there; the rows come in one by one) */
    rows = nd->ni[0];
    {
        int first[GAME_MAX];
        memcpy(first, nd->in[0], sizeof first);
        nd->ni[0] = 0;
        for (int i = 0; i < rows; i++) {
            game_enter(nd, 0, first[i], start, budget);
        }
    }
    game_solve(nd);
    if (depth == 0) {
        /* (deeper it would cost more than it tells) */
        game_settle(nd, start, eng.depth_max > 1 ? budget / 2 : budget);
    }
    while (depth + 1 < eng.depth_max && depth + 1 < GAME_DEPTH) {
        long left = budget - (eng.spent - start);
        float most = GAME_SEEN;
        int bi = -1, bj = -1, x, y, over;
        for (int i = 0; i < nd->ni[0]; i++) {
            for (int j = 0; j < nd->ni[1]; j++) {
                if (!nd->settled[nd->in[0][i]][nd->in[1][j]] &&
                    nd->p[i] * nd->q[j] > most)
                {
                    most = nd->p[i] * nd->q[j];
                    bi = i;
                    bj = j;
                }
            }
        }
        if (bi < 0 || left < GAME_LEFT || out_of_time()) {
            break;
        }
        x = nd->in[0][bi];
        y = nd->in[1][bj];
        nd->settled[x][y] = 1;
        game_cell(nd, x, y, &over);
        if (!over) {
            mark();
            nd->u[x][y] =
                game_node(depth + 1, eng.marks, eng.t,
                          (long) ((float) left * (0.25F + 0.5F * most)));
            game_solve(nd);
            if (depth == 0) {
                /* (what it came to can bring another move in) */
                game_settle(nd, start, budget);
            }
        }
    }
    return nd->value;
}

/* One part of the search, for whoever spreads it over copies of the game
   (tools/melee_engine/general.py), each at the same root: what the sides may
   do ("list=1"), one macro tried alone ("try=SIDE:MACRO", its number in
   "engine macros"), one pair of candidates played ("a=PADS b=PADS", "-":
   that side goes on as it is) and, DEPTH more than 1, searched on from.
   "back=SIDE": does that side get back to the stage from here (game_returns)?
   "@ back YES FRAMES". The other replies: "@ still VALUE" (the position as it is) and "@ can SIDE
   MACRO:KIND:NAME,..." for both (none: it goes on); "@ tried SOLO FRAMES
   PADS"; "@ pair VALUE OVER FRAMES HURT0 HURT1 NODES DEEPEST".

   And one that is no search ("go=1 a=PADS b=PADS"): both sides' pads
   played to the longer one's end and not undone, so that a forked copy
   stands at the frame a decision is for (tools/melee_engine/player.py).
   "@ went FRAMES STATE0 X0 Y0 PERCENT0 STATE1 ...". */
enum { ASK_ALL, ASK_LIST, ASK_TRY, ASK_PAIR, ASK_GO, ASK_BACK };
static struct {
    int what, side, move;
    int moves[2][M_COUNT], n[2];
    float value, hurt[2];
    int over, frames;
} game_ask;

/// "N:BUTTONS:LX:LY:CX:CY:L:R,..." (or "-") after `key` in `line`, into
/// `c`. 0: no such key, or not pads.
static int parse_pads(const char* line, const char* key, Candidate* c)
{
    const char* p = strstr(line, key);
    c->len = 0;
    c->move = M_WAIT; /* (any: its pads are what is played) */
    if (p == NULL) {
        return 0;
    }
    p += strlen(key);
    if (*p == '-') {
        c->move = -1;
        return 1;
    }
    for (;;) {
        int n = 0, lx, ly, cx, cy, lt, rt, used = 0;
        unsigned buttons;
        if (sscanf(p, "%d:%x:%d:%d:%d:%d:%d:%d%n", &n, &buttons, &lx, &ly,
                   &cx, &cy, &lt, &rt, &used) < 8)
        {
            return 0;
        }
        for (int i = 0; i < n && c->len < GAME_SPAN; i++) {
            HostPad* q = &c->pads[c->len++];
            *q = pad_of((int) buttons, lx, ly, cx, cy, rt);
            q->lt = (uint8_t) lt;
        }
        p += used;
        if (*p != ',') {
            return 1;
        }
        p++;
    }
}

/// What part "search ... game=1" asks for. NULL, or why not.
static const char* game_parse(const char* line)
{
    GameNode* nd = &game_nodes[0];
    const char* p = strstr(line, " try=");
    game_ask.what = ASK_ALL;
    if (parse_weight(line, "list", 0.0F) != 0.0F) {
        game_ask.what = ASK_LIST;
    } else if (p != NULL) {
        game_ask.what = ASK_TRY;
        if (sscanf(p + 5, "%d:%d", &game_ask.side, &game_ask.move) != 2 ||
            game_ask.side < 0 || game_ask.side > 1 || game_ask.move < 0 ||
            game_ask.move >= M_COUNT)
        {
            return "try=SIDE:MACRO";
        }
    } else if ((p = strstr(line, " back=")) != NULL) {
        game_ask.what = ASK_BACK;
        game_ask.side = p[6] == '1';
    } else if (strstr(line, " a=") != NULL) {
        game_ask.what = ASK_PAIR;
        if (!parse_pads(line, " a=", &nd->c[0][0]) ||
            !parse_pads(line, " b=", &nd->c[1][0]))
        {
            return "a=N:BUTTONS:LX:LY:CX:CY:L:R,... b=... (or -)";
        }
        if (parse_weight(line, "go", 0.0F) != 0.0F) {
            if (!host_engine_forked()) {
                return "go=1: only a forked copy may be played on";
            }
            game_ask.what = ASK_GO;
        }
    }
    return NULL;
}

static void game_part(void)
{
    GameNode* nd = &game_nodes[0];
    int moves[M_COUNT];
    game_enter_node(nd, 1, 0);
    if (game_ask.what == ASK_LIST) {
        for (int s = 0; s < 2; s++) {
            int n = game_ready(nd, s, eng.game_react, moves);
            game_ask.n[s] = 0;
            for (int i = 0; i < n; i++) {
                if (game_allows(moves[i])) {
                    game_ask.moves[s][game_ask.n[s]++] = moves[i];
                }
            }
        }
        game_ask.value = nd->still;
    } else if (game_ask.what == ASK_TRY) {
        Candidate* c = &nd->c[0][0];
        c->len = 0;
        c->solo = 0.0F;
        if (game_ready(nd, game_ask.side, eng.game_react, moves) > 0) {
            game_try(nd, game_ask.side, game_ask.move, eng.marks, eng.t, c);
        }
    } else if (game_ask.what == ASK_BACK) {
        game_ask.over = game_returns(game_ask.side);
        game_ask.frames = game_way;
    } else if (game_ask.what == ASK_GO) {
        int len = 0;
        take_side(0);
        for (int s = 0; s < 2; s++) {
            const Candidate* c = &nd->c[s][0];
            memcpy(game_side[s].plan, c->pads,
                   sizeof(HostPad) * (size_t) c->len);
            game_side[s].end = c->len;
            len = c->len > len ? c->len : len;
        }
        while (eng.t < len && play(eng.t < game_side[0].end
                                       ? game_side[0].plan[eng.t]
                                       : game_side[0].idle))
        {
        }
        game_ask.frames = eng.t;
    } else {
        for (int s = 0; s < 2; s++) {
            Candidate* c = &nd->c[s][0];
            if (c->move < 0) {
                c->len = nd->left[s];
                memcpy(c->pads, nd->plan[s],
                       sizeof(HostPad) * (size_t) c->len);
            }
        }
        game_ask.value = game_cell(nd, 0, 0, &game_ask.over);
        game_ask.frames = eng.t;
        for (int s = 0; s < 2; s++) {
            Fighter* fp = side_fighter(s);
            game_ask.hurt[s] =
                fp != NULL ? fp->dmg.x1830_percent - game_pct[s] : 0.0F;
        }
        if (!game_ask.over && eng.depth_max > 1) {
            mark();
            game_ask.value = game_node(1, eng.marks, eng.t, eng.budget);
        }
    }
}

static void print_part(void)
{
    static Line l;
    if (game_ask.what == ASK_LIST) {
        printf("@ still %.4f\n", game_ask.value);
        for (int s = 0; s < 2; s++) {
            printf("@ can %d ", s);
            for (int i = 0; i < game_ask.n[s]; i++) {
                int m = game_ask.moves[s][i];
                printf("%s%d:%d:%s", i ? "," : "", m, kind_of_move(m),
                       macro_names[m]);
            }
            printf("\n");
        }
    } else if (game_ask.what == ASK_TRY) {
        const Candidate* c = &game_nodes[0].c[0][0];
        printf("@ tried %.4f %d ", c->solo, c->len);
        l.len = c->len;
        memcpy(l.pads, c->pads, sizeof(HostPad) * (size_t) c->len);
        print_pads(&l);
    } else if (game_ask.what == ASK_BACK) {
        printf("@ back %d %d\n", game_ask.over, game_ask.frames);
    } else if (game_ask.what == ASK_GO) {
        printf("@ went %d", game_ask.frames);
        for (int s = 0; s < 2; s++) {
            Fighter* fp = side_fighter(s);
            printf(" %d %.4f %.4f %.4f",
                   fp != NULL ? (int) fp->motion_id : -1,
                   fp != NULL ? fp->cur_pos.x : 0.0F,
                   fp != NULL ? fp->cur_pos.y : 0.0F,
                   fp != NULL ? fp->dmg.x1830_percent : 0.0F);
        }
        printf("\n");
    } else {
        printf("@ pair %.4f %d %d %.2f %.2f %d %d\n", game_ask.value,
               game_ask.over, game_ask.frames, game_ask.hurt[0],
               game_ask.hurt[1], game_count, game_deepest);
    }
}

/// The search from the root (search_main).
static void game_main(void)
{
    int ports[2] = { eng.port, eng.target };
    game_cur = 0;
    game_count = 0;
    game_deepest = 0;
    for (int s = 0; s < 2; s++) {
        Fighter* fp = fighter_of(ports[s]);
        game_pct[s] = fp->dmg.x1830_percent;
        game_stocks[s] = Player_GetStocks(ports[s]);
        game_side[s].root = host.pads[ports[s]];
        game_side[s].idle = in_shield(fp) ? host.pads[ports[s]] : neutral();
        game_side[s].end = 0;
    }
    follow_fighter(fighter_of(eng.target), game_side[1].ia_state,
                   game_side[1].ia_own);
    eng.last = game_side[0].root;
    if (game_ask.what == ASK_ALL) {
        memset(game_known, 0, sizeof game_known);
        game_node(0, 1, 0, eng.budget);
    } else {
        game_part();
    }
    if (game_ask.what != ASK_GO) {
        game_back(1, 0);
    }
    take_side(0);
}

static void print_game(void)
{
    static Line l;
    struct timespec now;
    GameNode* nd = &game_nodes[0];
    if (game_ask.what != ASK_ALL) {
        print_part();
        return;
    }
    clock_gettime(CLOCK_MONOTONIC, &now);
    printf("@ game %.4f %.4f %.4f %.4f %d %d %.3f\n", nd->value, nd->gap,
           nd->open[0], nd->open[1], game_count, game_deepest,
           (now.tv_sec - eng.t0.tv_sec) * 1000.0 +
               (now.tv_nsec - eng.t0.tv_nsec) / 1e6);
    for (int s = 0; s < 2; s++) {
        for (int i = 0; i < nd->ni[s]; i++) {
            const Candidate* c = &nd->c[s][nd->in[s][i]];
            printf("@ choice %d %.4f %s %d ", s, s == 0 ? nd->p[i] : nd->q[i],
                   c->move < 0 ? "goes_on" : macro_names[c->move], c->len);
            l.len = c->len;
            memcpy(l.pads, c->pads, sizeof(HostPad) * (size_t) c->len);
            print_pads(&l);
        }
    }
    for (int i = 0; i < nd->ni[0]; i++) {
        printf("@ row ");
        for (int j = 0; j < nd->ni[1]; j++) {
            printf("%s%.3f", j ? "," : "", nd->u[nd->in[0][i]][nd->in[1][j]]);
        }
        printf("\n@ cells ");
        for (int j = 0; j < nd->ni[1]; j++) {
            int x = nd->in[0][i], y = nd->in[1][j];
            printf("%s%d:%.2f:%.2f", j ? "," : "", nd->ends[x][y],
                   nd->hurt[0][x][y], nd->hurt[1][x][y]);
        }
        printf("\n");
    }
}
