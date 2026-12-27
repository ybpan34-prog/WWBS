"""Optimal Farkle / 「方块对决·命运博弈」 scoring and expected-value decision solver."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import factorial


@dataclass(frozen=True)
class MoveDecision:
    keep_indices: tuple[int, ...]
    keep_values: tuple[int, ...]
    gain: int
    action: str  # "reroll" or "bank"
    expected_total: float
    remaining_dice: int


def _multinomial_prob(counts: tuple[int, ...], n: int) -> float:
    denom = 1
    for c in counts:
        denom *= factorial(c)
    return (factorial(n) / denom) / (6 ** n)


def _all_rolls(n: int) -> list[tuple[tuple[int, ...], float]]:
    out: list[tuple[tuple[int, ...], float]] = []

    def rec(face: int, left: int, acc: list[int]) -> None:
        if face == 5:
            acc.append(left)
            t = tuple(acc)
            out.append((t, _multinomial_prob(t, n)))
            acc.pop()
            return
        for c in range(left + 1):
            acc.append(c)
            rec(face + 1, left - c, acc)
            acc.pop()

    rec(0, n, [])
    return out


_PAIR_MODE_VALUES = {2: 350, 3: 100, 4: 150, 6: 200}


@lru_cache(maxsize=None)
def exact_score(counts: tuple[int, ...], pair_mode: bool = False) -> int:
    """Return exact score if ALL dice in `counts` are used in valid scoring combos, else 0."""
    total = sum(counts)
    if total == 0:
        return 0

    best = 0
    # 6-dice special patterns (also supports 7+ dice when special effects add extra dice)
    if total >= 6:
        if all(c >= 1 for c in counts):
            rem = tuple(c - 1 for c in counts)
            if sum(rem) == 0:
                best = max(best, 1500)
            else:
                sub = exact_score(rem, pair_mode)
                if sub > 0:
                    best = max(best, 1500 + sub)
        # Three distinct pairs (exact 6 dice: 4+2 like 3,3,3,3,6,6 is NOT three pairs in this game!)
        if total == 6 and counts.count(2) == 3:
            best = max(best, 1000)

    # 5-dice straights (+ optional leftover scoring die)
    if counts[0] >= 1 and counts[1] >= 1 and counts[2] >= 1 and counts[3] >= 1 and counts[4] >= 1:
        rem = (counts[0] - 1, counts[1] - 1, counts[2] - 1, counts[3] - 1, counts[4] - 1, counts[5])
        if sum(rem) == 0:
            best = max(best, 500)
        else:
            sub = exact_score(rem, pair_mode)
            if sub > 0:
                best = max(best, 500 + sub)

    if counts[1] >= 1 and counts[2] >= 1 and counts[3] >= 1 and counts[4] >= 1 and counts[5] >= 1:
        rem = (counts[0], counts[1] - 1, counts[2] - 1, counts[3] - 1, counts[4] - 1, counts[5] - 1)
        if sum(rem) == 0:
            best = max(best, 750)
        else:
            sub = exact_score(rem, pair_mode)
            if sub > 0:
                best = max(best, 750 + sub)

    # Pure per-face scoring:
    # - Standard mode: c >= 3 -> base * 2^(c-3); c in (1, 2) valid only for 1 (100*c) or 5 (50*c)
    # - Pair-emblem mode: 1 (100*c) and 5 (50*c) for any c>=1; faces 2/3/4/6 score per PAIR (even c only!)
    per_face = 0
    valid = True
    for i, c in enumerate(counts):
        if c == 0:
            continue
        v = i + 1
        if pair_mode:
            if v == 1:
                per_face += 100 * c
            elif v == 5:
                per_face += 50 * c
            elif c % 2 == 0:
                per_face += (c // 2) * _PAIR_MODE_VALUES[v]
            else:
                valid = False
                break
        else:
            if c >= 3:
                base = 1000 if v == 1 else v * 100
                per_face += base * (2 ** (c - 3))
            elif v == 1:
                per_face += 100 * c
            elif v == 5:
                per_face += 50 * c
            else:
                valid = False
                break
    if valid:
        best = max(best, per_face)

    return best


@lru_cache(maxsize=None)
def valid_selections(counts: tuple[int, ...], pair_mode: bool = False) -> tuple[tuple[tuple[int, ...], int], ...]:
    """Enumerate all non-empty scoring subsets (subset_counts, score) of `counts`."""
    results: list[tuple[tuple[int, ...], int]] = []

    def rec(face: int, acc: list[int]) -> None:
        if face == 6:
            t = tuple(acc)
            if any(t):
                sc = exact_score(t, pair_mode)
                if sc > 0:
                    results.append((t, sc))
            return
        for c in range(counts[face] + 1):
            acc.append(c)
            rec(face + 1, acc)
            acc.pop()

    rec(0, [])
    return tuple(results)


# Expected value table V[k][s_step] where s_step = turn_score // 50, capped at MAX_STEP.
_STEP = 50
_MAX_SCORE = 2500
_MAX_STEP = _MAX_SCORE // _STEP


@lru_cache(maxsize=2)
def _solve_ev_table(pair_mode: bool = False) -> tuple[tuple[float, ...], ...]:
    """Compute exact expected turn score V[k][s//50] via value iteration."""
    rolls_by_k = {k: _all_rolls(k) for k in range(1, 7)}
    # V[k][s_idx] for k in 1..6, s_idx in 0.._MAX_STEP
    v = [[float(s * _STEP) for s in range(_MAX_STEP + 1)] for _ in range(7)]

    for _ in range(18):
        new_v = [row[:] for row in v]
        max_diff = 0.0
        for k in range(1, 7):
            rolls = rolls_by_k[k]
            for s_idx in range(_MAX_STEP + 1):
                cur_s = s_idx * _STEP
                ev = 0.0
                for counts, prob in rolls:
                    sels = valid_selections(counts, pair_mode)
                    if not sels:
                        continue
                    best_outcome = 0.0
                    for sub, gain in sels:
                        ns = cur_s + gain
                        rem = k - sum(sub)
                        if rem == 0:
                            rem = 6  # Hot dice!
                        ns_idx = min(ns // _STEP, _MAX_STEP)
                        extra = max(0, ns - _MAX_SCORE)
                        cont_val = v[rem][ns_idx] + extra
                        outcome = cont_val if cont_val > ns else float(ns)
                        if outcome > best_outcome:
                            best_outcome = outcome
                    ev += prob * best_outcome
                diff = abs(ev - v[k][s_idx])
                if diff > max_diff:
                    max_diff = diff
                new_v[k][s_idx] = ev
        v = new_v
        if max_diff < 0.05:
            break
    return tuple(tuple(row) for row in v)


def _ev_continue(turn_score: int, remaining_dice: int, pair_mode: bool = False) -> float:
    table = _solve_ev_table(pair_mode)
    k = 6 if remaining_dice <= 0 else min(6, remaining_dice)
    idx = min(max(turn_score, 0) // _STEP, _MAX_STEP)
    extra = max(0, turn_score - _MAX_SCORE)
    return table[k][idx] + extra


def choose_move(
    dice: list[int] | tuple[int, ...],
    turn_score: int = 0,
    opponent_hp: int | None = None,
    conservative_bank: int = 600,
    excluded_subsets: set[tuple[int, ...]] | None = None,
    prefer_reroll_indices: set[int] | None = None,
    pair_mode: bool = False,
    damage_mult: float = 1.0,
    my_hp_ratio: float | None = None,
    opp_hp_ratio: float | None = None,
) -> MoveDecision | None:
    """Choose the optimal scoring subset and whether to bank or reroll.

    Tuned for 「方块对决·命运博弈」 loaded 1/5 dice + Hot-Dice (连击) chaining builds
    (e.g. 暗绿/翠蓝/黑曜/暗金 + 始源/深岩/聚响徽记):
    - Banks immediately on exact lethal.
    - Aggressively chains Hot-Dice (连击, rem==0) and high-pool (4-5 dice) rerolls
      against mid/late-game opponents instead of banking small scores early.
    - Preserves `prefer_reroll_indices` (e.g. 暗金方块) in the reroll pool when
      duplicate faces allow keeping another die first.
    - Filters out `excluded_subsets` rejected by opponent special effects.

    Returns None if the roll is a Bust (no valid scoring combination).
    """
    counts_list = [0] * 6
    for d in dice:
        if 1 <= d <= 6:
            counts_list[d - 1] += 1
    counts = tuple(counts_list)
    sels = valid_selections(counts, pair_mode)
    if not sels:
        return None

    n = len(dice)
    defer_set = prefer_reroll_indices or set()

    def indices_for(sub: tuple[int, ...]) -> tuple[int, ...]:
        need = list(sub)
        idxs: list[int] = []
        # Pick normal dice before deferred special dice (e.g. 暗金方块) when partial-keeping
        ordered = [i for i in range(n) if i not in defer_set] + [i for i in range(n) if i in defer_set]
        for idx in ordered:
            val = dice[idx]
            if 1 <= val <= 6 and need[val - 1] > 0:
                idxs.append(idx)
                need[val - 1] -= 1
        return tuple(sorted(idxs))

    if excluded_subsets:
        sels = [
            (sub, gain)
            for sub, gain in sels
            if tuple(sorted(indices_for(sub))) not in excluded_subsets
        ]
        if not sels:
            return None

    # 1. Lethal check: if any selection kills the opponent right now (accounting for boss damage-reduction mult), bank!
    if opponent_hp is not None and opponent_hp > 0:
        lethals = [
            (sub, gain)
            for sub, gain in sels
            if int((turn_score + gain) * damage_mult) >= opponent_hp
        ]
        if lethals:
            best_sub, best_gain = max(lethals, key=lambda x: (x[1], sum(x[0])))
            idxs = indices_for(best_sub)
            return MoveDecision(
                keep_indices=idxs,
                keep_values=tuple(dice[i] for i in idxs),
                gain=best_gain,
                action="bank",
                expected_total=float(turn_score + best_gain),
                remaining_dice=n - len(idxs),
            )

    # 2. Evaluate every valid selection for both "bank" and "reroll" (dynamically tuned by HP posture!)
    high_hp_target = opponent_hp is None or opponent_hp >= 2000
    desperate = (
        my_hp_ratio is not None
        and (
            my_hp_ratio <= 0.30
            or (opp_hp_ratio is not None and opp_hp_ratio - my_hp_ratio >= 0.30)
        )
    )
    safe_lead = (
        not desperate
        and (
            (my_hp_ratio is not None and opp_hp_ratio is not None and my_hp_ratio >= 0.55 and my_hp_ratio - opp_hp_ratio >= 0.25)
            or (opp_hp_ratio is not None and opp_hp_ratio <= 0.25)
        )
    )
    eff_conservative = 950 if desperate else (450 if safe_lead else conservative_bank)

    best: MoveDecision | None = None
    best_val = -1.0
    for sub, gain in sels:
        used = sum(sub)
        rem = n - used
        new_total = turn_score + gain
        idxs = indices_for(sub)

        # Option A: bank
        bank_val = float(new_total)
        if bank_val > best_val:
            best_val = bank_val
            best = MoveDecision(
                keep_indices=idxs,
                keep_values=tuple(dice[i] for i in idxs),
                gain=gain,
                action="bank",
                expected_total=bank_val,
                remaining_dice=rem,
            )

        # Option B: reroll (if rem == 0, Hot Dice / 连击 resets to 6 dice + triggers emblem/collectible bonuses!)
        next_k = 6 if rem == 0 else rem
        reroll_ev = _ev_continue(new_total, next_k, pair_mode)
        if rem == 0:
            # Hot Dice (连击) resets special dice & stacks collectible/heal bonuses -> strongly favor chaining
            reroll_ev += 340.0 if desperate else 220.0
        elif high_hp_target and next_k >= 5:
            reroll_ev += 140.0 if desperate else 80.0
        elif high_hp_target and next_k == 4:
            reroll_ev += 100.0 if desperate else 50.0
        # HP-aware risk control on low remaining dice
        if next_k == 1 and new_total >= (550 if desperate else (300 if safe_lead else 400)):
            reroll_ev -= 160.0 if safe_lead else 110.0
        elif next_k <= 2 and new_total >= eff_conservative:
            reroll_ev -= 130.0 if safe_lead else 60.0
        # Slight margin so we only reroll when EV meaningfully exceeds banking
        if reroll_ev > best_val + 15.0:
            best_val = reroll_ev
            best = MoveDecision(
                keep_indices=idxs,
                keep_values=tuple(dice[i] for i in idxs),
                gain=gain,
                action="reroll",
                expected_total=reroll_ev,
                remaining_dice=rem,
            )

    return best
