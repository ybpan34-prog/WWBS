"""Optimal Farkle / 「方块对决·命运博弈」 Bellman DP solver with weather & policy support."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import factorial

from tasks.dice_duel_strategy import PolicyProfile, WeatherModifiers, resolve_policy


@dataclass(frozen=True)
class MoveDecision:
    keep_indices: tuple[int, ...]
    keep_values: tuple[int, ...]
    gain: int
    action: str  # "reroll" or "bank"
    expected_total: float
    remaining_dice: int
    reason: str = ""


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

# Exact Farkle bust probabilities for fair dice.
_STANDARD_BUST_PROB: dict[int, float] = {
    1: 4 / 6,
    2: 16 / 36,
    3: 60 / 216,
    4: 204 / 1296,
    5: 600 / 7776,
    6: 1080 / 46656,
}
_RESONANCE_BUST_PROB: dict[int, float] = {
    1: 0.6667,
    2: 0.3333,
    3: 0.1111,
    4: 0.0185,
    5: 0.0,
    6: 0.0,
}


def _bust_prob(k: int, pair_mode: bool) -> float:
    eff_k = 6 if k <= 0 else min(6, k)
    return (_RESONANCE_BUST_PROB if pair_mode else _STANDARD_BUST_PROB)[eff_k]


def _is_group_subset(sub: tuple[int, ...], pair_mode: bool) -> bool:
    if pair_mode:
        return any(sub[face] >= 2 and (face + 1) in (2, 3, 4, 6) for face in range(6))
    return any(c >= 3 for c in sub) or sub.count(2) == 3


@lru_cache(maxsize=None)
def exact_score(
    counts: tuple[int, ...],
    pair_mode: bool = False,
    *,
    prefer_single_die: bool = False,
    penalized_pips: tuple[int, ...] = (),
    penalized_mult: float = 1.0,
) -> int:
    """Return exact score if ALL dice in `counts` are used in valid scoring combos, else 0."""
    total = sum(counts)
    if total == 0:
        return 0

    best = 0
    if total >= 6:
        if all(c >= 1 for c in counts):
            rem = tuple(c - 1 for c in counts)
            if sum(rem) == 0:
                best = max(best, 1500)
            else:
                sub = exact_score(rem, pair_mode)
                if sub > 0:
                    best = max(best, 1500 + sub)
        if total == 6 and counts.count(2) == 3:
            best = max(best, 1000)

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

    if best <= 0:
        return 0

    if prefer_single_die:
        singles = counts[0] * 100 + counts[4] * 50
        # Pure single-die picks double; mixed/combo portions halve (weather 40101).
        combo_part = max(0, best - singles)
        if total == counts[0] + counts[4] and counts[0] < 3 and counts[4] < 3:
            return singles * 2
        return combo_part // 2 + singles * 2

    if penalized_pips and penalized_mult != 1.0:
        if any(counts[p - 1] > 0 for p in penalized_pips if 1 <= p <= 6):
            return max(1, int(round(best * penalized_mult)))

    return best


@lru_cache(maxsize=None)
def valid_selections(
    counts: tuple[int, ...],
    pair_mode: bool = False,
    *,
    prefer_single_die: bool = False,
    penalized_pips: tuple[int, ...] = (),
    penalized_mult: float = 1.0,
) -> tuple[tuple[tuple[int, ...], int], ...]:
    """Enumerate all non-empty scoring subsets (subset_counts, score) of `counts`."""
    results: list[tuple[tuple[int, ...], int]] = []

    def rec(face: int, acc: list[int]) -> None:
        if face == 6:
            t = tuple(acc)
            if any(t):
                sc = exact_score(
                    t,
                    pair_mode,
                    prefer_single_die=prefer_single_die,
                    penalized_pips=penalized_pips,
                    penalized_mult=penalized_mult,
                )
                if sc > 0:
                    results.append((t, sc))
            return
        for c in range(counts[face] + 1):
            acc.append(c)
            rec(face + 1, acc)
            acc.pop()

    rec(0, [])
    return tuple(results)


# Expected value tables (R[k][s_step] = continuation roll EV, V[k][s_step] = max(s, R)).
_STEP = 50
_MAX_SCORE = 2500
_MAX_STEP = _MAX_SCORE // _STEP


@lru_cache(maxsize=6)
def _solve_dp_tables(pair_mode: bool = False, hot_bonus: int = 0) -> tuple[tuple[tuple[float, ...], ...], tuple[tuple[float, ...], ...]]:
    """Compute exact Bellman continuation table R(k, s) and value table V(k, s)."""
    rolls_by_k = {k: _all_rolls(k) for k in range(1, 7)}
    v = [[float(s * _STEP) for s in range(_MAX_STEP + 1)] for _ in range(7)]
    r_tab = [[0.0] * (_MAX_STEP + 1) for _ in range(7)]

    for _ in range(20):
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
                        rem = k - sum(sub)
                        bank_s = cur_s + gain
                        next_s = bank_s + (hot_bonus if rem == 0 else 0)
                        nk = 6 if rem == 0 else rem
                        ns_idx = min(next_s // _STEP, _MAX_STEP)
                        extra = max(0, next_s - _MAX_SCORE)
                        cont_val = v[nk][ns_idx] + extra
                        outcome = cont_val if cont_val > bank_s else float(bank_s)
                        if outcome > best_outcome:
                            best_outcome = outcome
                    ev += prob * best_outcome
                r_tab[k][s_idx] = ev
                nv = float(cur_s) if cur_s >= ev else ev
                diff = abs(nv - v[k][s_idx])
                if diff > max_diff:
                    max_diff = diff
                new_v[k][s_idx] = nv
        v = new_v
        if max_diff < 0.15:
            break
    return tuple(tuple(row) for row in r_tab), tuple(tuple(row) for row in v)


def _ev_continue(
    turn_score: int,
    remaining_dice: int,
    pair_mode: bool = False,
    *,
    hot_bonus: int = 0,
) -> float:
    """Return exact expected score R(k, s) strictly for choosing to REROLL `remaining_dice` dice."""
    r_tab, _ = _solve_dp_tables(pair_mode, hot_bonus)
    k = 6 if remaining_dice <= 0 else min(6, remaining_dice)
    if turn_score <= 0:
        return r_tab[k][0]
    if turn_score >= _MAX_SCORE:
        return r_tab[k][_MAX_STEP] + (turn_score - _MAX_SCORE)
    pos = turn_score / float(_STEP)
    lo = int(pos)
    hi = min(lo + 1, _MAX_STEP)
    frac = pos - lo
    return r_tab[k][lo] * (1.0 - frac) + r_tab[k][hi] * frac


def _effective_settle_mult(
    *,
    weather: WeatherModifiers,
    damage_mult: float,
    turn_number: int,
    hot_dice_triggered: bool,
) -> float:
    mult = float(damage_mult)
    if weather.no_hot_dice_penalty_pct > 0.0 and not hot_dice_triggered:
        mult *= max(0.1, 1.0 - weather.no_hot_dice_penalty_pct)
    if weather.odd_turn_penalty_pct > 0.0 and (turn_number % 2 == 1):
        mult *= max(0.1, 1.0 - weather.odd_turn_penalty_pct)
    if weather.early_turns_penalty_pct > 0.0 and turn_number <= 2:
        mult *= max(0.1, 1.0 - weather.early_turns_penalty_pct)
    return max(0.1, mult)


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
    *,
    weather: WeatherModifiers | None = None,
    policy: str | PolicyProfile | None = None,
    turn_number: int = 1,
    hot_dice_triggered: bool = False,
    phase_hp_cap: int | None = None,
    my_hp: int | None = None,
    my_hp_cap: int | None = None,
    core_archetype: str = "",
) -> MoveDecision | None:
    """Choose the optimal scoring subset and whether to bank or reroll.

    Combines exact Bellman continuation EV `R(k, s)` with weather rule constraints,
    calibrated policy profiles, HP posture awareness, and endgame overrides.
    Returns None if the roll is a Bust (no valid scoring combination).
    """
    w = weather or WeatherModifiers()
    pol = resolve_policy(policy)
    eff_pair = bool(pair_mode or core_archetype == "resonance")
    arch_hot_bonus = 450 if core_archetype == "deep_rock" else 0

    counts_list = [0] * 6
    for d in dice:
        if 1 <= d <= 6:
            counts_list[d - 1] += 1
    counts = tuple(counts_list)
    n = len(dice)

    sels_raw = list(
        valid_selections(
            counts,
            eff_pair,
            prefer_single_die=w.prefer_single_die,
            penalized_pips=w.penalized_pips,
            penalized_mult=w.penalized_mult,
        )
    )
    # Weather 40304: last single 2 or 6 stays legally selectable at 0 score to trigger Hot Dice.
    if not sels_raw and n == 1 and w.single_die_extra_pips and dice[0] in w.single_die_extra_pips:
        free_sub = [0] * 6
        free_sub[dice[0] - 1] = 1
        sels_raw = [(tuple(free_sub), 0)]
    if not sels_raw:
        return None

    # Apply min/max select count constraints when at least one compliant subset exists.
    sels = [
        (sub, gain)
        for sub, gain in sels_raw
        if w.min_select_count <= sum(sub) <= w.max_select_count
    ]
    if not sels:
        sels = sels_raw

    defer_set = prefer_reroll_indices or set()

    def indices_for(sub: tuple[int, ...]) -> tuple[int, ...]:
        need = list(sub)
        idxs: list[int] = []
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

    settle_mult = _effective_settle_mult(
        weather=w,
        damage_mult=damage_mult,
        turn_number=turn_number,
        hot_dice_triggered=hot_dice_triggered,
    )
    hot_kill_locked = w.require_hot_dice_to_kill and (not hot_dice_triggered)
    eff_cap = w.damage_limit if w.damage_cap_active else 999999
    if w.damage_cap_active and phase_hp_cap and phase_hp_cap > 0:
        eff_cap = min(eff_cap, max(1, phase_hp_cap // 4))

    # 1. Exact lethal check (respecting 40112 hot-dice lock, 40206 min settle, and 40114 cap).
    if opponent_hp is not None and opponent_hp > 0 and not hot_kill_locked:
        lethals = []
        for sub, gain in sels:
            raw_total = turn_score + gain
            eff_dmg = min(eff_cap, int(round(raw_total * settle_mult)))
            if raw_total >= w.min_settle_score and eff_dmg >= opponent_hp:
                lethals.append((sub, gain, eff_dmg))
        if lethals and not (w.anti_revive_round3 and turn_number == 3 and phase_hp_cap):
            best_sub, best_gain, _ = max(lethals, key=lambda x: (x[1], sum(x[0])))
            idxs = indices_for(best_sub)
            return MoveDecision(
                keep_indices=idxs,
                keep_values=tuple(dice[i] for i in idxs),
                gain=best_gain,
                action="bank",
                expected_total=float(turn_score + best_gain),
                remaining_dice=n - len(idxs),
                reason="斩杀结算",
            )

    # 2. Damage cap reached (40114): settle immediately instead of risking bust.
    if w.damage_cap_active:
        capped = [
            (sub, gain)
            for sub, gain in sels
            if (turn_score + gain) >= w.min_settle_score
            and int(round((turn_score + gain) * settle_mult)) >= eff_cap
        ]
        if capped:
            best_sub, best_gain = max(capped, key=lambda x: (sum(x[0]), x[1]))
            idxs = indices_for(best_sub)
            return MoveDecision(
                keep_indices=idxs,
                keep_values=tuple(dice[i] for i in idxs),
                gain=best_gain,
                action="bank",
                expected_total=float(min(eff_cap, turn_score + best_gain)),
                remaining_dice=n - len(idxs),
                reason=f"伤害封顶({eff_cap})稳健结算",
            )

    # 3. Anti-revive round-3 check (40109): leave opponent just below half HP without triggering revive.
    if w.anti_revive_round3 and turn_number == 3 and opponent_hp and phase_hp_cap:
        spare_threshold = phase_hp_cap // 2 - 150
        safe_spares = [
            (sub, gain)
            for sub, gain in sels
            if (turn_score + gain) >= w.min_settle_score
            and 0 < opponent_hp - int(round((turn_score + gain) * settle_mult)) <= spare_threshold
        ]
        if safe_spares:
            best_sub, best_gain = max(safe_spares, key=lambda x: (x[1], sum(x[0])))
            idxs = indices_for(best_sub)
            return MoveDecision(
                keep_indices=idxs,
                keep_values=tuple(dice[i] for i in idxs),
                gain=best_gain,
                action="bank",
                expected_total=float(turn_score + best_gain),
                remaining_dice=n - len(idxs),
                reason="第3轮控血防复活",
            )

    # 4. HP-aware posture layered on top of calibrated policy profile.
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
    risk_mult = pol.risk_mult
    if desperate:
        risk_mult = min(1.16, risk_mult + 0.05)
    elif safe_lead:
        risk_mult = max(0.90, risk_mult - 0.04)

    eff_conservative = 950 if desperate else (450 if safe_lead else conservative_bank)
    missing_hp = (
        max(0, my_hp_cap - my_hp)
        if (my_hp is not None and my_hp_cap is not None)
        else (int(round((1.0 - my_hp_ratio) * 4000)) if my_hp_ratio is not None else 0)
    )

    best: MoveDecision | None = None
    best_val = float("-inf")

    for sub, gain in sels:
        used = sum(sub)
        rem = n - used
        new_total = turn_score + gain
        idxs = indices_for(sub)

        # Direct penalties for weather self-damage / group constraints.
        side = -used * 0.25
        if w.select_self_damage:
            side -= 200.0
        if w.avoid_select_one and used == 1:
            side -= 300.0
        if w.avoid_even_select and (used % 2 == 0):
            side -= 444.0
        if w.avoid_pair_triple_damage and _is_group_subset(sub, eff_pair):
            side -= 100.0

        # Effective settle value (locked below lethal under 40112; zeroed below 500 under 40206).
        eff_settle = min(eff_cap, int(round(new_total * settle_mult)))
        if hot_kill_locked and opponent_hp is not None:
            eff_settle = min(eff_settle, max(0, opponent_hp - 1))
        if new_total < w.min_settle_score:
            bank_val = -1e5 + float(eff_settle) + side
        else:
            bank_val = float(eff_settle) + side

        if bank_val > best_val:
            best_val = bank_val
            reason = (
                "控血稳健结算"
                if safe_lead
                else ("达封顶结算" if w.damage_cap_active and eff_settle >= eff_cap else "期望结算更优")
            )
            best = MoveDecision(
                keep_indices=idxs,
                keep_values=tuple(dice[i] for i in idxs),
                gain=gain,
                action="bank",
                expected_total=float(new_total),
                remaining_dice=rem,
                reason=reason,
            )

        # Option B: reroll using true continuation R(k, s) table!
        if w.min_select_count > 1 and rem == 1:
            continue
        next_k = 6 if rem == 0 else rem
        hot_add = arch_hot_bonus if rem == 0 else 0
        raw_cont = _ev_continue(new_total + hot_add, next_k, eff_pair, hot_bonus=arch_hot_bonus)
        reroll_ev = raw_cont * risk_mult - pol.stop_cost

        # Preserve high-value deferred dice (e.g. 暗金方块) in the reroll pool when duplicate faces exist.
        if defer_set and any(i not in idxs for i in defer_set) and rem >= 2:
            reroll_ev += 55.0

        if rem == 0:
            reroll_ev += pol.hot_bonus + (120.0 if desperate else 0.0)
            if w.prefer_hot_dice:
                reroll_ev += 140.0
            if w.hot_dice_heal > 0 and missing_hp > 0:
                reroll_ev += pol.heal_weight * min(w.hot_dice_heal, missing_hp)
        elif high_hp_target and next_k >= 4:
            reroll_ev += pol.high_pool_bonus + (45.0 if desperate else 0.0)

        # Weather-specific continuation adjustments.
        p_bust = _bust_prob(next_k, eff_pair)
        if w.high_bust_penalty:
            reroll_ev -= 500.0 * p_bust
        if w.reroll_halve_risk:
            reroll_ev -= 0.15 * new_total
        if w.select_self_damage:
            reroll_ev -= 140.0
        if w.avoid_select_one and next_k < 3:
            reroll_ev -= 125.0
        if w.min_settle_score > 0 and new_total < w.min_settle_score:
            reroll_ev += 120.0
        if w.single_die_extra_pips and next_k == 1:
            reroll_ev += new_total * 0.30
        if hot_kill_locked:
            reroll_ev += (max(0, new_total - eff_settle) + 420.0) if rem == 0 else 120.0
        if w.last_round_all_in and turn_number == 4 and opponent_hp is not None and eff_settle < opponent_hp:
            reroll_ev += 10000.0

        # Scale future expectation by the same settlement multiplier (except forced rules).
        if not (w.last_round_all_in and turn_number == 4):
            reroll_ev *= settle_mult

        # Guard against low-pool over-greed unless chasing forced hot dice / last-round lethal.
        if not hot_kill_locked and not (w.last_round_all_in and turn_number == 4):
            if next_k == 1 and new_total >= (550 if desperate else (300 if safe_lead else 400)):
                reroll_ev -= max(pol.low_pool_penalty, 120.0 if safe_lead else 70.0)
            elif next_k <= 2 and new_total >= eff_conservative:
                reroll_ev -= max(pol.low_pool_penalty * 0.6, 85.0 if safe_lead else 35.0)

        reroll_total = reroll_ev + side
        if reroll_total > best_val + 10.0:
            best_val = reroll_total
            if hot_kill_locked:
                r_reason = "需先连击方可斩杀，继续重投"
            elif w.last_round_all_in and turn_number == 4:
                r_reason = "末回合未达斩杀线，全力追分"
            elif rem == 0:
                r_reason = f"全消连击重投（{pol.label}）"
            else:
                r_reason = f"剩{next_k}骰重投期望更高（{pol.label}）"
            best = MoveDecision(
                keep_indices=idxs,
                keep_values=tuple(dice[i] for i in idxs),
                gain=gain,
                action="reroll",
                expected_total=reroll_total,
                remaining_dice=rem,
                reason=r_reason,
            )

    return best
