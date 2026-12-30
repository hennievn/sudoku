"""SudokuWiki-aligned pure-Python human strategy solver and progressive hint engine.

Provides:
- `get_next_hint(board, original_board, pencil_marks, manual_removals)`:
  Pre-flight conflict/mistake checks followed by 39 ordered human strategy
  families (Basic -> Tough -> Diabolical -> Extreme -> Extreme fallback),
  returning 3 progressive Socratic hint stages without playing the move.
- `solve_with_max_tier(board, max_tier)` and `is_human_solvable(board, max_tier)`:
  Tiered logical solver used to grade Easy/Medium/Hard/Diabolical/Extreme
  puzzles without regressing generation speed.
"""

from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from typing import Deque, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from strategy_guide import LEARN_URLS

Board = List[List[int]]
CandsGrid = List[List[Set[int]]]
Cell = Tuple[int, int]

GRID_SIZE = 9
ROW_LABELS = ("A", "B", "C", "D", "E", "F", "G", "H", "J")

_TIER_ORDER = {
    "Basic": 1,
    "Tough": 2,
    "Diabolical": 3,
    "Extreme": 4,
}

WIKI_URLS = {
    "full_house": "https://www.sudokuwiki.org/Getting_Started",
    "hidden_single": "https://www.sudokuwiki.org/Getting_Started",
    "naked_single": "https://www.sudokuwiki.org/Naked_Candidates",
    "naked_pair": "https://www.sudokuwiki.org/Naked_Candidates",
    "locked_pair": "https://www.sudokuwiki.org/Naked_Candidates",
    "pointing_pair": "https://www.sudokuwiki.org/Intersection_Removal",
    "pointing_triple": "https://www.sudokuwiki.org/Intersection_Removal",
    "box_line_reduction": "https://www.sudokuwiki.org/Intersection_Removal",
    "hidden_pair": "https://www.sudokuwiki.org/Hidden_Candidates",
    "naked_triple": "https://www.sudokuwiki.org/Naked_Candidates",
    "locked_triple": "https://www.sudokuwiki.org/Naked_Candidates",
    "hidden_triple": "https://www.sudokuwiki.org/Hidden_Candidates",
    "bug_plus_one": "https://www.sudokuwiki.org/BUG",
    "x_wing": "https://www.sudokuwiki.org/X_Wing_Strategy",
    "unique_rectangle_1": "https://www.sudokuwiki.org/Unique_Rectangles",
    "unique_rectangle_2": "https://www.sudokuwiki.org/Unique_Rectangles",
    "unique_rectangle_4": "https://www.sudokuwiki.org/Unique_Rectangles",
    "avoidable_rectangle_1": "https://www.sudokuwiki.org/Avoidable_Rectangles",
    "avoidable_rectangle_2": "https://www.sudokuwiki.org/Avoidable_Rectangles",
    "skyscraper": "https://www.sudokuwiki.org/Skyscraper",
    "two_string_kite": "https://www.sudokuwiki.org/2_String_Kite",
    "turbot_fish": "https://www.sudokuwiki.org/X_Cycles",
    "chute_remote_pairs": "https://www.sudokuwiki.org/Chute_Remote_Pairs",
    "remote_pairs": "https://www.sudokuwiki.org/Remote_Pairs",
    "y_wing": "https://www.sudokuwiki.org/Y_Wing_Strategy",
    "xyz_wing": "https://www.sudokuwiki.org/XYZ_Wing",
    "w_wing": "https://www.sudokuwiki.org/W_Wing",
    "empty_rectangle": "https://www.sudokuwiki.org/Empty_Rectangles",
    "simple_colouring_trap": "https://www.sudokuwiki.org/Simple_Colouring",
    "simple_colouring_wrap": "https://www.sudokuwiki.org/Simple_Colouring",
    "naked_quad": "https://www.sudokuwiki.org/Naked_Candidates",
    "hidden_quad": "https://www.sudokuwiki.org/Hidden_Candidates",
    "swordfish": "https://www.sudokuwiki.org/Sword_Fish_Strategy",
    "unique_rectangle_3": "https://www.sudokuwiki.org/Unique_Rectangles",
    "unique_rectangle_5": "https://www.sudokuwiki.org/Unique_Rectangles",
    "unique_rectangle_6": "https://www.sudokuwiki.org/Unique_Rectangles",
    "hidden_unique_rectangle": "https://www.sudokuwiki.org/Hidden_Unique_Rectangles",
    "jellyfish": "https://www.sudokuwiki.org/Jelly_Fish_Strategy",
    "finned_x_wing": "https://www.sudokuwiki.org/Finned_X_Wing",
    "sashimi_x_wing": "https://www.sudokuwiki.org/Finned_X_Wing",
    "x_cycle_continuous": "https://www.sudokuwiki.org/X_Cycles",
    "x_cycle_strong": "https://www.sudokuwiki.org/X_Cycles",
    "x_cycle_weak": "https://www.sudokuwiki.org/X_Cycles",
    "xy_chain": "https://www.sudokuwiki.org/XY_Chains",
    "medusa_3d": "https://www.sudokuwiki.org/3D_Medusa",
    "wxyz_wing": "https://www.sudokuwiki.org/WXYZ_Wing",
    "finned_swordfish": "https://www.sudokuwiki.org/Finned_Swordfish",
    "sashimi_swordfish": "https://www.sudokuwiki.org/Finned_Swordfish",
    "sue_de_coq": "https://www.sudokuwiki.org/Sue_de_Coq",
    "als_xz": "https://www.sudokuwiki.org/Almost_Locked_Sets",
    "als_xy_wing": "https://www.sudokuwiki.org/Almost_Locked_Sets",
    "aic": "https://www.sudokuwiki.org/Alternating_Inference_Chains",
    "grouped_aic": "https://www.sudokuwiki.org/Grouped_X_Cycles",
    "extreme_fallback": "https://www.sudokuwiki.org/sudoku.htm",
}


def cell_name(r: int, c: int) -> str:
    return f"{ROW_LABELS[r]}{c + 1}"


def row_name(r: int) -> str:
    return f"Row {ROW_LABELS[r]}"


def col_name(c: int) -> str:
    return f"Column {c + 1}"


def box_index(r: int, c: int) -> int:
    return (r // 3) * 3 + (c // 3)


def box_name(b: int) -> str:
    return f"Box {b + 1}"


def format_list(items: Sequence[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def format_cells(cells: Sequence[Cell]) -> str:
    ordered = sorted(set(cells))
    return format_list([cell_name(r, c) for r, c in ordered])


def format_digits(digits: Sequence[int]) -> str:
    ordered = sorted(set(digits))
    return "{" + ", ".join(str(d) for d in ordered) + "}"


def format_elim_summary(elim_map: Dict[Cell, Set[int]]) -> str:
    by_digit: Dict[int, List[Cell]] = {}
    for cell, digits in sorted(elim_map.items()):
        for d in sorted(digits):
            by_digit.setdefault(d, []).append(cell)
    parts = [f"candidate {d} from {format_cells(cells)}" for d, cells in sorted(by_digit.items())]
    return "; ".join(parts)


# Precompute houses and peer maps once
ROW_UNITS: Tuple[Tuple[Cell, ...], ...] = tuple(
    tuple((r, c) for c in range(GRID_SIZE)) for r in range(GRID_SIZE)
)
COL_UNITS: Tuple[Tuple[Cell, ...], ...] = tuple(
    tuple((r, c) for r in range(GRID_SIZE)) for c in range(GRID_SIZE)
)
BOX_UNITS: Tuple[Tuple[Cell, ...], ...] = tuple(
    tuple((br + dr, bc + dc) for dr in range(3) for dc in range(3))
    for br in range(0, GRID_SIZE, 3)
    for bc in range(0, GRID_SIZE, 3)
)

# Boxes first (easiest human cross-hatching), then Rows, then Columns
ALL_UNITS: Tuple[Tuple[str, int, str, Tuple[Cell, ...]], ...] = (
    tuple(("box", i, box_name(i), BOX_UNITS[i]) for i in range(GRID_SIZE))
    + tuple(("row", i, row_name(i), ROW_UNITS[i]) for i in range(GRID_SIZE))
    + tuple(("col", i, col_name(i), COL_UNITS[i]) for i in range(GRID_SIZE))
)

PEERS: Dict[Cell, FrozenSet[Cell]] = {}
for _r in range(GRID_SIZE):
    for _c in range(GRID_SIZE):
        _b = box_index(_r, _c)
        _p = set(ROW_UNITS[_r]) | set(COL_UNITS[_c]) | set(BOX_UNITS[_b])
        _p.discard((_r, _c))
        PEERS[(_r, _c)] = frozenset(_p)


def _make_highlights(
    pivot_cells: Sequence[Cell] = (),
    pattern_cells: Sequence[Cell] = (),
    secondary_cells: Sequence[Cell] = (),
    target_cells: Sequence[Cell] = (),
    keep_candidates: Optional[Dict[Cell, Sequence[int]]] = None,
    eliminate_candidates: Optional[Dict[Cell, Sequence[int]]] = None,
) -> dict:
    keep_list = []
    if keep_candidates:
        for cell in sorted(keep_candidates):
            ds = sorted(set(keep_candidates[cell]))
            if ds:
                keep_list.append({"cell": [cell[0], cell[1]], "digits": ds})

    elim_list = []
    if eliminate_candidates:
        for cell in sorted(eliminate_candidates):
            ds = sorted(set(eliminate_candidates[cell]))
            if ds:
                elim_list.append({"cell": [cell[0], cell[1]], "digits": ds})

    return {
        "pivot_cells": [[r, c] for r, c in sorted(set(pivot_cells))],
        "pattern_cells": [[r, c] for r, c in sorted(set(pattern_cells))],
        "secondary_cells": [[r, c] for r, c in sorted(set(secondary_cells))],
        "target_cells": [[r, c] for r, c in sorted(set(target_cells))],
        "keep_candidates": keep_list,
        "eliminate_candidates": elim_list,
    }


def _make_result(
    move_kind: str,
    strategy_id: str,
    strategy_name: str,
    tier: str,
    needs_pencil_marks: bool,
    stages: List[dict],
    placements: Optional[List[Tuple[Cell, int]]] = None,
    eliminations: Optional[Dict[Cell, Set[int]]] = None,
    clear_cells: Optional[Sequence[Cell]] = None,
    wiki_url: Optional[str] = None,
    learn_url: Optional[str] = None,
) -> dict:
    placement_list = [
        {"cell": [cell[0], cell[1]], "digit": digit}
        for cell, digit in (placements or [])
    ]
    elim_list = [
        {"cell": [cell[0], cell[1]], "digits": sorted(digits)}
        for cell, digits in sorted((eliminations or {}).items())
        if digits
    ]
    clear_list = [[r, c] for r, c in sorted(set(clear_cells or ()))]
    resolved_url = WIKI_URLS.get(strategy_id, "") if wiki_url is None else wiki_url
    resolved_learn_url = LEARN_URLS.get(strategy_id, "") if learn_url is None else learn_url
    return {
        "move_kind": move_kind,
        "strategy_id": strategy_id,
        "strategy_name": strategy_name,
        "tier": tier,
        "wiki_url": resolved_url,
        "learn_url": resolved_learn_url,
        "needs_pencil_marks": needs_pencil_marks,
        "stages": stages,
        "expected_completion": {
            "placements": placement_list,
            "eliminations": elim_list,
            "clear_cells": clear_list,
        },
    }


def _build_peer_candidates(board: Board) -> CandsGrid:
    row_used = [set() for _ in range(GRID_SIZE)]
    col_used = [set() for _ in range(GRID_SIZE)]
    box_used = [set() for _ in range(GRID_SIZE)]
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            val = board[r][c]
            if val != 0:
                row_used[r].add(val)
                col_used[c].add(val)
                box_used[box_index(r, c)].add(val)

    all_digits = set(range(1, 10))
    cands: CandsGrid = [[set() for _ in range(GRID_SIZE)] for _ in range(GRID_SIZE)]
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0:
                cands[r][c] = all_digits - row_used[r] - col_used[c] - box_used[box_index(r, c)]
    return cands


def _solve_board_mrv(board: Board, solution_limit: int = 2) -> List[Board]:
    """Standalone bitmask MRV backtracking solver (zero circular imports)."""
    work = [row[:] for row in board]
    row_used = [0] * GRID_SIZE
    col_used = [0] * GRID_SIZE
    box_used = [0] * GRID_SIZE

    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            val = work[r][c]
            if val != 0:
                bit = 1 << val
                b = box_index(r, c)
                if (row_used[r] | col_used[c] | box_used[b]) & bit:
                    return []
                row_used[r] |= bit
                col_used[c] |= bit
                box_used[b] |= bit

    full_mask = 0b1111111110
    solutions: List[Board] = []

    def backtrack() -> None:
        if len(solutions) >= solution_limit:
            return
        best_r = -1
        best_c = -1
        best_avail = 0
        best_count = 10

        for r in range(GRID_SIZE):
            r_mask = row_used[r]
            box_row_base = (r // 3) * 3
            for c in range(GRID_SIZE):
                if work[r][c] == 0:
                    avail = full_mask & ~(r_mask | col_used[c] | box_used[box_row_base + (c // 3)])
                    count = avail.bit_count()
                    if count == 0:
                        return
                    if count < best_count:
                        best_count = count
                        best_r, best_c, best_avail = r, c, avail
                        if count == 1:
                            break
            if best_count == 1:
                break

        if best_r == -1:
            solutions.append([row[:] for row in work])
            return

        b = box_index(best_r, best_c)
        mask = best_avail
        while mask:
            lowbit = mask & -mask
            digit = lowbit.bit_length() - 1
            work[best_r][best_c] = digit
            row_used[best_r] |= lowbit
            col_used[best_c] |= lowbit
            box_used[b] |= lowbit

            backtrack()

            work[best_r][best_c] = 0
            row_used[best_r] ^= lowbit
            col_used[best_c] ^= lowbit
            box_used[b] ^= lowbit
            if len(solutions) >= solution_limit:
                return
            mask ^= lowbit

    backtrack()
    return solutions


@lru_cache(maxsize=128)
def _solve_cached_mrv(
    flat_board: Tuple[Tuple[int, ...], ...],
) -> Tuple[Tuple[Tuple[int, ...], ...], ...]:
    sols = _solve_board_mrv([list(row) for row in flat_board], solution_limit=2)
    return tuple(tuple(tuple(row) for row in sol) for sol in sols)


def _solve_board_cached(board: Board) -> List[Board]:
    key = tuple(tuple(row) for row in board)
    return [[list(row) for row in sol] for sol in _solve_cached_mrv(key)]


def _is_board_valid_and_complete(board: Board) -> bool:
    expected = set(range(1, 10))
    for _, _, _, cells in ALL_UNITS:
        if {board[r][c] for r, c in cells} != expected:
            return False
    return True


# ---------------------------------------------------------------------------
# Pre-flight Sanity Checks (Rule Conflicts & Hidden Mistakes)
# ---------------------------------------------------------------------------

def _detect_rule_conflict(board: Board, original_board: Board) -> Optional[dict]:
    for _, _, unit_label, cells in ALL_UNITS:
        seen: Dict[int, List[Cell]] = {}
        for r, c in cells:
            val = board[r][c]
            if val != 0:
                seen.setdefault(val, []).append((r, c))
        for digit, dup_cells in sorted(seen.items()):
            if len(dup_cells) > 1:
                editable = [cell for cell in dup_cells if original_board[cell[0]][cell[1]] == 0]
                clear_targets = editable if editable else dup_cells
                filled_in_unit = [(r, c) for r, c in cells if board[r][c] != 0]
                return _make_result(
                    move_kind="conflict",
                    strategy_id="rule_conflict",
                    strategy_name="Rule Conflict",
                    tier="Check",
                    needs_pencil_marks=False,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Rule Conflict Detected",
                            "text": f"There is a duplicate number inside {unit_label}. Fix this clash before looking for the next move.",
                            "highlights": _make_highlights(secondary_cells=filled_in_unit),
                        },
                        {
                            "title": f"Step 2 of 3 · Duplicate Digit {digit}",
                            "text": f"Digit {digit} appears more than once in {unit_label} (at {format_cells(dup_cells)}).",
                            "highlights": _make_highlights(pattern_cells=dup_cells),
                        },
                        {
                            "title": "Step 3 of 3 · Clear the Clashing Entry",
                            "text": f"Clear or update your entry in {format_cells(clear_targets)} so {digit} only appears once in {unit_label}.",
                            "highlights": _make_highlights(pattern_cells=dup_cells, target_cells=clear_targets),
                        },
                    ],
                    clear_cells=clear_targets,
                    wiki_url="",
                )
    return None


def _detect_hidden_mistake(
    board: Board,
    original_board: Board,
    solution: Board,
    cands: CandsGrid,
    is_unique: bool,
) -> Optional[dict]:
    # 1. Check user-placed Pen digits against the puzzle's unique solution
    if is_unique:
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                if original_board[r][c] == 0 and board[r][c] != 0 and board[r][c] != solution[r][c]:
                    b = box_index(r, c)
                    user_in_box = [
                        (rr, cc)
                        for rr, cc in BOX_UNITS[b]
                        if original_board[rr][cc] == 0 and board[rr][cc] != 0
                    ]
                    return _make_result(
                        move_kind="mistake",
                        strategy_id="wrong_entry",
                        strategy_name="Mistake Check",
                        tier="Check",
                        needs_pencil_marks=False,
                        stages=[
                            {
                                "title": "Step 1 of 3 · Hidden Mistake Found",
                                "text": "One of your placed numbers disagrees with the puzzle's unique solution and will lead to a dead end.",
                                "highlights": _make_highlights(),
                            },
                            {
                                "title": f"Step 2 of 3 · Re-check {box_name(b)}",
                                "text": f"Review the numbers you entered inside {box_name(b)} ({format_cells(user_in_box)}).",
                                "highlights": _make_highlights(secondary_cells=user_in_box),
                            },
                            {
                                "title": f"Step 3 of 3 · Check Cell {cell_name(r, c)}",
                                "text": f"Your entry ({board[r][c]}) in {cell_name(r, c)} blocks the solution. Clear {cell_name(r, c)} and re-evaluate.",
                                "highlights": _make_highlights(target_cells=[(r, c)]),
                            },
                        ],
                        clear_cells=[(r, c)],
                        wiki_url="",
                    )

        # 2. Check if user's pencil-mark eliminations removed a cell's true candidate
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                if board[r][c] == 0 and solution[r][c] not in cands[r][c]:
                    b = box_index(r, c)
                    return _make_result(
                        move_kind="mistake",
                        strategy_id="missing_candidate",
                        strategy_name="Candidate Check",
                        tier="Check",
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": "Step 1 of 3 · Missing Candidate in Notes",
                                "text": "A valid candidate needed for the unique solution has been crossed out in your pencil marks.",
                                "highlights": _make_highlights(),
                            },
                            {
                                "title": f"Step 2 of 3 · Check Notes in {box_name(b)}",
                                "text": f"Look closely at the pencil candidates inside {box_name(b)}.",
                                "highlights": _make_highlights(secondary_cells=[cell for cell in BOX_UNITS[b] if board[cell[0]][cell[1]] == 0]),
                            },
                            {
                                "title": f"Step 3 of 3 · Restore Notes on {cell_name(r, c)}",
                                "text": f"Cell {cell_name(r, c)} is missing its true candidate in your pencil notes. Clear {cell_name(r, c)} (Backspace) and reload pencil marks (H).",
                                "highlights": _make_highlights(target_cells=[(r, c)]),
                            },
                        ],
                        clear_cells=[(r, c)],
                        wiki_url="",
                    )
    return None


# ---------------------------------------------------------------------------
# Tier 1 — Basic Strategies (SudokuWiki Basic Tier)
# ---------------------------------------------------------------------------

def _find_full_house(board: Board, cands: CandsGrid) -> Optional[dict]:
    for _, _, unit_label, cells in ALL_UNITS:
        empty = [(r, c) for r, c in cells if board[r][c] == 0]
        if len(empty) == 1:
            r, c = empty[0]
            if len(cands[r][c]) == 1:
                digit = next(iter(cands[r][c]))
                filled = [cell for cell in cells if board[cell[0]][cell[1]] != 0]
                return _make_result(
                    move_kind="placement",
                    strategy_id="full_house",
                    strategy_name="Last Digit (Full House)",
                    tier="Basic",
                    needs_pencil_marks=False,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Last Digit in a House",
                            "text": f"Look at {unit_label} — 8 of its 9 cells are already filled.",
                            "highlights": _make_highlights(pattern_cells=cells),
                        },
                        {
                            "title": f"Step 2 of 3 · Count Missing Digit in {unit_label}",
                            "text": f"Count 1 through 9 across the filled cells of {unit_label} to find the one digit missing for {cell_name(r, c)}.",
                            "highlights": _make_highlights(secondary_cells=filled, pattern_cells=[(r, c)]),
                        },
                        {
                            "title": f"Step 3 of 3 · Place {digit} in {cell_name(r, c)}",
                            "text": f"{digit} is the only digit missing from {unit_label}, so {cell_name(r, c)} must be {digit}.",
                            "highlights": _make_highlights(
                                secondary_cells=filled,
                                target_cells=[(r, c)],
                                keep_candidates={(r, c): [digit]},
                            ),
                        },
                    ],
                    placements=[((r, c), digit)],
                )
    return None


def _find_hidden_single(board: Board, cands: CandsGrid) -> Optional[dict]:
    for _, _, unit_label, cells in ALL_UNITS:
        empty_cells = [(r, c) for r, c in cells if board[r][c] == 0]
        if len(empty_cells) <= 1:
            continue
        for digit in range(1, 10):
            spots = [(r, c) for r, c in empty_cells if digit in cands[r][c]]
            if len(spots) == 1:
                tr, tc = spots[0]
                other_empties = [cell for cell in empty_cells if cell != (tr, tc)]
                blockers: List[Cell] = []
                blocked_empties = 0
                for er, ec in other_empties:
                    for pr, pc in sorted(PEERS[(er, ec)]):
                        if board[pr][pc] == digit:
                            blocked_empties += 1
                            if (pr, pc) not in blockers:
                                blockers.append((pr, pc))
                            break
                if blockers and blocked_empties == len(other_empties):
                    blocker_desc = (
                        f"Existing {digit}s at {format_cells(blockers)} rule out every other empty spot in {unit_label}."
                    )
                elif blockers:
                    blocker_desc = (
                        f"Existing {digit}s at {format_cells(blockers)} together with your candidate eliminations "
                        f"leave only one spot for {digit} in {unit_label}."
                    )
                else:
                    blocker_desc = f"Your remaining candidate notes leave only one spot for {digit} in {unit_label}."
                return _make_result(
                    move_kind="placement",
                    strategy_id="hidden_single",
                    strategy_name="Hidden Single",
                    tier="Basic",
                    needs_pencil_marks=False,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for a Hidden Single",
                            "text": f"Scan {unit_label} — one missing digit has only a single legal cell left inside this house.",
                            "highlights": _make_highlights(pattern_cells=empty_cells),
                        },
                        {
                            "title": f"Step 2 of 3 · Track Digit {digit} in {unit_label}",
                            "text": blocker_desc,
                            "highlights": _make_highlights(pattern_cells=empty_cells, secondary_cells=blockers),
                        },
                        {
                            "title": f"Step 3 of 3 · Place {digit} in {cell_name(tr, tc)}",
                            "text": f"Only {cell_name(tr, tc)} can hold {digit} in {unit_label}. Select {cell_name(tr, tc)} and enter {digit}.",
                            "highlights": _make_highlights(
                                secondary_cells=blockers,
                                target_cells=[(tr, tc)],
                                keep_candidates={(tr, tc): [digit]},
                            ),
                        },
                    ],
                    placements=[((tr, tc), digit)],
                )
    return None


def _find_naked_single(board: Board, cands: CandsGrid) -> Optional[dict]:
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0 and len(cands[r][c]) == 1:
                digit = next(iter(cands[r][c]))
                blockers: List[Cell] = []
                seen_digits: Set[int] = set()
                for pr, pc in sorted(PEERS[(r, c)]):
                    val = board[pr][pc]
                    if val != 0 and val != digit and val not in seen_digits:
                        seen_digits.add(val)
                        blockers.append((pr, pc))
                b_label = box_name(box_index(r, c))
                stage2_text = (
                    f"Digits {format_list([str(d) for d in sorted(seen_digits)])} already appear in {row_name(r)}, {col_name(c)}, or {b_label} — leaving only one possibility."
                    if len(seen_digits) == 8
                    else f"Peer clues plus your candidate eliminations narrow {cell_name(r, c)} down to a single digit."
                )
                return _make_result(
                    move_kind="placement",
                    strategy_id="naked_single",
                    strategy_name="Naked Single",
                    tier="Basic",
                    needs_pencil_marks=False,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for a Naked Single",
                            "text": f"Focus on cell {cell_name(r, c)} in {b_label} — check which digits already see it.",
                            "highlights": _make_highlights(pattern_cells=[(r, c)]),
                        },
                        {
                            "title": f"Step 2 of 3 · Eliminate Peers of {cell_name(r, c)}",
                            "text": stage2_text,
                            "highlights": _make_highlights(pattern_cells=[(r, c)], secondary_cells=blockers),
                        },
                        {
                            "title": f"Step 3 of 3 · Place {digit} in {cell_name(r, c)}",
                            "text": f"The only legal digit left for {cell_name(r, c)} is {digit}. Select {cell_name(r, c)} and enter {digit}.",
                            "highlights": _make_highlights(
                                secondary_cells=blockers,
                                target_cells=[(r, c)],
                                keep_candidates={(r, c): [digit]},
                            ),
                        },
                    ],
                    placements=[((r, c), digit)],
                )
    return None


def _find_naked_subset(board: Board, cands: CandsGrid, size: int) -> Optional[dict]:
    names = {2: ("naked_pair", "Naked Pair", "Basic"), 3: ("naked_triple", "Naked Triple", "Basic"), 4: ("naked_quad", "Naked Quad", "Tough")}
    strat_id, strat_name, tier = names[size]

    for unit_type, _, unit_label, cells in ALL_UNITS:
        eligible = [(r, c) for r, c in cells if board[r][c] == 0 and 2 <= len(cands[r][c]) <= size]
        if len(eligible) < size:
            continue
        for combo in combinations(eligible, size):
            union_digits: Set[int] = set()
            for r, c in combo:
                union_digits |= cands[r][c]
            if len(union_digits) != size:
                continue

            combo_set = set(combo)
            elim_scope = set(cells) - combo_set
            extra_house_label = ""
            # Locked Pair / Locked Triple bonus: if cells share both a Box and a Row/Col, eliminate in both houses
            if size in (2, 3):
                boxes = {box_index(r, c) for r, c in combo}
                if len(boxes) == 1:
                    b_idx = next(iter(boxes))
                    rows_in = {r for r, _ in combo}
                    cols_in = {c for _, c in combo}
                    if unit_type == "box":
                        if len(rows_in) == 1:
                            r_only = next(iter(rows_in))
                            elim_scope |= set(ROW_UNITS[r_only]) - combo_set
                            extra_house_label = f" and {row_name(r_only)}"
                        elif len(cols_in) == 1:
                            c_only = next(iter(cols_in))
                            elim_scope |= set(COL_UNITS[c_only]) - combo_set
                            extra_house_label = f" and {col_name(c_only)}"
                    else:
                        elim_scope |= set(BOX_UNITS[b_idx]) - combo_set
                        extra_house_label = f" and {box_name(b_idx)}"

            elims: Dict[Cell, Set[int]] = {}
            for er, ec in sorted(elim_scope):
                if board[er][ec] == 0:
                    rem = cands[er][ec] & union_digits
                    if rem:
                        elims[(er, ec)] = rem

            if elims:
                is_locked = bool(extra_house_label)
                use_id = ("locked_pair" if size == 2 else "locked_triple") if is_locked else strat_id
                use_name = ("Locked Pair" if size == 2 else "Locked Triple") if is_locked else strat_name
                keep_map = {cell: sorted(cands[cell[0]][cell[1]]) for cell in combo}
                house_phrase = f"{unit_label}{extra_house_label}"
                return _make_result(
                    move_kind="elimination",
                    strategy_id=use_id,
                    strategy_name=use_name,
                    tier=tier,
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": f"Step 1 of 3 · Look for a {use_name}",
                            "text": f"Examine {format_cells(combo)} in {unit_label} — these {size} cells share a closed set of candidates.",
                            "highlights": _make_highlights(pattern_cells=combo),
                        },
                        {
                            "title": f"Step 2 of 3 · Locked Candidates {format_digits(union_digits)}",
                            "text": f"Cells {format_cells(combo)} can only hold digits {format_digits(union_digits)}, so those {size} digits must live exclusively inside them.",
                            "highlights": _make_highlights(pattern_cells=combo, keep_candidates=keep_map),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Because {format_cells(combo)} lock {format_digits(union_digits)} in {house_phrase}, eliminate {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=combo,
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


def _find_pointing_tuple(board: Board, cands: CandsGrid) -> Optional[dict]:
    for b_idx, box_cells in enumerate(BOX_UNITS):
        for digit in range(1, 10):
            spots = [(r, c) for r, c in box_cells if board[r][c] == 0 and digit in cands[r][c]]
            if not (2 <= len(spots) <= 3):
                continue
            rows = {r for r, _ in spots}
            cols = {c for _, c in spots}
            if len(rows) == 1:
                r = next(iter(rows))
                elims = {
                    (r, c): {digit}
                    for r2, c in ROW_UNITS[r]
                    if (r2, c) not in spots and board[r2][c] == 0 and digit in cands[r2][c]
                }
                line_label = row_name(r)
            elif len(cols) == 1:
                c = next(iter(cols))
                elims = {
                    (r, c): {digit}
                    for r, c2 in COL_UNITS[c]
                    if (r, c2) not in spots and board[r][c2] == 0 and digit in cands[r][c2]
                }
                line_label = col_name(c)
            else:
                continue

            if elims:
                is_triple = len(spots) == 3
                strat_id = "pointing_triple" if is_triple else "pointing_pair"
                strat_name = "Pointing Triple" if is_triple else "Pointing Pair"
                keep_map = {cell: [digit] for cell in spots}
                return _make_result(
                    move_kind="elimination",
                    strategy_id=strat_id,
                    strategy_name=strat_name,
                    tier="Basic",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": f"Step 1 of 3 · Look for a {strat_name}",
                            "text": f"Look inside {box_name(b_idx)} at {format_cells(spots)} — one candidate is locked along {line_label}.",
                            "highlights": _make_highlights(pattern_cells=spots),
                        },
                        {
                            "title": f"Step 2 of 3 · {box_name(b_idx)} Claims Digit {digit}",
                            "text": f"In {box_name(b_idx)}, digit {digit} can only go in {format_cells(spots)}, which all lie on {line_label}.",
                            "highlights": _make_highlights(pattern_cells=spots, keep_candidates=keep_map),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Since {box_name(b_idx)} forces {digit} onto {line_label}, eliminate {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=spots,
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


def _find_box_line_reduction(board: Board, cands: CandsGrid) -> Optional[dict]:
    line_units = [
        (row_name(r), ROW_UNITS[r]) for r in range(GRID_SIZE)
    ] + [
        (col_name(c), COL_UNITS[c]) for c in range(GRID_SIZE)
    ]
    for line_label, cells in line_units:
        for digit in range(1, 10):
            spots = [(r, c) for r, c in cells if board[r][c] == 0 and digit in cands[r][c]]
            if not (2 <= len(spots) <= 3):
                continue
            boxes = {box_index(r, c) for r, c in spots}
            if len(boxes) != 1:
                continue
            b_idx = next(iter(boxes))
            elims = {
                cell: {digit}
                for cell in BOX_UNITS[b_idx]
                if cell not in spots and board[cell[0]][cell[1]] == 0 and digit in cands[cell[0]][cell[1]]
            }
            if elims:
                keep_map = {cell: [digit] for cell in spots}
                return _make_result(
                    move_kind="elimination",
                    strategy_id="box_line_reduction",
                    strategy_name="Box/Line Reduction",
                    tier="Basic",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for Box/Line Reduction",
                            "text": f"Check {line_label} where it passes through {box_name(b_idx)} ({format_cells(spots)}).",
                            "highlights": _make_highlights(pattern_cells=spots),
                        },
                        {
                            "title": f"Step 2 of 3 · {line_label} Locks Digit {digit} in {box_name(b_idx)}",
                            "text": f"Every remaining spot for digit {digit} in {line_label} falls inside {box_name(b_idx)} ({format_cells(spots)}).",
                            "highlights": _make_highlights(pattern_cells=spots, keep_candidates=keep_map),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Because {digit} in {box_name(b_idx)} must stay on {line_label}, eliminate {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=spots,
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


def _find_hidden_subset(board: Board, cands: CandsGrid, size: int) -> Optional[dict]:
    names = {2: ("hidden_pair", "Hidden Pair", "Basic"), 3: ("hidden_triple", "Hidden Triple", "Basic"), 4: ("hidden_quad", "Hidden Quad", "Tough")}
    strat_id, strat_name, tier = names[size]

    for _, _, unit_label, cells in ALL_UNITS:
        digit_pos: Dict[int, Set[Cell]] = {}
        for digit in range(1, 10):
            spots = {(r, c) for r, c in cells if board[r][c] == 0 and digit in cands[r][c]}
            if 2 <= len(spots) <= size:
                digit_pos[digit] = spots
        if len(digit_pos) < size:
            continue
        for digits_combo in combinations(sorted(digit_pos), size):
            union_cells: Set[Cell] = set()
            for d in digits_combo:
                union_cells |= digit_pos[d]
            if len(union_cells) != size:
                continue
            digit_set = set(digits_combo)
            elims: Dict[Cell, Set[int]] = {}
            for r, c in sorted(union_cells):
                extra = cands[r][c] - digit_set
                if extra:
                    elims[(r, c)] = extra
            if elims:
                ordered_cells = sorted(union_cells)
                keep_map = {cell: sorted(cands[cell[0]][cell[1]] & digit_set) for cell in ordered_cells}
                return _make_result(
                    move_kind="elimination",
                    strategy_id=strat_id,
                    strategy_name=strat_name,
                    tier=tier,
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": f"Step 1 of 3 · Look for a {strat_name}",
                            "text": f"In {unit_label}, look closely at {format_cells(ordered_cells)} — {size} digits appear nowhere else in this house.",
                            "highlights": _make_highlights(pattern_cells=ordered_cells),
                        },
                        {
                            "title": f"Step 2 of 3 · Digits {format_digits(digit_set)} Are Hidden",
                            "text": f"Within {unit_label}, digits {format_digits(digit_set)} are restricted exclusively to {format_cells(ordered_cells)}.",
                            "highlights": _make_highlights(pattern_cells=ordered_cells, keep_candidates=keep_map),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Since {format_cells(ordered_cells)} must hold {format_digits(digit_set)}, eliminate {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=ordered_cells,
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


# ---------------------------------------------------------------------------
# Tier 2 — Tough Strategies (SudokuWiki Tough Tier)
# ---------------------------------------------------------------------------

def _find_bug_plus_one(board: Board, cands: CandsGrid, has_unique_solution: bool) -> Optional[dict]:
    if not has_unique_solution:
        return None
    tri_cells: List[Cell] = []
    bivalue_count = 0
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0:
                n = len(cands[r][c])
                if n == 2:
                    bivalue_count += 1
                elif n == 3:
                    tri_cells.append((r, c))
                else:
                    return None
    if len(tri_cells) != 1 or bivalue_count < 4:
        return None

    pr, pc = tri_cells[0]
    pb = box_index(pr, pc)
    matching_digits: List[int] = []
    for d in sorted(cands[pr][pc]):
        row_cnt = sum(1 for r, c in ROW_UNITS[pr] if board[r][c] == 0 and d in cands[r][c])
        col_cnt = sum(1 for r, c in COL_UNITS[pc] if board[r][c] == 0 and d in cands[r][c])
        box_cnt = sum(1 for r, c in BOX_UNITS[pb] if board[r][c] == 0 and d in cands[r][c])
        if row_cnt == 3 and col_cnt == 3 and box_cnt == 3:
            matching_digits.append(d)
    if len(matching_digits) != 1:
        return None

    digit = matching_digits[0]
    # Enforce exact BUG+1 house multiplicity: removing `digit` from (pr, pc) must leave every
    # candidate appearing 0 or 2 times across all 27 houses.
    for _, _, _, cells in ALL_UNITS:
        for d in range(1, 10):
            cnt = sum(
                1
                for r, c in cells
                if board[r][c] == 0 and d in cands[r][c] and not (r == pr and c == pc and d == digit)
            )
            if cnt not in (0, 2):
                return None
    return _make_result(
        move_kind="placement",
        strategy_id="bug_plus_one",
        strategy_name="BUG+1",
        tier="Tough",
        needs_pencil_marks=True,
        stages=[
            {
                "title": "Step 1 of 3 · Look for a BUG+1 Pattern",
                "text": f"Every unsolved cell on the board has 2 candidates except {cell_name(pr, pc)}, which has 3.",
                "highlights": _make_highlights(pivot_cells=[(pr, pc)]),
            },
            {
                "title": f"Step 2 of 3 · Avoid the Deadly Bivalue Grave",
                "text": f"In {cell_name(pr, pc)} ({format_digits(cands[pr][pc])}), check which candidate appears 3 times in {row_name(pr)}, {col_name(pc)}, and {box_name(pb)}.",
                "highlights": _make_highlights(
                    pivot_cells=[(pr, pc)],
                    keep_candidates={(pr, pc): sorted(cands[pr][pc])},
                ),
            },
            {
                "title": f"Step 3 of 3 · Place {digit} in {cell_name(pr, pc)}",
                "text": f"To preserve a unique solution, {cell_name(pr, pc)} must take the odd-count candidate {digit}.",
                "highlights": _make_highlights(
                    target_cells=[(pr, pc)],
                    keep_candidates={(pr, pc): [digit]},
                ),
            },
        ],
        placements=[((pr, pc), digit)],
    )


def _find_fish(board: Board, cands: CandsGrid, size: int) -> Optional[dict]:
    fish_meta = {
        2: ("x_wing", "X-Wing", "Tough"),
        3: ("swordfish", "Swordfish", "Tough"),
        4: ("jellyfish", "Jellyfish", "Diabolical"),
    }
    strat_id, strat_name, tier = fish_meta[size]

    for digit in range(1, 10):
        # Row-based fish (Base Rows -> Cover Columns)
        row_cols: Dict[int, Set[int]] = {}
        for r in range(GRID_SIZE):
            cols = {c for c in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]}
            if 2 <= len(cols) <= size:
                row_cols[r] = cols
        if len(row_cols) >= size:
            for base_rows in combinations(sorted(row_cols), size):
                cover_cols: Set[int] = set()
                for r in base_rows:
                    cover_cols |= row_cols[r]
                if len(cover_cols) != size:
                    continue
                if size >= 3 and any(
                    len(set().union(*(row_cols[r] for r in sub))) <= sub_k
                    for sub_k in range(1, size)
                    for sub in combinations(base_rows, sub_k)
                ):
                    continue
                base_row_set = set(base_rows)
                elims: Dict[Cell, Set[int]] = {}
                for c in sorted(cover_cols):
                    for r in range(GRID_SIZE):
                        if r not in base_row_set and board[r][c] == 0 and digit in cands[r][c]:
                            elims[(r, c)] = {digit}
                if elims:
                    pattern = [(r, c) for r in base_rows for c in sorted(row_cols[r])]
                    keep_map = {cell: [digit] for cell in pattern}
                    r_desc = format_list([row_name(r) for r in base_rows])
                    c_desc = format_list([col_name(c) for c in sorted(cover_cols)])
                    return _make_result(
                        move_kind="elimination",
                        strategy_id=strat_id,
                        strategy_name=strat_name,
                        tier=tier,
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": f"Step 1 of 3 · Look for a {strat_name}",
                                "text": f"Check {r_desc} aligned across {c_desc} — one digit forms a {strat_name} pattern.",
                                "highlights": _make_highlights(pattern_cells=pattern),
                            },
                            {
                                "title": f"Step 2 of 3 · {strat_name} on Digit {digit}",
                                "text": f"In {r_desc}, candidate {digit} only appears in {c_desc} ({format_cells(pattern)}), locking {digit} to those rows within those columns.",
                                "highlights": _make_highlights(pattern_cells=pattern, keep_candidates=keep_map),
                            },
                            {
                                "title": "Step 3 of 3 · Candidate Elimination",
                                "text": f"Because {digit} in {c_desc} is locked to {r_desc}, eliminate {format_elim_summary(elims)}.",
                                "highlights": _make_highlights(
                                    pattern_cells=pattern,
                                    target_cells=list(elims.keys()),
                                    keep_candidates=keep_map,
                                    eliminate_candidates=elims,
                                ),
                            },
                        ],
                        eliminations=elims,
                    )

        # Column-based fish (Base Columns -> Cover Rows)
        col_rows: Dict[int, Set[int]] = {}
        for c in range(GRID_SIZE):
            rows = {r for r in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]}
            if 2 <= len(rows) <= size:
                col_rows[c] = rows
        if len(col_rows) >= size:
            for base_cols in combinations(sorted(col_rows), size):
                cover_rows: Set[int] = set()
                for c in base_cols:
                    cover_rows |= col_rows[c]
                if len(cover_rows) != size:
                    continue
                if size >= 3 and any(
                    len(set().union(*(col_rows[c] for c in sub))) <= sub_k
                    for sub_k in range(1, size)
                    for sub in combinations(base_cols, sub_k)
                ):
                    continue
                base_col_set = set(base_cols)
                elims = {}
                for r in sorted(cover_rows):
                    for c in range(GRID_SIZE):
                        if c not in base_col_set and board[r][c] == 0 and digit in cands[r][c]:
                            elims[(r, c)] = {digit}
                if elims:
                    pattern = [(r, c) for c in base_cols for r in sorted(col_rows[c])]
                    keep_map = {cell: [digit] for cell in pattern}
                    c_desc = format_list([col_name(c) for c in base_cols])
                    r_desc = format_list([row_name(r) for r in sorted(cover_rows)])
                    return _make_result(
                        move_kind="elimination",
                        strategy_id=strat_id,
                        strategy_name=strat_name,
                        tier=tier,
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": f"Step 1 of 3 · Look for a {strat_name}",
                                "text": f"Check {c_desc} aligned across {r_desc} — one digit forms a {strat_name} pattern.",
                                "highlights": _make_highlights(pattern_cells=pattern),
                            },
                            {
                                "title": f"Step 2 of 3 · {strat_name} on Digit {digit}",
                                "text": f"In {c_desc}, candidate {digit} only appears in {r_desc} ({format_cells(pattern)}), locking {digit} to those columns within those rows.",
                                "highlights": _make_highlights(pattern_cells=pattern, keep_candidates=keep_map),
                            },
                            {
                                "title": "Step 3 of 3 · Candidate Elimination",
                                "text": f"Because {digit} in {r_desc} is locked to {c_desc}, eliminate {format_elim_summary(elims)}.",
                                "highlights": _make_highlights(
                                    pattern_cells=pattern,
                                    target_cells=list(elims.keys()),
                                    keep_candidates=keep_map,
                                    eliminate_candidates=elims,
                                ),
                            },
                        ],
                        eliminations=elims,
                    )
    return None


def _find_unique_rectangle(board: Board, cands: CandsGrid, has_unique_solution: bool) -> Optional[dict]:
    if not has_unique_solution:
        return None
    for r1, r2 in combinations(range(GRID_SIZE), 2):
        for c1, c2 in combinations(range(GRID_SIZE), 2):
            rect = [(r1, c1), (r1, c2), (r2, c1), (r2, c2)]
            if any(board[r][c] != 0 for r, c in rect):
                continue
            # Must span exactly 2 boxes to be a deadly Unique Rectangle
            if len({box_index(r, c) for r, c in rect}) != 2:
                continue
            candidate_pairs = sorted({
                tuple(sorted(cands[r][c]))
                for r, c in rect
                if len(cands[r][c]) == 2
            })
            if not candidate_pairs:
                continue
            for a, b in candidate_pairs:
                pair = {a, b}
                floor = [cell for cell in rect if cands[cell[0]][cell[1]] == pair]
                if len(floor) < 2:
                    continue
                roof = [cell for cell in rect if cands[cell[0]][cell[1]] != pair]

                # UR Type 1: 3 floor cells == {a, b}, 1 roof cell has extra candidates + >=1 deadly digit
                if len(floor) == 3 and len(roof) == 1:
                    rr, rc = roof[0]
                    rem = cands[rr][rc] & pair
                    extra = cands[rr][rc] - pair
                    if not (rem and extra):
                        continue
                    elims = {(rr, rc): rem}
                    keep_map = {cell: [a, b] for cell in floor}
                    rem_phrase = " or ".join(str(d) for d in sorted(rem))
                    return _make_result(
                        move_kind="elimination",
                        strategy_id="unique_rectangle_1",
                        strategy_name="Unique Rectangle (Type 1)",
                        tier="Tough",
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": "Step 1 of 3 · Look for a Unique Rectangle",
                                "text": f"Examine the 4-cell rectangle {format_cells(rect)} spanning 2 boxes.",
                                "highlights": _make_highlights(pattern_cells=floor, pivot_cells=roof),
                            },
                            {
                                "title": f"Step 2 of 3 · Deadly Pair {format_digits(pair)}",
                                "text": f"Floor cells {format_cells(floor)} contain only {format_digits(pair)}. If roof {cell_name(rr, rc)} also took {rem_phrase}, the puzzle would have two solutions.",
                                "highlights": _make_highlights(
                                    pattern_cells=floor,
                                    pivot_cells=roof,
                                    keep_candidates=keep_map,
                                ),
                            },
                            {
                                "title": "Step 3 of 3 · Candidate Elimination",
                                "text": f"To avoid the deadly rectangle, eliminate {format_elim_summary(elims)}.",
                                "highlights": _make_highlights(
                                    pattern_cells=floor,
                                    target_cells=roof,
                                    keep_candidates=keep_map,
                                    eliminate_candidates=elims,
                                ),
                            },
                        ],
                        eliminations=elims,
                    )

                # UR Type 2: 2 floor cells == {a, b}, 2 roof cells == {a, b, x}
                if len(floor) == 2 and len(roof) == 2:
                    r_a, r_b = roof
                    if pair.issubset(cands[r_a[0]][r_a[1]]) and pair.issubset(cands[r_b[0]][r_b[1]]):
                        extra_a = cands[r_a[0]][r_a[1]] - pair
                        extra_b = cands[r_b[0]][r_b[1]] - pair
                        if len(extra_a) == 1 and extra_a == extra_b:
                            x = next(iter(extra_a))
                            common_peers = PEERS[r_a] & PEERS[r_b]
                            elims = {
                                cell: {x}
                                for cell in sorted(common_peers)
                                if cell not in rect and board[cell[0]][cell[1]] == 0 and x in cands[cell[0]][cell[1]]
                            }
                            if elims:
                                keep_map = {cell: [a, b] for cell in floor}
                                keep_map[r_a] = [x]
                                keep_map[r_b] = [x]
                                return _make_result(
                                    move_kind="elimination",
                                    strategy_id="unique_rectangle_2",
                                    strategy_name="Unique Rectangle (Type 2)",
                                    tier="Tough",
                                    needs_pencil_marks=True,
                                    stages=[
                                        {
                                            "title": "Step 1 of 3 · Look for a Unique Rectangle (Type 2)",
                                            "text": f"Examine rectangle {format_cells(rect)} — two floor cells hold the exact same pair and both roof cells share one extra candidate.",
                                            "highlights": _make_highlights(pattern_cells=floor, pivot_cells=roof),
                                        },
                                        {
                                            "title": f"Step 2 of 3 · Extra Candidate {x} Must Appear in Roof",
                                            "text": f"Floor cells {format_cells(floor)} are {format_digits(pair)}; roof cells {format_cells(roof)} both hold {format_digits({a, b, x})}. One roof cell must be {x} to avoid a deadly swap.",
                                            "highlights": _make_highlights(
                                                pattern_cells=floor,
                                                pivot_cells=roof,
                                                keep_candidates=keep_map,
                                            ),
                                        },
                                        {
                                            "title": "Step 3 of 3 · Candidate Elimination",
                                            "text": f"Since either {cell_name(*r_a)} or {cell_name(*r_b)} must be {x}, eliminate {format_elim_summary(elims)}.",
                                            "highlights": _make_highlights(
                                                pattern_cells=floor,
                                                pivot_cells=roof,
                                                target_cells=list(elims.keys()),
                                                keep_candidates=keep_map,
                                                eliminate_candidates=elims,
                                            ),
                                        },
                                    ],
                                    eliminations=elims,
                                )

                    # UR Type 4: Roof cells share a house with a strong link on one UR digit
                    shared_houses = []
                    if r_a[0] == r_b[0]:
                        shared_houses.append((row_name(r_a[0]), ROW_UNITS[r_a[0]]))
                    if r_a[1] == r_b[1]:
                        shared_houses.append((col_name(r_a[1]), COL_UNITS[r_a[1]]))
                    if box_index(*r_a) == box_index(*r_b):
                        shared_houses.append((box_name(box_index(*r_a)), BOX_UNITS[box_index(*r_a)]))

                    for h_label, h_cells in shared_houses:
                        for locked_d, elim_d in ((a, b), (b, a)):
                            pos = [cell for cell in h_cells if board[cell[0]][cell[1]] == 0 and locked_d in cands[cell[0]][cell[1]]]
                            if set(pos) == set(roof):
                                elims = {
                                    cell: {elim_d}
                                    for cell in sorted(roof)
                                    if elim_d in cands[cell[0]][cell[1]]
                                }
                                if elims:
                                    keep_map = {cell: [a, b] for cell in floor}
                                    keep_map[r_a] = [locked_d]
                                    keep_map[r_b] = [locked_d]
                                    return _make_result(
                                        move_kind="elimination",
                                        strategy_id="unique_rectangle_4",
                                        strategy_name="Unique Rectangle (Type 4)",
                                        tier="Tough",
                                        needs_pencil_marks=True,
                                        stages=[
                                            {
                                                "title": "Step 1 of 3 · Look for a Unique Rectangle (Type 4)",
                                                "text": f"Examine rectangle {format_cells(rect)} and the strong link across roof cells {format_cells(roof)} in {h_label}.",
                                                "highlights": _make_highlights(pattern_cells=floor, pivot_cells=roof),
                                            },
                                            {
                                                "title": f"Step 2 of 3 · Strong Link on {locked_d} in {h_label}",
                                                "text": f"In {h_label}, digit {locked_d} can only go in {format_cells(roof)}. If either roof cell were {elim_d}, the other would be {locked_d} and complete a deadly {format_digits(pair)} rectangle.",
                                                "highlights": _make_highlights(
                                                    pattern_cells=floor,
                                                    pivot_cells=roof,
                                                    keep_candidates=keep_map,
                                                ),
                                            },
                                            {
                                                "title": "Step 3 of 3 · Candidate Elimination",
                                                "text": f"To preserve uniqueness, eliminate {format_elim_summary(elims)}.",
                                                "highlights": _make_highlights(
                                                    pattern_cells=floor,
                                                    pivot_cells=[cell for cell in roof if cell not in elims],
                                                    target_cells=list(elims.keys()),
                                                    keep_candidates=keep_map,
                                                    eliminate_candidates=elims,
                                                ),
                                            },
                                        ],
                                        eliminations=elims,
                                    )
    return None


def _find_avoidable_rectangle(
    board: Board,
    original_board: Board,
    cands: CandsGrid,
    has_unique_solution: bool,
) -> Optional[dict]:
    if not has_unique_solution:
        return None
    for r1, r2 in combinations(range(GRID_SIZE), 2):
        for c1, c2 in combinations(range(GRID_SIZE), 2):
            rect = [(r1, c1), (r1, c2), (r2, c1), (r2, c2)]
            if len({box_index(r, c) for r, c in rect}) != 2:
                continue
            # All 4 corners must be non-given cells (starting clues break swap symmetry)
            if any(original_board[r][c] != 0 for r, c in rect):
                continue
            solved = [cell for cell in rect if board[cell[0]][cell[1]] != 0]
            empty = [cell for cell in rect if board[cell[0]][cell[1]] == 0]

            # Avoidable Rectangle Type 1: 3 player-solved corners + 1 unsolved corner
            if len(solved) == 3 and len(empty) == 1:
                u = empty[0]
                diag = (r1 if u[0] == r2 else r2, c1 if u[1] == c2 else c2)
                adj = [cell for cell in solved if cell != diag]
                a = board[adj[0][0]][adj[0][1]]
                b = board[diag[0]][diag[1]]
                if (
                    board[adj[1][0]][adj[1][1]] == a
                    and a != b
                    and b in cands[u[0]][u[1]]
                    and len(cands[u[0]][u[1]]) >= 2
                ):
                    elims = {u: {b}}
                    return _make_result(
                        move_kind="elimination",
                        strategy_id="avoidable_rectangle_1",
                        strategy_name="Avoidable Rectangle (Type 1)",
                        tier="Tough",
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": "Step 1 of 3 · Look for an Avoidable Rectangle",
                                "text": f"Examine non-given rectangle {format_cells(rect)} spanning 2 boxes — three corners are already solved ({a} and {b}).",
                                "highlights": _make_highlights(pattern_cells=solved, pivot_cells=[u]),
                            },
                            {
                                "title": f"Step 2 of 3 · Avoid Completing Deadly {format_digits([a, b])}",
                                "text": f"Because none of {format_cells(rect)} were starting clues, placing {b} in {cell_name(*u)} would let {a} and {b} swap freely across all four corners, creating two solutions.",
                                "highlights": _make_highlights(pattern_cells=solved, pivot_cells=[u]),
                            },
                            {
                                "title": "Step 3 of 3 · Candidate Elimination",
                                "text": f"To preserve a unique solution, eliminate {format_elim_summary(elims)}.",
                                "highlights": _make_highlights(
                                    pattern_cells=solved,
                                    target_cells=[u],
                                    eliminate_candidates=elims,
                                ),
                            },
                        ],
                        eliminations=elims,
                    )

            # Avoidable Rectangle Type 2: 2 adjacent solved corners + 2 opposite bi-value corners sharing extra x
            if len(solved) == 2 and len(empty) == 2:
                s1, s2 = solved
                if s1[0] != s2[0] and s1[1] != s2[1]:
                    continue
                a = board[s1[0]][s1[1]]
                b = board[s2[0]][s2[1]]
                if a == b:
                    continue
                u1 = next(cell for cell in empty if cell[0] == s1[0] or cell[1] == s1[1])
                u2 = next(cell for cell in empty if cell != u1)
                if len(cands[u1[0]][u1[1]]) != 2 or len(cands[u2[0]][u2[1]]) != 2:
                    continue
                if b not in cands[u1[0]][u1[1]] or a not in cands[u2[0]][u2[1]]:
                    continue
                extra1 = cands[u1[0]][u1[1]] - {b}
                extra2 = cands[u2[0]][u2[1]] - {a}
                if len(extra1) == 1 and extra1 == extra2:
                    x = next(iter(extra1))
                    if x in (a, b):
                        continue
                    common_peers = PEERS[u1] & PEERS[u2]
                    elims = {
                        cell: {x}
                        for cell in sorted(common_peers)
                        if cell not in rect and board[cell[0]][cell[1]] == 0 and x in cands[cell[0]][cell[1]]
                    }
                    if elims:
                        keep_map = {u1: [x], u2: [x]}
                        return _make_result(
                            move_kind="elimination",
                            strategy_id="avoidable_rectangle_2",
                            strategy_name="Avoidable Rectangle (Type 2)",
                            tier="Tough",
                            needs_pencil_marks=True,
                            stages=[
                                {
                                    "title": "Step 1 of 3 · Look for an Avoidable Rectangle (Type 2)",
                                    "text": f"Examine non-given rectangle {format_cells(rect)} — solved cells {format_cells(solved)} pair with bi-value corners {format_cells([u1, u2])}.",
                                    "highlights": _make_highlights(pattern_cells=solved, pivot_cells=[u1, u2]),
                                },
                                {
                                    "title": f"Step 2 of 3 · Extra Candidate {x} Prevents Deadly Swap",
                                    "text": f"If neither {cell_name(*u1)} nor {cell_name(*u2)} took {x}, they would become {b} and {a} and complete a swappable {format_digits([a, b])} rectangle. Thus at least one must be {x}.",
                                    "highlights": _make_highlights(
                                        pattern_cells=solved,
                                        pivot_cells=[u1, u2],
                                        keep_candidates=keep_map,
                                    ),
                                },
                                {
                                    "title": "Step 3 of 3 · Candidate Elimination",
                                    "text": f"Because either {cell_name(*u1)} or {cell_name(*u2)} must be {x}, eliminate {format_elim_summary(elims)}.",
                                    "highlights": _make_highlights(
                                        pattern_cells=solved,
                                        pivot_cells=[u1, u2],
                                        target_cells=list(elims.keys()),
                                        keep_candidates=keep_map,
                                        eliminate_candidates=elims,
                                    ),
                                },
                            ],
                            eliminations=elims,
                        )
    return None


def _find_turbot_fish(board: Board, cands: CandsGrid) -> Optional[dict]:
    """Box strong link + perpendicular Row/Col strong link (Turbot Crane)."""
    for digit in range(1, 10):
        box_pairs = []
        for b_idx, b_cells in enumerate(BOX_UNITS):
            spots = [(r, c) for r, c in b_cells if board[r][c] == 0 and digit in cands[r][c]]
            if len(spots) == 2 and spots[0][0] != spots[1][0] and spots[0][1] != spots[1][1]:
                box_pairs.append((b_idx, spots[0], spots[1]))
        if not box_pairs:
            continue

        row_pairs = []
        for r in range(GRID_SIZE):
            spots = [(r, c) for c in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]]
            if len(spots) == 2:
                row_pairs.append((r, spots[0], spots[1]))

        col_pairs = []
        for c in range(GRID_SIZE):
            spots = [(r, c) for r in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]]
            if len(spots) == 2:
                col_pairs.append((c, spots[0], spots[1]))

        for b_idx, bp1, bp2 in box_pairs:
            for b_in, b_end in ((bp1, bp2), (bp2, bp1)):
                # Box strong link + Row strong link connected via Column weak link
                for r_idx, rp1, rp2 in row_pairs:
                    for r_in, r_end in ((rp1, rp2), (rp2, rp1)):
                        if b_in[1] != r_in[1] or box_index(*r_in) == b_idx:
                            continue
                        if len({b_in, b_end, r_in, r_end}) < 4:
                            continue
                        common_peers = PEERS[b_end] & PEERS[r_end]
                        elims = {
                            cell: {digit}
                            for cell in sorted(common_peers)
                            if cell not in (b_in, b_end, r_in, r_end)
                            and board[cell[0]][cell[1]] == 0
                            and digit in cands[cell[0]][cell[1]]
                        }
                        if elims:
                            keep_map = {cell: [digit] for cell in (b_in, b_end, r_in, r_end)}
                            return _make_result(
                                move_kind="elimination",
                                strategy_id="turbot_fish",
                                strategy_name="Turbot Fish",
                                tier="Tough",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for a Turbot Fish (Crane)",
                                        "text": f"Combine the strong link in {box_name(b_idx)} with the strong link in {row_name(r_idx)}, joined along {col_name(b_in[1])}.",
                                        "highlights": _make_highlights(pattern_cells=[b_in, r_in], pivot_cells=[b_end, r_end]),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Alternating Links on Digit {digit}",
                                        "text": f"Because {cell_name(*b_in)} and {cell_name(*r_in)} share {col_name(b_in[1])}, they cannot both be {digit}. Thus at least one outer end ({cell_name(*b_end)} or {cell_name(*r_end)}) must hold {digit}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=[b_in, r_in],
                                            pivot_cells=[b_end, r_end],
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": "Step 3 of 3 · Candidate Elimination",
                                        "text": f"Any cell seeing both {cell_name(*b_end)} and {cell_name(*r_end)} cannot be {digit}: eliminate {format_elim_summary(elims)}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=[b_in, r_in],
                                            pivot_cells=[b_end, r_end],
                                            target_cells=list(elims.keys()),
                                            keep_candidates=keep_map,
                                            eliminate_candidates=elims,
                                        ),
                                    },
                                ],
                                eliminations=elims,
                            )

                # Box strong link + Column strong link connected via Row weak link
                for c_idx, cp1, cp2 in col_pairs:
                    for c_in, c_end in ((cp1, cp2), (cp2, cp1)):
                        if b_in[0] != c_in[0] or box_index(*c_in) == b_idx:
                            continue
                        if len({b_in, b_end, c_in, c_end}) < 4:
                            continue
                        common_peers = PEERS[b_end] & PEERS[c_end]
                        elims = {
                            cell: {digit}
                            for cell in sorted(common_peers)
                            if cell not in (b_in, b_end, c_in, c_end)
                            and board[cell[0]][cell[1]] == 0
                            and digit in cands[cell[0]][cell[1]]
                        }
                        if elims:
                            keep_map = {cell: [digit] for cell in (b_in, b_end, c_in, c_end)}
                            return _make_result(
                                move_kind="elimination",
                                strategy_id="turbot_fish",
                                strategy_name="Turbot Fish",
                                tier="Tough",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for a Turbot Fish (Crane)",
                                        "text": f"Combine the strong link in {box_name(b_idx)} with the strong link in {col_name(c_idx)}, joined along {row_name(b_in[0])}.",
                                        "highlights": _make_highlights(pattern_cells=[b_in, c_in], pivot_cells=[b_end, c_end]),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Alternating Links on Digit {digit}",
                                        "text": f"Because {cell_name(*b_in)} and {cell_name(*c_in)} share {row_name(b_in[0])}, they cannot both be {digit}. Thus at least one outer end ({cell_name(*b_end)} or {cell_name(*c_end)}) must hold {digit}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=[b_in, c_in],
                                            pivot_cells=[b_end, c_end],
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": "Step 3 of 3 · Candidate Elimination",
                                        "text": f"Any cell seeing both {cell_name(*b_end)} and {cell_name(*c_end)} cannot be {digit}: eliminate {format_elim_summary(elims)}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=[b_in, c_in],
                                            pivot_cells=[b_end, c_end],
                                            target_cells=list(elims.keys()),
                                            keep_candidates=keep_map,
                                            eliminate_candidates=elims,
                                        ),
                                    },
                                ],
                                eliminations=elims,
                            )
    return None


def _find_chute_remote_pairs(board: Board, cands: CandsGrid) -> Optional[dict]:
    bivalue = [(r, c) for r in range(GRID_SIZE) for c in range(GRID_SIZE) if board[r][c] == 0 and len(cands[r][c]) == 2]
    for u1, u2 in combinations(bivalue, 2):
        if u2 in PEERS[u1] or cands[u1[0]][u1[1]] != cands[u2[0]][u2[1]]:
            continue
        a, b = sorted(cands[u1[0]][u1[1]])
        b1, b2 = box_index(*u1), box_index(*u2)
        if u1[0] // 3 == u2[0] // 3:
            band = u1[0] // 3
            r3 = next(iter({3 * band, 3 * band + 1, 3 * band + 2} - {u1[0], u2[0]}))
            b3 = next(iter({3 * band, 3 * band + 1, 3 * band + 2} - {b1, b2}))
            seg = [(r, c) for r, c in BOX_UNITS[b3] if r == r3]
            chute_desc = f"horizontal chute ({box_name(b1)}, {box_name(b2)}, {box_name(b3)})"
        elif u1[1] // 3 == u2[1] // 3:
            stack = u1[1] // 3
            c3 = next(iter({3 * stack, 3 * stack + 1, 3 * stack + 2} - {u1[1], u2[1]}))
            b3 = next(iter({stack, stack + 3, stack + 6} - {b1, b2}))
            seg = [(r, c) for r, c in BOX_UNITS[b3] if c == c3]
            chute_desc = f"vertical chute ({box_name(b1)}, {box_name(b2)}, {box_name(b3)})"
        else:
            continue

        present_a = any(board[sr][sc] == a or (board[sr][sc] == 0 and a in cands[sr][sc]) for sr, sc in seg)
        present_b = any(board[sr][sc] == b or (board[sr][sc] == 0 and b in cands[sr][sc]) for sr, sc in seg)
        box3_rest = [cell for cell in BOX_UNITS[b3] if cell not in seg]
        in_box3_a = any(board[br][bc] == 0 and a in cands[br][bc] for br, bc in box3_rest)
        in_box3_b = any(board[br][bc] == 0 and b in cands[br][bc] for br, bc in box3_rest)

        elim_digits: Set[int] = set()
        absent_digits: Set[int] = set()
        if not present_a and in_box3_a:
            elim_digits.add(b)
            absent_digits.add(a)
        if not present_b and in_box3_b:
            elim_digits.add(a)
            absent_digits.add(b)
        if not elim_digits:
            continue

        common_peers = PEERS[u1] & PEERS[u2]
        elims: Dict[Cell, Set[int]] = {}
        for cell in sorted(common_peers):
            if cell not in (u1, u2) and board[cell[0]][cell[1]] == 0:
                rem = cands[cell[0]][cell[1]] & elim_digits
                if rem:
                    elims[cell] = rem
        if elims:
            box3_pattern = [
                cell for cell in box3_rest
                if board[cell[0]][cell[1]] == 0 and bool(cands[cell[0]][cell[1]] & absent_digits)
            ]
            keep_map: Dict[Cell, Sequence[int]] = {u1: [a, b], u2: [a, b]}
            for cell in box3_pattern:
                keep_map[cell] = sorted(cands[cell[0]][cell[1]] & absent_digits)
            return _make_result(
                move_kind="elimination",
                strategy_id="chute_remote_pairs",
                strategy_name="Chute Remote Pairs",
                tier="Tough",
                needs_pencil_marks=True,
                stages=[
                    {
                        "title": "Step 1 of 3 · Look for Chute Remote Pairs",
                        "text": f"Spot the identical remote pair {format_digits([a, b])} at {cell_name(*u1)} and {cell_name(*u2)} inside the same {chute_desc}.",
                        "highlights": _make_highlights(pivot_cells=[u1, u2], secondary_cells=seg),
                    },
                    {
                        "title": f"Step 2 of 3 · Third Box ({box_name(b3)}) Forces the Pair",
                        "text": f"In the unused segment {format_cells(seg)} of {box_name(b3)}, {format_digits(absent_digits)} cannot appear — so {box_name(b3)} forces {format_digits(absent_digits)} onto one of the pair's lines, guaranteeing at least one of {cell_name(*u1)} or {cell_name(*u2)} holds {format_digits(elim_digits)}.",
                        "highlights": _make_highlights(
                            pivot_cells=[u1, u2],
                            pattern_cells=box3_pattern,
                            secondary_cells=seg,
                            keep_candidates=keep_map,
                        ),
                    },
                    {
                        "title": "Step 3 of 3 · Candidate Elimination",
                        "text": f"Any cell seeing both {cell_name(*u1)} and {cell_name(*u2)} cannot hold {format_digits(elim_digits)}: eliminate {format_elim_summary(elims)}.",
                        "highlights": _make_highlights(
                            pivot_cells=[u1, u2],
                            pattern_cells=box3_pattern,
                            secondary_cells=seg,
                            target_cells=list(elims.keys()),
                            keep_candidates=keep_map,
                            eliminate_candidates=elims,
                        ),
                    },
                ],
                eliminations=elims,
            )
    return None


def _find_remote_pairs(board: Board, cands: CandsGrid, max_len: int = 8) -> Optional[dict]:
    by_pair: Dict[Tuple[int, int], List[Cell]] = {}
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0 and len(cands[r][c]) == 2:
                pair_key = tuple(sorted(cands[r][c]))
                by_pair.setdefault((pair_key[0], pair_key[1]), []).append((r, c))

    for (a, b), cells in sorted(by_pair.items()):
        if len(cells) < 4:
            continue
        cell_set = set(cells)
        adj = {cell: sorted(PEERS[cell] & cell_set) for cell in cells}
        frontier: List[Tuple[Cell, ...]] = [(cell,) for cell in cells]
        visited_prefix: Dict[Tuple[Cell, Cell, int], int] = {}

        for depth in range(2, max_len + 1):
            next_frontier: List[Tuple[Cell, ...]] = []
            for path in frontier:
                start, last = path[0], path[-1]
                for nxt in adj[last]:
                    if nxt in path:
                        continue
                    new_path = path + (nxt,)
                    if depth >= 4 and depth % 2 == 0 and nxt not in PEERS[start]:
                        common_peers = PEERS[start] & PEERS[nxt]
                        elims: Dict[Cell, Set[int]] = {}
                        for t in sorted(common_peers):
                            if t not in new_path and board[t[0]][t[1]] == 0:
                                rem = cands[t[0]][t[1]] & {a, b}
                                if rem:
                                    elims[t] = rem
                        if elims:
                            even_cells = list(new_path[0::2])
                            odd_cells = list(new_path[1::2])
                            keep_map = {cell: [a, b] for cell in new_path}
                            chain_str = " — ".join(cell_name(*c) for c in new_path)
                            return _make_result(
                                move_kind="elimination",
                                strategy_id="remote_pairs",
                                strategy_name="Remote Pairs",
                                tier="Tough",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for Remote Pairs",
                                        "text": f"Trace the {len(new_path)}-cell chain of identical {format_digits([a, b])} pairs from {cell_name(*start)} to {cell_name(*nxt)}.",
                                        "highlights": _make_highlights(pattern_cells=even_cells, pivot_cells=odd_cells),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Alternating Polarity on {format_digits([a, b])}",
                                        "text": f"Along {chain_str}, values alternate between {a} and {b}. Because the chain has an even number of cells ({len(new_path)}), endpoints {cell_name(*start)} and {cell_name(*nxt)} must hold opposite digits — one is {a} and the other is {b}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=even_cells,
                                            pivot_cells=odd_cells,
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": "Step 3 of 3 · Candidate Elimination",
                                        "text": f"Any cell seeing both {cell_name(*start)} and {cell_name(*nxt)} sees both {a} and {b}: eliminate {format_elim_summary(elims)}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=even_cells,
                                            pivot_cells=odd_cells,
                                            target_cells=list(elims.keys()),
                                            keep_candidates=keep_map,
                                            eliminate_candidates=elims,
                                        ),
                                    },
                                ],
                                eliminations=elims,
                            )
                    if depth < max_len:
                        vkey = (start, nxt, depth % 2)
                        cnt = visited_prefix.get(vkey, 0)
                        if cnt < 2:
                            visited_prefix[vkey] = cnt + 1
                            next_frontier.append(new_path)
            if not next_frontier:
                break
            frontier = next_frontier
    return None


def _find_skyscraper(board: Board, cands: CandsGrid) -> Optional[dict]:
    for digit in range(1, 10):
        # Row-based skyscrapers
        row_pairs = []
        for r in range(GRID_SIZE):
            cols = [c for c in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]]
            if len(cols) == 2:
                row_pairs.append((r, cols[0], cols[1]))
        for (r1, c1a, c1b), (r2, c2a, c2b) in combinations(row_pairs, 2):
            shared = {c1a, c1b} & {c2a, c2b}
            if len(shared) != 1:
                continue
            base_c = next(iter(shared))
            roof1 = (r1, c1b if c1a == base_c else c1a)
            roof2 = (r2, c2b if c2a == base_c else c2a)
            base1 = (r1, base_c)
            base2 = (r2, base_c)
            common_peers = PEERS[roof1] & PEERS[roof2]
            elims = {
                cell: {digit}
                for cell in sorted(common_peers)
                if cell not in (base1, base2, roof1, roof2)
                and board[cell[0]][cell[1]] == 0
                and digit in cands[cell[0]][cell[1]]
            }
            if elims:
                keep_map = {cell: [digit] for cell in (base1, base2, roof1, roof2)}
                return _make_result(
                    move_kind="elimination",
                    strategy_id="skyscraper",
                    strategy_name="Skyscraper",
                    tier="Tough",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for a Skyscraper",
                            "text": f"Check {row_name(r1)} and {row_name(r2)} anchored along {col_name(base_c)} ({format_cells([base1, base2, roof1, roof2])}).",
                            "highlights": _make_highlights(pattern_cells=[base1, base2], pivot_cells=[roof1, roof2]),
                        },
                        {
                            "title": f"Step 2 of 3 · Strong Links on Digit {digit}",
                            "text": f"In both {row_name(r1)} and {row_name(r2)}, digit {digit} has only two spots. Because {cell_name(*base1)} and {cell_name(*base2)} share {col_name(base_c)}, at least one roof ({cell_name(*roof1)} or {cell_name(*roof2)}) must be {digit}.",
                            "highlights": _make_highlights(
                                pattern_cells=[base1, base2],
                                pivot_cells=[roof1, roof2],
                                keep_candidates=keep_map,
                            ),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Any cell seeing both {cell_name(*roof1)} and {cell_name(*roof2)} cannot be {digit}: eliminate {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=[base1, base2],
                                pivot_cells=[roof1, roof2],
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )

        # Column-based skyscrapers
        col_pairs = []
        for c in range(GRID_SIZE):
            rows = [r for r in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]]
            if len(rows) == 2:
                col_pairs.append((c, rows[0], rows[1]))
        for (c1, r1a, r1b), (c2, r2a, r2b) in combinations(col_pairs, 2):
            shared = {r1a, r1b} & {r2a, r2b}
            if len(shared) != 1:
                continue
            base_r = next(iter(shared))
            roof1 = (r1b if r1a == base_r else r1a, c1)
            roof2 = (r2b if r2a == base_r else r2a, c2)
            base1 = (base_r, c1)
            base2 = (base_r, c2)
            common_peers = PEERS[roof1] & PEERS[roof2]
            elims = {
                cell: {digit}
                for cell in sorted(common_peers)
                if cell not in (base1, base2, roof1, roof2)
                and board[cell[0]][cell[1]] == 0
                and digit in cands[cell[0]][cell[1]]
            }
            if elims:
                keep_map = {cell: [digit] for cell in (base1, base2, roof1, roof2)}
                return _make_result(
                    move_kind="elimination",
                    strategy_id="skyscraper",
                    strategy_name="Skyscraper",
                    tier="Tough",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for a Skyscraper",
                            "text": f"Check {col_name(c1)} and {col_name(c2)} anchored along {row_name(base_r)} ({format_cells([base1, base2, roof1, roof2])}).",
                            "highlights": _make_highlights(pattern_cells=[base1, base2], pivot_cells=[roof1, roof2]),
                        },
                        {
                            "title": f"Step 2 of 3 · Strong Links on Digit {digit}",
                            "text": f"In both {col_name(c1)} and {col_name(c2)}, digit {digit} has only two spots. Because {cell_name(*base1)} and {cell_name(*base2)} share {row_name(base_r)}, at least one roof ({cell_name(*roof1)} or {cell_name(*roof2)}) must be {digit}.",
                            "highlights": _make_highlights(
                                pattern_cells=[base1, base2],
                                pivot_cells=[roof1, roof2],
                                keep_candidates=keep_map,
                            ),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Any cell seeing both {cell_name(*roof1)} and {cell_name(*roof2)} cannot be {digit}: eliminate {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=[base1, base2],
                                pivot_cells=[roof1, roof2],
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


def _find_two_string_kite(board: Board, cands: CandsGrid) -> Optional[dict]:
    for digit in range(1, 10):
        row_pairs = []
        for r in range(GRID_SIZE):
            cells = [(r, c) for c in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]]
            if len(cells) == 2:
                row_pairs.append((r, cells[0], cells[1]))
        col_pairs = []
        for c in range(GRID_SIZE):
            cells = [(r, c) for r in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]]
            if len(cells) == 2:
                col_pairs.append((c, cells[0], cells[1]))

        for r, rc1, rc2 in row_pairs:
            for c, cr1, cr2 in col_pairs:
                if len({rc1, rc2, cr1, cr2}) < 4:
                    continue
                for r_in, r_end in ((rc1, rc2), (rc2, rc1)):
                    for c_in, c_end in ((cr1, cr2), (cr2, cr1)):
                        if box_index(*r_in) != box_index(*c_in):
                            continue
                        common_peers = PEERS[r_end] & PEERS[c_end]
                        elims = {
                            cell: {digit}
                            for cell in sorted(common_peers)
                            if cell not in (r_in, r_end, c_in, c_end)
                            and board[cell[0]][cell[1]] == 0
                            and digit in cands[cell[0]][cell[1]]
                        }
                        if elims:
                            b_label = box_name(box_index(*r_in))
                            keep_map = {cell: [digit] for cell in (r_in, r_end, c_in, c_end)}
                            return _make_result(
                                move_kind="elimination",
                                strategy_id="two_string_kite",
                                strategy_name="2-String Kite",
                                tier="Tough",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for a 2-String Kite",
                                        "text": f"Follow the two strong links in {row_name(r)} and {col_name(c)} meeting inside {b_label}.",
                                        "highlights": _make_highlights(pattern_cells=[r_in, c_in], pivot_cells=[r_end, c_end]),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Kite Linked on Digit {digit}",
                                        "text": f"Both {cell_name(*r_in)} and {cell_name(*c_in)} sit inside {b_label}, so they cannot both be {digit}. Therefore at least one far end ({cell_name(*r_end)} or {cell_name(*c_end)}) must be {digit}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=[r_in, c_in],
                                            pivot_cells=[r_end, c_end],
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": "Step 3 of 3 · Candidate Elimination",
                                        "text": f"Any cell seeing both {cell_name(*r_end)} and {cell_name(*c_end)} cannot be {digit}: eliminate {format_elim_summary(elims)}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=[r_in, c_in],
                                            pivot_cells=[r_end, c_end],
                                            target_cells=list(elims.keys()),
                                            keep_candidates=keep_map,
                                            eliminate_candidates=elims,
                                        ),
                                    },
                                ],
                                eliminations=elims,
                            )
    return None


def _find_y_wing(board: Board, cands: CandsGrid) -> Optional[dict]:
    bivalue = [(r, c) for r in range(GRID_SIZE) for c in range(GRID_SIZE) if board[r][c] == 0 and len(cands[r][c]) == 2]
    bivalue_set = set(bivalue)

    for pivot in bivalue:
        a, b = sorted(cands[pivot[0]][pivot[1]])
        peer_bi = sorted(PEERS[pivot] & bivalue_set)
        pincers_a = [w for w in peer_bi if a in cands[w[0]][w[1]] and b not in cands[w[0]][w[1]]]
        pincers_b = [w for w in peer_bi if b in cands[w[0]][w[1]] and a not in cands[w[0]][w[1]]]
        for w1 in pincers_a:
            c_digit = next(iter(cands[w1[0]][w1[1]] - {a}))
            for w2 in pincers_b:
                if cands[w2[0]][w2[1]] != {b, c_digit}:
                    continue
                common_peers = PEERS[w1] & PEERS[w2]
                elims = {
                    cell: {c_digit}
                    for cell in sorted(common_peers)
                    if cell not in (pivot, w1, w2)
                    and board[cell[0]][cell[1]] == 0
                    and c_digit in cands[cell[0]][cell[1]]
                }
                if elims:
                    keep_map = {
                        pivot: [a, b],
                        w1: [a, c_digit],
                        w2: [b, c_digit],
                    }
                    return _make_result(
                        move_kind="elimination",
                        strategy_id="y_wing",
                        strategy_name="Y-Wing",
                        tier="Tough",
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": "Step 1 of 3 · Look for a Y-Wing",
                                "text": f"Examine bi-value hinge {cell_name(*pivot)} together with pincers {cell_name(*w1)} and {cell_name(*w2)}.",
                                "highlights": _make_highlights(pivot_cells=[pivot], pattern_cells=[w1, w2]),
                            },
                            {
                                "title": f"Step 2 of 3 · How the Wing Forces Digit {c_digit}",
                                "text": f"Hinge {cell_name(*pivot)} is {format_digits([a, b])}. If {cell_name(*pivot)} is {a}, pincer {cell_name(*w1)} ({format_digits([a, c_digit])}) must be {c_digit}; if {cell_name(*pivot)} is {b}, pincer {cell_name(*w2)} ({format_digits([b, c_digit])}) must be {c_digit}.",
                                "highlights": _make_highlights(
                                    pivot_cells=[pivot],
                                    pattern_cells=[w1, w2],
                                    keep_candidates=keep_map,
                                ),
                            },
                            {
                                "title": "Step 3 of 3 · Candidate Elimination",
                                "text": f"Either {cell_name(*w1)} or {cell_name(*w2)} must be {c_digit}, so eliminate {format_elim_summary(elims)}.",
                                "highlights": _make_highlights(
                                    pivot_cells=[pivot],
                                    pattern_cells=[w1, w2],
                                    target_cells=list(elims.keys()),
                                    keep_candidates=keep_map,
                                    eliminate_candidates=elims,
                                ),
                            },
                        ],
                        eliminations=elims,
                    )
    return None


def _find_xyz_wing(board: Board, cands: CandsGrid) -> Optional[dict]:
    bivalue_set = {(r, c) for r in range(GRID_SIZE) for c in range(GRID_SIZE) if board[r][c] == 0 and len(cands[r][c]) == 2}
    trivalue = [(r, c) for r in range(GRID_SIZE) for c in range(GRID_SIZE) if board[r][c] == 0 and len(cands[r][c]) == 3]

    for pivot in trivalue:
        p_digits = cands[pivot[0]][pivot[1]]
        peer_bi = [w for w in sorted(PEERS[pivot] & bivalue_set) if cands[w[0]][w[1]].issubset(p_digits)]
        for w1, w2 in combinations(peer_bi, 2):
            c1 = cands[w1[0]][w1[1]]
            c2 = cands[w2[0]][w2[1]]
            if c1 == c2:
                continue
            shared = c1 & c2
            if len(shared) != 1 or (c1 | c2) != p_digits:
                continue
            z = next(iter(shared))
            common_peers = PEERS[pivot] & PEERS[w1] & PEERS[w2]
            elims = {
                cell: {z}
                for cell in sorted(common_peers)
                if cell not in (pivot, w1, w2)
                and board[cell[0]][cell[1]] == 0
                and z in cands[cell[0]][cell[1]]
            }
            if elims:
                keep_map = {
                    pivot: sorted(p_digits),
                    w1: sorted(c1),
                    w2: sorted(c2),
                }
                return _make_result(
                    move_kind="elimination",
                    strategy_id="xyz_wing",
                    strategy_name="XYZ-Wing",
                    tier="Tough",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for an XYZ-Wing",
                            "text": f"Examine 3-candidate hinge {cell_name(*pivot)} with bi-value pincers {cell_name(*w1)} and {cell_name(*w2)}.",
                            "highlights": _make_highlights(pivot_cells=[pivot], pattern_cells=[w1, w2]),
                        },
                        {
                            "title": f"Step 2 of 3 · All Three Cells Share Digit {z}",
                            "text": f"Hinge {cell_name(*pivot)} ({format_digits(p_digits)}) sees {cell_name(*w1)} ({format_digits(c1)}) and {cell_name(*w2)} ({format_digits(c2)}). No matter which digit {cell_name(*pivot)} takes, one of these three cells must be {z}.",
                            "highlights": _make_highlights(
                                pivot_cells=[pivot],
                                pattern_cells=[w1, w2],
                                keep_candidates=keep_map,
                            ),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Any cell seeing all three ({cell_name(*pivot)}, {cell_name(*w1)}, and {cell_name(*w2)}) cannot be {z}: eliminate {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pivot_cells=[pivot],
                                pattern_cells=[w1, w2],
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


def _find_w_wing(board: Board, cands: CandsGrid) -> Optional[dict]:
    bivalue = [(r, c) for r in range(GRID_SIZE) for c in range(GRID_SIZE) if board[r][c] == 0 and len(cands[r][c]) == 2]
    # Precompute all conjugate pairs per digit
    strong_links: Dict[int, List[Tuple[str, Cell, Cell]]] = {d: [] for d in range(1, 10)}
    for _, _, unit_label, cells in ALL_UNITS:
        for d in range(1, 10):
            spots = [(r, c) for r, c in cells if board[r][c] == 0 and d in cands[r][c]]
            if len(spots) == 2:
                strong_links[d].append((unit_label, spots[0], spots[1]))

    for u1, u2 in combinations(bivalue, 2):
        if u2 in PEERS[u1] or cands[u1[0]][u1[1]] != cands[u2[0]][u2[1]]:
            continue
        a, b = sorted(cands[u1[0]][u1[1]])
        common_peers = PEERS[u1] & PEERS[u2]
        for link_d, elim_d in ((a, b), (b, a)):
            targets = [
                cell for cell in sorted(common_peers)
                if board[cell[0]][cell[1]] == 0 and elim_d in cands[cell[0]][cell[1]]
            ]
            if not targets:
                continue
            for unit_label, l1, l2 in strong_links[link_d]:
                if l1 in (u1, u2) or l2 in (u1, u2):
                    continue
                if (l1 in PEERS[u1] and l2 in PEERS[u2]) or (l2 in PEERS[u1] and l1 in PEERS[u2]):
                    elims = {cell: {elim_d} for cell in targets}
                    keep_map = {
                        u1: [a, b],
                        u2: [a, b],
                        l1: [link_d],
                        l2: [link_d],
                    }
                    return _make_result(
                        move_kind="elimination",
                        strategy_id="w_wing",
                        strategy_name="W-Wing",
                        tier="Tough",
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": "Step 1 of 3 · Look for a W-Wing",
                                "text": f"Notice the matching bi-value pair at {cell_name(*u1)} and {cell_name(*u2)}, linked via {unit_label}.",
                                "highlights": _make_highlights(pivot_cells=[u1, u2], pattern_cells=[l1, l2]),
                            },
                            {
                                "title": f"Step 2 of 3 · Strong Link on {link_d} in {unit_label}",
                                "text": f"In {unit_label}, digit {link_d} must go in either {cell_name(*l1)} or {cell_name(*l2)}, which eliminates {link_d} from either {cell_name(*u1)} or {cell_name(*u2)} — forcing at least one of them to be {elim_d}.",
                                "highlights": _make_highlights(
                                    pivot_cells=[u1, u2],
                                    pattern_cells=[l1, l2],
                                    keep_candidates=keep_map,
                                ),
                            },
                            {
                                "title": "Step 3 of 3 · Candidate Elimination",
                                "text": f"Because either {cell_name(*u1)} or {cell_name(*u2)} must be {elim_d}, eliminate {format_elim_summary(elims)}.",
                                "highlights": _make_highlights(
                                    pivot_cells=[u1, u2],
                                    pattern_cells=[l1, l2],
                                    target_cells=targets,
                                    keep_candidates=keep_map,
                                    eliminate_candidates=elims,
                                ),
                            },
                        ],
                        eliminations=elims,
                    )
    return None


def _find_empty_rectangle(board: Board, cands: CandsGrid) -> Optional[dict]:
    for digit in range(1, 10):
        for b_idx, box_cells in enumerate(BOX_UNITS):
            box_d = [(r, c) for r, c in box_cells if board[r][c] == 0 and digit in cands[r][c]]
            if len(box_d) < 2:
                continue
            br, bc = (b_idx // 3) * 3, (b_idx % 3) * 3
            for r_er in range(br, br + 3):
                for c_er in range(bc, bc + 3):
                    if not all(r == r_er or c == c_er for r, c in box_d):
                        continue
                    if not (any(r == r_er and c != c_er for r, c in box_d) and any(c == c_er and r != r_er for r, c in box_d)):
                        continue

                    # Pair with a conjugate column outside Box b_idx
                    for c2 in range(GRID_SIZE):
                        if bc <= c2 < bc + 3:
                            continue
                        col_d = [(r, c2) for r in range(GRID_SIZE) if board[r][c2] == 0 and digit in cands[r][c2]]
                        if len(col_d) == 2 and (r_er, c2) in col_d:
                            other = col_d[1] if col_d[0] == (r_er, c2) else col_d[0]
                            r2 = other[0]
                            if br <= r2 < br + 3:
                                continue
                            target = (r2, c_er)
                            if board[target[0]][target[1]] == 0 and digit in cands[target[0]][target[1]]:
                                elims = {target: {digit}}
                                keep_map = {cell: [digit] for cell in box_d + list(col_d)}
                                return _make_result(
                                    move_kind="elimination",
                                    strategy_id="empty_rectangle",
                                    strategy_name="Empty Rectangle",
                                    tier="Tough",
                                    needs_pencil_marks=True,
                                    stages=[
                                        {
                                            "title": "Step 1 of 3 · Look for an Empty Rectangle",
                                            "text": f"Examine {box_name(b_idx)} together with the strong link in {col_name(c2)}.",
                                            "highlights": _make_highlights(pattern_cells=box_d, pivot_cells=col_d),
                                        },
                                        {
                                            "title": f"Step 2 of 3 · Empty Rectangle on Digit {digit}",
                                            "text": f"In {box_name(b_idx)}, every candidate {digit} lies on {row_name(r_er)} or {col_name(c_er)}, while in {col_name(c2)} digit {digit} only appears at {format_cells(col_d)}. Placing {digit} at {cell_name(*target)} would force {cell_name(r_er, c2)} to be {digit}, wiping out every possible spot for {digit} inside {box_name(b_idx)}.",
                                            "highlights": _make_highlights(
                                                pattern_cells=box_d,
                                                pivot_cells=col_d,
                                                keep_candidates=keep_map,
                                            ),
                                        },
                                        {
                                            "title": "Step 3 of 3 · Candidate Elimination",
                                            "text": f"To avoid leaving {box_name(b_idx)} with no spot for {digit}, eliminate {format_elim_summary(elims)}.",
                                            "highlights": _make_highlights(
                                                pattern_cells=box_d,
                                                pivot_cells=col_d,
                                                target_cells=[target],
                                                keep_candidates=keep_map,
                                                eliminate_candidates=elims,
                                            ),
                                        },
                                    ],
                                    eliminations=elims,
                                )

                    # Pair with a conjugate row outside Box b_idx
                    for r2 in range(GRID_SIZE):
                        if br <= r2 < br + 3:
                            continue
                        row_d = [(r2, c) for c in range(GRID_SIZE) if board[r2][c] == 0 and digit in cands[r2][c]]
                        if len(row_d) == 2 and (r2, c_er) in row_d:
                            other = row_d[1] if row_d[0] == (r2, c_er) else row_d[0]
                            c2 = other[1]
                            if bc <= c2 < bc + 3:
                                continue
                            target = (r_er, c2)
                            if board[target[0]][target[1]] == 0 and digit in cands[target[0]][target[1]]:
                                elims = {target: {digit}}
                                keep_map = {cell: [digit] for cell in box_d + list(row_d)}
                                return _make_result(
                                    move_kind="elimination",
                                    strategy_id="empty_rectangle",
                                    strategy_name="Empty Rectangle",
                                    tier="Tough",
                                    needs_pencil_marks=True,
                                    stages=[
                                        {
                                            "title": "Step 1 of 3 · Look for an Empty Rectangle",
                                            "text": f"Examine {box_name(b_idx)} together with the strong link in {row_name(r2)}.",
                                            "highlights": _make_highlights(pattern_cells=box_d, pivot_cells=row_d),
                                        },
                                        {
                                            "title": f"Step 2 of 3 · Empty Rectangle on Digit {digit}",
                                            "text": f"In {box_name(b_idx)}, every candidate {digit} lies on {row_name(r_er)} or {col_name(c_er)}, while in {row_name(r2)} digit {digit} only appears at {format_cells(row_d)}. Placing {digit} at {cell_name(*target)} would force {cell_name(r2, c_er)} to be {digit}, wiping out every possible spot for {digit} inside {box_name(b_idx)}.",
                                            "highlights": _make_highlights(
                                                pattern_cells=box_d,
                                                pivot_cells=row_d,
                                                keep_candidates=keep_map,
                                            ),
                                        },
                                        {
                                            "title": "Step 3 of 3 · Candidate Elimination",
                                            "text": f"To avoid leaving {box_name(b_idx)} with no spot for {digit}, eliminate {format_elim_summary(elims)}.",
                                            "highlights": _make_highlights(
                                                pattern_cells=box_d,
                                                pivot_cells=row_d,
                                                target_cells=[target],
                                                keep_candidates=keep_map,
                                                eliminate_candidates=elims,
                                            ),
                                        },
                                    ],
                                    eliminations=elims,
                                )
    return None


def _find_simple_colouring(board: Board, cands: CandsGrid) -> Optional[dict]:
    for digit in range(1, 10):
        adj: Dict[Cell, Set[Cell]] = {}
        for _, _, _, cells in ALL_UNITS:
            spots = [(r, c) for r, c in cells if board[r][c] == 0 and digit in cands[r][c]]
            if len(spots) == 2:
                u, v = spots
                adj.setdefault(u, set()).add(v)
                adj.setdefault(v, set()).add(u)

        visited: Set[Cell] = set()
        for start in sorted(adj):
            if start in visited:
                continue
            color: Dict[Cell, int] = {start: 0}
            queue = deque([start])
            visited.add(start)
            while queue:
                cur = queue.popleft()
                for nxt in sorted(adj[cur]):
                    if nxt not in visited:
                        visited.add(nxt)
                        color[nxt] = 1 - color[cur]
                        queue.append(nxt)

            if len(color) < 3:
                continue

            group0 = sorted(cell for cell, col in color.items() if col == 0)
            group1 = sorted(cell for cell, col in color.items() if col == 1)

            # Rule 2 (Twice in a Unit / Color Trap)
            for bad_group, good_group in ((group0, group1), (group1, group0)):
                clash_pair: Optional[Tuple[Cell, Cell]] = None
                for u, v in combinations(bad_group, 2):
                    if v in PEERS[u]:
                        clash_pair = (u, v)
                        break
                if clash_pair is not None:
                    elims = {cell: {digit} for cell in bad_group}
                    keep_map = {cell: [digit] for cell in good_group}
                    return _make_result(
                        move_kind="elimination",
                        strategy_id="simple_colouring_trap",
                        strategy_name="Simple Colouring (Twice in a Unit)",
                        tier="Tough",
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": "Step 1 of 3 · Look for Simple Colouring",
                                "text": f"Follow the chain of conjugate pairs on digit {digit} across {format_cells(group0 + group1)}.",
                                "highlights": _make_highlights(pattern_cells=good_group, pivot_cells=bad_group),
                            },
                            {
                                "title": f"Step 2 of 3 · Same-Color Clash on Digit {digit}",
                                "text": f"Alternating two colors along strong links for {digit} puts {cell_name(*clash_pair[0])} and {cell_name(*clash_pair[1])} in the same color — yet they see each other, so that entire color must be false.",
                                "highlights": _make_highlights(
                                    pattern_cells=good_group,
                                    pivot_cells=bad_group,
                                    keep_candidates=keep_map,
                                ),
                            },
                            {
                                "title": "Step 3 of 3 · Candidate Elimination",
                                "text": f"Eliminate the false color: remove {format_elim_summary(elims)}.",
                                "highlights": _make_highlights(
                                    pattern_cells=good_group,
                                    target_cells=bad_group,
                                    keep_candidates=keep_map,
                                    eliminate_candidates=elims,
                                ),
                            },
                        ],
                        eliminations=elims,
                    )

            # Rule 4 (Two Colors Elsewhere / Color Wrap)
            elims: Dict[Cell, Set[int]] = {}
            for r in range(GRID_SIZE):
                for c in range(GRID_SIZE):
                    cell = (r, c)
                    if cell in color or board[r][c] != 0 or digit not in cands[r][c]:
                        continue
                    sees0 = any(n in PEERS[cell] for n in group0)
                    sees1 = any(n in PEERS[cell] for n in group1)
                    if sees0 and sees1:
                        elims[cell] = {digit}
            if elims:
                keep_map = {cell: [digit] for cell in group0 + group1}
                return _make_result(
                    move_kind="elimination",
                    strategy_id="simple_colouring_wrap",
                    strategy_name="Simple Colouring (Two Colors Elsewhere)",
                    tier="Tough",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for Simple Colouring",
                            "text": f"Trace the alternating strong-link chain on digit {digit} ({format_cells(group0 + group1)}).",
                            "highlights": _make_highlights(pattern_cells=group0, pivot_cells=group1),
                        },
                        {
                            "title": f"Step 2 of 3 · Two Alternating Color Sets for {digit}",
                            "text": f"Either every cell in {format_cells(group0)} is {digit}, or every cell in {format_cells(group1)} is {digit}. Look for an outside cell seeing both colors.",
                            "highlights": _make_highlights(
                                pattern_cells=group0,
                                pivot_cells=group1,
                                keep_candidates=keep_map,
                            ),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Because {format_cells(list(elims.keys()))} sees both color sets, eliminate {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=group0,
                                pivot_cells=group1,
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


# ---------------------------------------------------------------------------
# Tier 3 — Diabolical Strategies (UR 3/5/6, Hidden UR, Jellyfish, Finned X-Wing,
# X-Cycles, XY-Chain, 3D Medusa, WXYZ-Wing)
# ---------------------------------------------------------------------------

def _find_unique_rectangle_diabolical(
    board: Board,
    cands: CandsGrid,
    has_unique_solution: bool,
) -> Optional[dict]:
    if not has_unique_solution:
        return None
    for r1, r2 in combinations(range(GRID_SIZE), 2):
        for c1, c2 in combinations(range(GRID_SIZE), 2):
            rect = [(r1, c1), (r1, c2), (r2, c1), (r2, c2)]
            if any(board[r][c] != 0 for r, c in rect):
                continue
            if len({box_index(r, c) for r, c in rect}) != 2:
                continue
            candidate_pairs = sorted({
                tuple(sorted(cands[r][c]))
                for r, c in rect
                if len(cands[r][c]) == 2
            })
            if not candidate_pairs:
                continue
            rect_set = set(rect)

            for a, b in candidate_pairs:
                pair = {a, b}
                floor = [cell for cell in rect if cands[cell[0]][cell[1]] == pair]
                roof = [cell for cell in rect if cands[cell[0]][cell[1]] != pair]
                if not floor or not roof:
                    continue

                # UR Type 3: 2 floor == {a, b}, 2 roof sharing a house form a virtual Naked Subset with peers
                if len(floor) == 2 and len(roof) == 2:
                    r_a, r_b = roof
                    if (cands[r_a[0]][r_a[1]] & pair) and (cands[r_b[0]][r_b[1]] & pair):
                        extra = (cands[r_a[0]][r_a[1]] | cands[r_b[0]][r_b[1]]) - pair
                        if 2 <= len(extra) <= 4:
                            shared_houses = []
                            if r_a[0] == r_b[0]:
                                shared_houses.append((row_name(r_a[0]), ROW_UNITS[r_a[0]]))
                            if r_a[1] == r_b[1]:
                                shared_houses.append((col_name(r_a[1]), COL_UNITS[r_a[1]]))
                            if box_index(*r_a) == box_index(*r_b):
                                shared_houses.append((box_name(box_index(*r_a)), BOX_UNITS[box_index(*r_a)]))

                            for h_label, h_cells in shared_houses:
                                for k in range(len(extra), 5):
                                    eligible_partners = [
                                        cell for cell in h_cells
                                        if cell not in rect_set
                                        and board[cell[0]][cell[1]] == 0
                                        and 2 <= len(cands[cell[0]][cell[1]]) <= k
                                        and cands[cell[0]][cell[1]].isdisjoint(pair)
                                    ]
                                    if len(eligible_partners) < k - 1:
                                        continue
                                    for partners in combinations(eligible_partners, k - 1):
                                        union_d = set(extra)
                                        for pr, pc in partners:
                                            union_d |= cands[pr][pc]
                                        if len(union_d) != k:
                                            continue
                                        locked_set = set(roof) | set(partners)
                                        elims: Dict[Cell, Set[int]] = {}
                                        for er, ec in h_cells:
                                            if (er, ec) not in locked_set and board[er][ec] == 0:
                                                rem = cands[er][ec] & union_d
                                                if rem:
                                                    elims[(er, ec)] = rem
                                        if elims:
                                            keep_map: Dict[Cell, Sequence[int]] = {cell: [a, b] for cell in floor}
                                            for rc in roof:
                                                ext_rc = sorted(cands[rc[0]][rc[1]] & union_d)
                                                if ext_rc:
                                                    keep_map[rc] = ext_rc
                                            for p_cell in partners:
                                                keep_map[p_cell] = sorted(cands[p_cell[0]][p_cell[1]])
                                            return _make_result(
                                                move_kind="elimination",
                                                strategy_id="unique_rectangle_3",
                                                strategy_name="Unique Rectangle (Type 3)",
                                                tier="Diabolical",
                                                needs_pencil_marks=True,
                                                stages=[
                                                    {
                                                        "title": "Step 1 of 3 · Look for a Unique Rectangle (Type 3)",
                                                        "text": f"Examine rectangle {format_cells(rect)} together with partner cell(s) {format_cells(partners)} in {h_label}.",
                                                        "highlights": _make_highlights(
                                                            pattern_cells=floor,
                                                            pivot_cells=roof,
                                                            secondary_cells=partners,
                                                        ),
                                                    },
                                                    {
                                                        "title": f"Step 2 of 3 · Virtual Subset {format_digits(union_d)} in {h_label}",
                                                        "text": f"To avoid a deadly {format_digits(pair)} rectangle, roof {format_cells(roof)} must hold at least one digit of {format_digits(extra)}. Combined with {format_cells(partners)}, they lock {format_digits(union_d)} inside {h_label}.",
                                                        "highlights": _make_highlights(
                                                            pattern_cells=floor + list(partners),
                                                            pivot_cells=roof,
                                                            keep_candidates=keep_map,
                                                        ),
                                                    },
                                                    {
                                                        "title": "Step 3 of 3 · Candidate Elimination",
                                                        "text": f"Because {format_digits(union_d)} are locked across {format_cells(roof + list(partners))} in {h_label}, eliminate {format_elim_summary(elims)}.",
                                                        "highlights": _make_highlights(
                                                            pattern_cells=floor + list(partners),
                                                            pivot_cells=roof,
                                                            target_cells=list(elims.keys()),
                                                            keep_candidates=keep_map,
                                                            eliminate_candidates=elims,
                                                        ),
                                                    },
                                                ],
                                                eliminations=elims,
                                            )

                # UR Type 5: 1 or 2 floor == {a, b}, 2 diagonal or 3 roof cells each hold {a, b} + same single x
                if 1 <= len(floor) <= 2 and 2 <= len(roof) <= 3:
                    extras_list = [cands[rc[0]][rc[1]] - pair for rc in roof]
                    if (
                        all(bool(cands[rc[0]][rc[1]] & pair) for rc in roof)
                        and all(len(ex) == 1 for ex in extras_list)
                        and len({next(iter(ex)) for ex in extras_list}) == 1
                    ):
                        x = next(iter(extras_list[0]))
                        common_peers = frozenset.intersection(*(PEERS[rc] for rc in roof))
                        elims = {
                            cell: {x}
                            for cell in sorted(common_peers)
                            if cell not in rect_set and board[cell[0]][cell[1]] == 0 and x in cands[cell[0]][cell[1]]
                        }
                        if elims:
                            keep_map = {cell: [a, b] for cell in floor}
                            for rc in roof:
                                keep_map[rc] = [x]
                            return _make_result(
                                move_kind="elimination",
                                strategy_id="unique_rectangle_5",
                                strategy_name="Unique Rectangle (Type 5)",
                                tier="Diabolical",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for a Unique Rectangle (Type 5)",
                                        "text": f"Examine rectangle {format_cells(rect)} — roof cells {format_cells(roof)} all share the same single extra candidate.",
                                        "highlights": _make_highlights(pattern_cells=floor, pivot_cells=roof),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Extra Candidate {x} Must Appear in Roof",
                                        "text": f"Floor {format_cells(floor)} holds {format_digits(pair)}, while every roof cell ({format_cells(roof)}) adds only candidate {x}. At least one roof cell must take {x} to avoid a deadly swap.",
                                        "highlights": _make_highlights(
                                            pattern_cells=floor,
                                            pivot_cells=roof,
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": "Step 3 of 3 · Candidate Elimination",
                                        "text": f"Any cell seeing all of {format_cells(roof)} cannot be {x}: eliminate {format_elim_summary(elims)}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=floor,
                                            pivot_cells=roof,
                                            target_cells=list(elims.keys()),
                                            keep_candidates=keep_map,
                                            eliminate_candidates=elims,
                                        ),
                                    },
                                ],
                                eliminations=elims,
                            )

                # UR Type 6: 2 diagonal floor == {a, b}, 2 diagonal roof contain {a, b}, strong links in both rows & cols
                if len(floor) == 2 and len(roof) == 2 and floor[0][0] != floor[1][0] and floor[0][1] != floor[1][1]:
                    r_a, r_b = roof
                    if pair.issubset(cands[r_a[0]][r_a[1]]) and pair.issubset(cands[r_b[0]][r_b[1]]):
                        for locked_d, elim_d in ((a, b), (b, a)):
                            lines_clean = True
                            for line in (ROW_UNITS[r1], ROW_UNITS[r2], COL_UNITS[c1], COL_UNITS[c2]):
                                if any(
                                    cell not in rect_set and board[cell[0]][cell[1]] == 0 and locked_d in cands[cell[0]][cell[1]]
                                    for cell in line
                                ):
                                    lines_clean = False
                                    break
                            if lines_clean:
                                elims = {r_a: {locked_d}, r_b: {locked_d}}
                                keep_map = {cell: [a, b] for cell in floor}
                                return _make_result(
                                    move_kind="elimination",
                                    strategy_id="unique_rectangle_6",
                                    strategy_name="Unique Rectangle (Type 6)",
                                    tier="Diabolical",
                                    needs_pencil_marks=True,
                                    stages=[
                                        {
                                            "title": "Step 1 of 3 · Look for a Unique Rectangle (Type 6)",
                                            "text": f"Examine diagonal rectangle {format_cells(rect)} across {row_name(r1)}, {row_name(r2)}, {col_name(c1)}, and {col_name(c2)}.",
                                            "highlights": _make_highlights(pattern_cells=floor, pivot_cells=roof),
                                        },
                                        {
                                            "title": f"Step 2 of 3 · X-Wing Strong Links on {locked_d}",
                                            "text": f"Candidate {locked_d} appears nowhere outside {format_cells(rect)} in those two rows and two columns. Placing {locked_d} in {cell_name(*r_a)} or {cell_name(*r_b)} would force both roof cells to {locked_d} and both floor cells ({format_cells(floor)}) to {elim_d} — a deadly rectangle.",
                                            "highlights": _make_highlights(
                                                pattern_cells=floor,
                                                pivot_cells=roof,
                                                keep_candidates=keep_map,
                                            ),
                                        },
                                        {
                                            "title": "Step 3 of 3 · Candidate Elimination",
                                            "text": f"To prevent the deadly swap, eliminate {format_elim_summary(elims)}.",
                                            "highlights": _make_highlights(
                                                pattern_cells=floor,
                                                target_cells=roof,
                                                keep_candidates=keep_map,
                                                eliminate_candidates=elims,
                                            ),
                                        },
                                    ],
                                    eliminations=elims,
                                )

                # Hidden Unique Rectangles (Types 1 & 2): all 4 corners contain {a, b}
                if all(pair.issubset(cands[r][c]) for r, c in rect):
                    # HUR Type 1: 1+ bi-value corner f, opposite corner d_cell has strong links on strong_d in row & col
                    for f_cell in floor:
                        d_cell = (r1 if f_cell[0] == r2 else r2, c1 if f_cell[1] == c2 else c2)
                        if d_cell in floor:
                            continue
                        dr, dc = d_cell
                        for strong_d, elim_d in ((a, b), (b, a)):
                            row_only_rect = all(
                                cell in rect_set
                                for cell in ROW_UNITS[dr]
                                if board[cell[0]][cell[1]] == 0 and strong_d in cands[cell[0]][cell[1]]
                            )
                            col_only_rect = all(
                                cell in rect_set
                                for cell in COL_UNITS[dc]
                                if board[cell[0]][cell[1]] == 0 and strong_d in cands[cell[0]][cell[1]]
                            )
                            if row_only_rect and col_only_rect:
                                elims = {d_cell: {elim_d}}
                                other_corners = [cell for cell in rect if cell not in (f_cell, d_cell)]
                                keep_map = {f_cell: [a, b], other_corners[0]: [strong_d], other_corners[1]: [strong_d]}
                                return _make_result(
                                    move_kind="elimination",
                                    strategy_id="hidden_unique_rectangle",
                                    strategy_name="Hidden Unique Rectangle",
                                    tier="Diabolical",
                                    needs_pencil_marks=True,
                                    stages=[
                                        {
                                            "title": "Step 1 of 3 · Look for a Hidden Unique Rectangle",
                                            "text": f"Examine rectangle {format_cells(rect)} anchored by bi-value corner {cell_name(*f_cell)} ({format_digits(pair)}).",
                                            "highlights": _make_highlights(pattern_cells=[f_cell] + other_corners, pivot_cells=[d_cell]),
                                        },
                                        {
                                            "title": f"Step 2 of 3 · Strong Links on {strong_d} Lock {cell_name(*d_cell)}",
                                            "text": f"In both {row_name(dr)} and {col_name(dc)}, candidate {strong_d} only appears inside {format_cells(rect)}. If {cell_name(*d_cell)} were {elim_d}, those strong links would force {format_cells(other_corners)} to {strong_d} and {cell_name(*f_cell)} to {elim_d}, creating a deadly rectangle.",
                                            "highlights": _make_highlights(
                                                pattern_cells=[f_cell] + other_corners,
                                                pivot_cells=[d_cell],
                                                keep_candidates=keep_map,
                                            ),
                                        },
                                        {
                                            "title": "Step 3 of 3 · Candidate Elimination",
                                            "text": f"To avoid the hidden deadly rectangle, eliminate {format_elim_summary(elims)}.",
                                            "highlights": _make_highlights(
                                                pattern_cells=[f_cell] + other_corners,
                                                target_cells=[d_cell],
                                                keep_candidates=keep_map,
                                                eliminate_candidates=elims,
                                            ),
                                        },
                                    ],
                                    eliminations=elims,
                                )

                    # HUR Type 2: 2 adjacent floor corners + strong link between one floor & roof corner
                    if len(floor) == 2 and (floor[0][0] == floor[1][0] or floor[0][1] == floor[1][1]):
                        f1, f2 = floor
                        same_row = f1[0] == f2[0]
                        for fl_a, fl_b in ((f1, f2), (f2, f1)):
                            rf_a = next(c for c in roof if (c[1] == fl_a[1] if same_row else c[0] == fl_a[0]))
                            rf_b = next(c for c in roof if c != rf_a)
                            line_cells = COL_UNITS[fl_a[1]] if same_row else ROW_UNITS[fl_a[0]]
                            line_label = col_name(fl_a[1]) if same_row else row_name(fl_a[0])
                            for strong_d, elim_d in ((a, b), (b, a)):
                                spots = [
                                    cell for cell in line_cells
                                    if board[cell[0]][cell[1]] == 0 and strong_d in cands[cell[0]][cell[1]]
                                ]
                                if set(spots) == {fl_a, rf_a}:
                                    elims = {rf_b: {elim_d}}
                                    keep_map = {fl_a: [a, b], fl_b: [a, b], rf_a: [strong_d]}
                                    return _make_result(
                                        move_kind="elimination",
                                        strategy_id="hidden_unique_rectangle",
                                        strategy_name="Hidden Unique Rectangle",
                                        tier="Diabolical",
                                        needs_pencil_marks=True,
                                        stages=[
                                            {
                                                "title": "Step 1 of 3 · Look for a Hidden Unique Rectangle",
                                                "text": f"Examine rectangle {format_cells(rect)} with floor {format_cells(floor)} and the strong link in {line_label}.",
                                                "highlights": _make_highlights(pattern_cells=floor + [rf_a], pivot_cells=[rf_b]),
                                            },
                                            {
                                                "title": f"Step 2 of 3 · Strong Link on {strong_d} in {line_label}",
                                                "text": f"In {line_label}, digit {strong_d} can only go in {cell_name(*fl_a)} or {cell_name(*rf_a)}. If {cell_name(*rf_b)} were {elim_d}, floor {cell_name(*fl_b)} would become {strong_d}, {cell_name(*fl_a)} would become {elim_d}, and {cell_name(*rf_a)} would become {strong_d} — completing a deadly rectangle.",
                                                "highlights": _make_highlights(
                                                    pattern_cells=floor + [rf_a],
                                                    pivot_cells=[rf_b],
                                                    keep_candidates=keep_map,
                                                ),
                                            },
                                            {
                                                "title": "Step 3 of 3 · Candidate Elimination",
                                                "text": f"To preserve a unique solution, eliminate {format_elim_summary(elims)}.",
                                                "highlights": _make_highlights(
                                                    pattern_cells=floor + [rf_a],
                                                    target_cells=[rf_b],
                                                    keep_candidates=keep_map,
                                                    eliminate_candidates=elims,
                                                ),
                                            },
                                        ],
                                        eliminations=elims,
                                    )
    return None


def _find_finned_fish(board: Board, cands: CandsGrid, size: int) -> Optional[dict]:
    """Detects Finned and Sashimi X-Wing (size=2, Diabolical) and Swordfish (size=3, Extreme)."""
    tier = "Diabolical" if size == 2 else "Extreme"
    base_label = "X-Wing" if size == 2 else "Swordfish"
    id_suffix = "x_wing" if size == 2 else "swordfish"

    for digit in range(1, 10):
        # Row-based Finned/Sashimi Fish
        all_rows: Dict[int, Set[int]] = {}
        clean_rows: Dict[int, Set[int]] = {}
        for r in range(GRID_SIZE):
            cols = {c for c in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]}
            if len(cols) >= 2:
                all_rows[r] = cols
                if len(cols) <= size:
                    clean_rows[r] = cols

        if len(clean_rows) >= size - 1 and len(all_rows) >= size:
            for clean_base in combinations(sorted(clean_rows), size - 1):
                cover_cols: Set[int] = set().union(*(clean_rows[r] for r in clean_base))
                if len(cover_cols) != size:
                    continue
                for r_fin in sorted(all_rows):
                    if r_fin in clean_base:
                        continue
                    in_cover = all_rows[r_fin] & cover_cols
                    fins = all_rows[r_fin] - cover_cols
                    if not in_cover or not (1 <= len(fins) <= 2):
                        continue
                    fin_cells = [(r_fin, cf) for cf in sorted(fins)]
                    fin_boxes = {box_index(r, c) for r, c in fin_cells}
                    if len(fin_boxes) != 1:
                        continue
                    b_fin = next(iter(fin_boxes))
                    fin_cover_cols = [c for c in sorted(cover_cols) if box_index(r_fin, c) == b_fin]
                    if not fin_cover_cols:
                        continue
                    base_rows = tuple(sorted(clean_base + (r_fin,)))
                    base_row_set = set(base_rows)
                    elims: Dict[Cell, Set[int]] = {}
                    for tr, tc in BOX_UNITS[b_fin]:
                        if (
                            tr not in base_row_set
                            and tc in cover_cols
                            and board[tr][tc] == 0
                            and digit in cands[tr][tc]
                        ):
                            elims[(tr, tc)] = {digit}
                    if elims:
                        is_sashimi = not any(c in all_rows[r_fin] for c in fin_cover_cols)
                        strat_id = f"{'sashimi' if is_sashimi else 'finned'}_{id_suffix}"
                        strat_name = f"{'Sashimi' if is_sashimi else 'Finned'} {base_label}"
                        fish_cells = [(r, c) for r in base_rows for c in sorted(all_rows[r] & cover_cols)]
                        keep_map = {cell: [digit] for cell in fish_cells + fin_cells}
                        r_desc = format_list([row_name(r) for r in base_rows])
                        c_desc = format_list([col_name(c) for c in sorted(cover_cols)])
                        return _make_result(
                            move_kind="elimination",
                            strategy_id=strat_id,
                            strategy_name=strat_name,
                            tier=tier,
                            needs_pencil_marks=True,
                            stages=[
                                {
                                    "title": f"Step 1 of 3 · Look for a {strat_name}",
                                    "text": f"Check {r_desc} aligned across {c_desc}, with extra fin candidate(s) at {format_cells(fin_cells)} inside {box_name(b_fin)}.",
                                    "highlights": _make_highlights(pattern_cells=fish_cells, pivot_cells=fin_cells),
                                },
                                {
                                    "title": f"Step 2 of 3 · Either the Fin or the {base_label} Holds",
                                    "text": f"On digit {digit}, either fin {format_cells(fin_cells)} is true, or {r_desc} form a locked {base_label} in {c_desc}. Any cell in {box_name(b_fin)} on {c_desc} outside those rows is blocked in both cases.",
                                    "highlights": _make_highlights(
                                        pattern_cells=fish_cells,
                                        pivot_cells=fin_cells,
                                        keep_candidates=keep_map,
                                    ),
                                },
                                {
                                    "title": "Step 3 of 3 · Candidate Elimination",
                                    "text": f"Because both cases rule out digit {digit} inside {box_name(b_fin)} along {c_desc}, eliminate {format_elim_summary(elims)}.",
                                    "highlights": _make_highlights(
                                        pattern_cells=fish_cells,
                                        pivot_cells=fin_cells,
                                        target_cells=list(elims.keys()),
                                        keep_candidates=keep_map,
                                        eliminate_candidates=elims,
                                    ),
                                },
                            ],
                            eliminations=elims,
                        )

        # Column-based Finned/Sashimi Fish
        all_cols: Dict[int, Set[int]] = {}
        clean_cols: Dict[int, Set[int]] = {}
        for c in range(GRID_SIZE):
            rows = {r for r in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]}
            if len(rows) >= 2:
                all_cols[c] = rows
                if len(rows) <= size:
                    clean_cols[c] = rows

        if len(clean_cols) >= size - 1 and len(all_cols) >= size:
            for clean_base in combinations(sorted(clean_cols), size - 1):
                cover_rows: Set[int] = set().union(*(clean_cols[c] for c in clean_base))
                if len(cover_rows) != size:
                    continue
                for c_fin in sorted(all_cols):
                    if c_fin in clean_base:
                        continue
                    in_cover = all_cols[c_fin] & cover_rows
                    fins = all_cols[c_fin] - cover_rows
                    if not in_cover or not (1 <= len(fins) <= 2):
                        continue
                    fin_cells = [(rf, c_fin) for rf in sorted(fins)]
                    fin_boxes = {box_index(r, c) for r, c in fin_cells}
                    if len(fin_boxes) != 1:
                        continue
                    b_fin = next(iter(fin_boxes))
                    fin_cover_rows = [r for r in sorted(cover_rows) if box_index(r, c_fin) == b_fin]
                    if not fin_cover_rows:
                        continue
                    base_cols = tuple(sorted(clean_base + (c_fin,)))
                    base_col_set = set(base_cols)
                    elims = {}
                    for tr, tc in BOX_UNITS[b_fin]:
                        if (
                            tc not in base_col_set
                            and tr in cover_rows
                            and board[tr][tc] == 0
                            and digit in cands[tr][tc]
                        ):
                            elims[(tr, tc)] = {digit}
                    if elims:
                        is_sashimi = not any(r in all_cols[c_fin] for r in fin_cover_rows)
                        strat_id = f"{'sashimi' if is_sashimi else 'finned'}_{id_suffix}"
                        strat_name = f"{'Sashimi' if is_sashimi else 'Finned'} {base_label}"
                        fish_cells = [(r, c) for c in base_cols for r in sorted(all_cols[c] & cover_rows)]
                        keep_map = {cell: [digit] for cell in fish_cells + fin_cells}
                        c_desc = format_list([col_name(c) for c in base_cols])
                        r_desc = format_list([row_name(r) for r in sorted(cover_rows)])
                        return _make_result(
                            move_kind="elimination",
                            strategy_id=strat_id,
                            strategy_name=strat_name,
                            tier=tier,
                            needs_pencil_marks=True,
                            stages=[
                                {
                                    "title": f"Step 1 of 3 · Look for a {strat_name}",
                                    "text": f"Check {c_desc} aligned across {r_desc}, with extra fin candidate(s) at {format_cells(fin_cells)} inside {box_name(b_fin)}.",
                                    "highlights": _make_highlights(pattern_cells=fish_cells, pivot_cells=fin_cells),
                                },
                                {
                                    "title": f"Step 2 of 3 · Either the Fin or the {base_label} Holds",
                                    "text": f"On digit {digit}, either fin {format_cells(fin_cells)} is true, or {c_desc} form a locked {base_label} in {r_desc}. Any cell in {box_name(b_fin)} on {r_desc} outside those columns is blocked in both cases.",
                                    "highlights": _make_highlights(
                                        pattern_cells=fish_cells,
                                        pivot_cells=fin_cells,
                                        keep_candidates=keep_map,
                                    ),
                                },
                                {
                                    "title": "Step 3 of 3 · Candidate Elimination",
                                    "text": f"Because both cases rule out digit {digit} inside {box_name(b_fin)} along {r_desc}, eliminate {format_elim_summary(elims)}.",
                                    "highlights": _make_highlights(
                                        pattern_cells=fish_cells,
                                        pivot_cells=fin_cells,
                                        target_cells=list(elims.keys()),
                                        keep_candidates=keep_map,
                                        eliminate_candidates=elims,
                                    ),
                                },
                            ],
                            eliminations=elims,
                        )
    return None


def _find_x_cycle(board: Board, cands: CandsGrid, max_nodes: int = 10) -> Optional[dict]:
    """Single-digit X-Cycles / Nice Loops: Rule 1 (Continuous), Rule 2 (Strong-Strong), Rule 3 (Weak-Weak)."""
    max_expansions = 10_000

    for digit in range(1, 10):
        nodes = [(r, c) for r in range(GRID_SIZE) for c in range(GRID_SIZE) if board[r][c] == 0 and digit in cands[r][c]]
        if len(nodes) < 4:
            continue
        node_set = set(nodes)
        strong_adj: Dict[Cell, Set[Cell]] = {u: set() for u in nodes}
        for _, _, _, cells in ALL_UNITS:
            spots = [(r, c) for r, c in cells if board[r][c] == 0 and digit in cands[r][c]]
            if len(spots) == 2:
                u, v = spots
                strong_adj[u].add(v)
                strong_adj[v].add(u)

        strong_starts = [u for u in nodes if strong_adj[u]]
        if len(strong_starts) < 4:
            continue
        weak_adj: Dict[Cell, List[Cell]] = {u: sorted(PEERS[u] & node_set) for u in nodes}
        strong_sorted: Dict[Cell, List[Cell]] = {u: sorted(strong_adj[u]) for u in nodes}

        # Frontier items: (path, last_was_strong) starting from every strong link
        frontier: List[Tuple[Tuple[Cell, ...], bool]] = [
            ((u, v), True) for u in strong_starts for v in strong_sorted[u]
        ]
        visit_counts: Dict[Tuple[Cell, Cell, bool], int] = {}
        expansions = 0

        for depth in range(2, max_nodes + 1):
            next_frontier: List[Tuple[Tuple[Cell, ...], bool]] = []
            # Pass A: Check direct placements (Rule 2) and continuous loops (Rule 1) before weaker Rule 3 chains
            if depth >= 4 and depth % 2 == 0:
                for path, last_was_strong in frontier:
                    if not last_was_strong:
                        continue
                    start, last = path[0], path[-1]
                    # Rule 2: Odd loop (depth + 1) where two strong links meet at `start` -> direct placement!
                    for nxt in weak_adj[last]:
                        if nxt not in path and start in strong_adj[nxt]:
                            full_loop = path + (nxt,)
                            loop_len = len(full_loop)
                            keep_map = {cell: [digit] for cell in full_loop}
                            chain_str = " ".join(
                                (f"{cell_name(*full_loop[i])} =" if i % 2 == 0 else f"{cell_name(*full_loop[i])} —")
                                for i in range(loop_len)
                            ) + f" {cell_name(*start)}"
                            return _make_result(
                                move_kind="placement",
                                strategy_id="x_cycle_strong",
                                strategy_name="X-Cycle (Strong Discontinuity)",
                                tier="Diabolical",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for a Discontinuous X-Cycle",
                                        "text": f"Trace the {loop_len}-cell alternating loop on digit {digit} meeting back at {cell_name(*start)}.",
                                        "highlights": _make_highlights(pivot_cells=[start], pattern_cells=list(full_loop[1:])),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Two Strong Links Meet at {cell_name(*start)}",
                                        "text": f"Along {chain_str}, assuming {cell_name(*start)} is NOT {digit} forces {cell_name(*nxt)} not to be {digit}, which via the closing strong link forces {cell_name(*start)} back to {digit}.",
                                        "highlights": _make_highlights(
                                            pivot_cells=[start],
                                            pattern_cells=list(full_loop[1:]),
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": f"Step 3 of 3 · Place {digit} in {cell_name(*start)}",
                                        "text": f"Because two strong links converge on {cell_name(*start)}, {cell_name(*start)} must be {digit}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=list(full_loop[1:]),
                                            target_cells=[start],
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                ],
                                placements=[(start, digit)],
                            )

            for path, last_was_strong in frontier:
                start, last = path[0], path[-1]
                if last_was_strong:
                    # Rule 1: Even alternating loop closing with a weak link back to start
                    if depth >= 4 and depth % 2 == 0 and start in PEERS[last]:
                        path_set = set(path)
                        elims: Dict[Cell, Set[int]] = {}
                        for i in range(1, depth, 2):
                            w1 = path[i]
                            w2 = path[(i + 1) % depth]
                            for t in sorted(PEERS[w1] & PEERS[w2]):
                                if t not in path_set and board[t[0]][t[1]] == 0 and digit in cands[t[0]][t[1]]:
                                    elims[t] = {digit}
                        if elims:
                            even_cells = list(path[0::2])
                            odd_cells = list(path[1::2])
                            keep_map = {cell: [digit] for cell in path}
                            loop_str = " ".join(
                                f"{cell_name(*path[i])} =" if i % 2 == 0 else f"{cell_name(*path[i])} —"
                                for i in range(depth)
                            ) + f" {cell_name(*path[0])}"
                            return _make_result(
                                move_kind="elimination",
                                strategy_id="x_cycle_continuous",
                                strategy_name="X-Cycle (Continuous Loop)",
                                tier="Diabolical",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for a Continuous X-Cycle",
                                        "text": f"Trace the closed {depth}-cell alternating loop on digit {digit} through {format_cells(path)}.",
                                        "highlights": _make_highlights(pattern_cells=even_cells, pivot_cells=odd_cells),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Weak Links Become Strong on Digit {digit}",
                                        "text": f"Because the loop ({loop_str}) alternates perfectly between strong and weak links on {digit}, one of the two alternating cell sets must hold {digit} — locking every weak-link house along the loop.",
                                        "highlights": _make_highlights(
                                            pattern_cells=even_cells,
                                            pivot_cells=odd_cells,
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": "Step 3 of 3 · Candidate Elimination",
                                        "text": f"Any external cell seeing both ends of a weak link in the loop cannot be {digit}: eliminate {format_elim_summary(elims)}.",
                                        "highlights": _make_highlights(
                                            pattern_cells=even_cells,
                                            pivot_cells=odd_cells,
                                            target_cells=list(elims.keys()),
                                            keep_candidates=keep_map,
                                            eliminate_candidates=elims,
                                        ),
                                    },
                                ],
                                eliminations=elims,
                            )

                    # Rule 3: Even-length open strong-to-strong chain (weak-weak discontinuity at common peers)
                    if depth >= 4 and depth % 2 == 0:
                        path_set = set(path)
                        elims = {
                            t: {digit}
                            for t in sorted(PEERS[start] & PEERS[last])
                            if t not in path_set and board[t[0]][t[1]] == 0 and digit in cands[t[0]][t[1]]
                        }
                        if elims:
                            keep_map = {cell: [digit] for cell in path}
                            chain_str = " ".join(
                                (f"{cell_name(*path[i])} =" if i % 2 == 0 else f"{cell_name(*path[i])} —")
                                if i < depth - 1 else cell_name(*path[i])
                                for i in range(depth)
                            )
                            return _make_result(
                                move_kind="elimination",
                                strategy_id="x_cycle_weak",
                                strategy_name="X-Cycle (Weak Discontinuity)",
                                tier="Diabolical",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for an X-Cycle (X-Chain)",
                                        "text": f"Trace the {depth}-cell alternating chain on digit {digit} from {cell_name(*start)} to {cell_name(*last)}.",
                                        "highlights": _make_highlights(pivot_cells=[start, last], pattern_cells=list(path[1:-1])),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Chain Forces {digit} at an Endpoint",
                                        "text": f"Following {chain_str}: if {cell_name(*start)} is not {digit}, the alternating strong/weak links force {cell_name(*last)} to be {digit}. Either way, at least one endpoint holds {digit}.",
                                        "highlights": _make_highlights(
                                            pivot_cells=[start, last],
                                            pattern_cells=list(path[1:-1]),
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": "Step 3 of 3 · Candidate Elimination",
                                        "text": f"Any cell seeing both {cell_name(*start)} and {cell_name(*last)} creates a weak-weak contradiction: eliminate {format_elim_summary(elims)}.",
                                        "highlights": _make_highlights(
                                            pivot_cells=[start, last],
                                            pattern_cells=list(path[1:-1]),
                                            target_cells=list(elims.keys()),
                                            keep_candidates=keep_map,
                                            eliminate_candidates=elims,
                                        ),
                                    },
                                ],
                                eliminations=elims,
                            )

                    # Expand via a weak link
                    if depth < max_nodes:
                        for nxt in weak_adj[last]:
                            if nxt in path:
                                continue
                            expansions += 1
                            if expansions > max_expansions:
                                break
                            vkey = (start, nxt, False)
                            cnt = visit_counts.get(vkey, 0)
                            if cnt < 2:
                                visit_counts[vkey] = cnt + 1
                                next_frontier.append((path + (nxt,), False))
                else:
                    # Expand via a strong link
                    if depth < max_nodes:
                        for nxt in strong_sorted[last]:
                            if nxt in path:
                                continue
                            expansions += 1
                            if expansions > max_expansions:
                                break
                            vkey = (start, nxt, True)
                            cnt = visit_counts.get(vkey, 0)
                            if cnt < 2:
                                visit_counts[vkey] = cnt + 1
                                next_frontier.append((path + (nxt,), True))

                if expansions > max_expansions:
                    break
            if expansions > max_expansions or not next_frontier:
                break
            frontier = next_frontier
    return None


def _find_3d_medusa(board: Board, cands: CandsGrid) -> Optional[dict]:
    """Multi-digit 2-coloring across bi-value cells and bi-local house links (SudokuWiki Rules 1-6)."""
    Lit = Tuple[int, int, int]
    adj: Dict[Lit, Set[Lit]] = {}

    # Bi-value cell strong links
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0 and len(cands[r][c]) == 2:
                d1, d2 = sorted(cands[r][c])
                u, v = (r, c, d1), (r, c, d2)
                adj.setdefault(u, set()).add(v)
                adj.setdefault(v, set()).add(u)

    # Bi-local house strong links
    for _, _, _, cells in ALL_UNITS:
        for d in range(1, 10):
            spots = [(r, c) for r, c in cells if board[r][c] == 0 and d in cands[r][c]]
            if len(spots) == 2:
                u, v = (spots[0][0], spots[0][1], d), (spots[1][0], spots[1][1], d)
                adj.setdefault(u, set()).add(v)
                adj.setdefault(v, set()).add(u)

    def _lits_to_map(lits: Sequence[Lit]) -> Dict[Cell, List[int]]:
        out: Dict[Cell, List[int]] = {}
        for r, c, d in sorted(set(lits)):
            out.setdefault((r, c), []).append(d)
        return out

    visited: Set[Lit] = set()
    for start in sorted(adj):
        if start in visited:
            continue
        color: Dict[Lit, int] = {start: 0}
        queue: Deque[Lit] = deque([start])
        visited.add(start)
        bipartite = True
        while queue:
            cur = queue.popleft()
            for nxt in sorted(adj[cur]):
                if nxt not in color:
                    color[nxt] = 1 - color[cur]
                    visited.add(nxt)
                    queue.append(nxt)
                elif color[nxt] == color[cur]:
                    bipartite = False
        if not bipartite or len(color) < 3:
            continue
        if len({d for _, _, d in color}) < 2:
            # Single-digit components belong to Simple Colouring
            continue

        group0 = sorted(lit for lit, col in color.items() if col == 0)
        group1 = sorted(lit for lit, col in color.items() if col == 1)
        cells0 = sorted({(r, c) for r, c, _ in group0})
        cells1 = sorted({(r, c) for r, c, _ in group1})

        # Rule 1 (Twice in a Cell) & Rule 2 (Twice in a Unit) -> eliminate entire bad_group
        for bad_group, good_group in ((group0, group1), (group1, group0)):
            seen_cell: Dict[Cell, int] = {}
            clash_desc: Optional[str] = None
            rule_title = ""
            for r, c, d in bad_group:
                if (r, c) in seen_cell:
                    clash_desc = f"cell {cell_name(r, c)} gets two same-colored candidates ({seen_cell[(r, c)]} and {d})"
                    rule_title = "Rule 1: Twice in a Cell"
                    break
                seen_cell[(r, c)] = d
            if clash_desc is None:
                for (r1, c1, d1), (r2, c2, d2) in combinations(bad_group, 2):
                    if d1 == d2 and (r2, c2) in PEERS[(r1, c1)]:
                        clash_desc = f"{cell_name(r1, c1)} and {cell_name(r2, c2)} share a unit with same-colored digit {d1}"
                        rule_title = "Rule 2: Twice in a Unit"
                        break
            if clash_desc is not None:
                elims: Dict[Cell, Set[int]] = {}
                for r, c, d in bad_group:
                    elims.setdefault((r, c), set()).add(d)
                good_cells = sorted({(r, c) for r, c, _ in good_group})
                bad_cells = sorted(elims.keys())
                keep_map = _lits_to_map(good_group)
                return _make_result(
                    move_kind="elimination",
                    strategy_id="medusa_3d",
                    strategy_name="3D Medusa",
                    tier="Diabolical",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for a 3D Medusa Network",
                            "text": f"Color linked bi-value and bi-local candidates into two alternating sets across {format_cells(sorted(set(cells0) | set(cells1)))}.",
                            "highlights": _make_highlights(pattern_cells=good_cells, pivot_cells=bad_cells),
                        },
                        {
                            "title": f"Step 2 of 3 · Contradiction ({rule_title})",
                            "text": f"In the dashed color set, {clash_desc} — proving that entire color set must be false.",
                            "highlights": _make_highlights(
                                pattern_cells=good_cells,
                                pivot_cells=bad_cells,
                                keep_candidates=keep_map,
                            ),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Eliminate the contradicted color set: remove {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=good_cells,
                                target_cells=bad_cells,
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )

        # Build quick lookup indexes for Rules 3, 4, 5, 6
        cell_colors: Dict[Cell, Set[int]] = {}
        by_color_digit: Tuple[Dict[int, Set[Cell]], Dict[int, Set[Cell]]] = (
            {d: set() for d in range(1, 10)},
            {d: set() for d in range(1, 10)},
        )
        for r, c, d in group0:
            cell_colors.setdefault((r, c), set()).add(0)
            by_color_digit[0][d].add((r, c))
        for r, c, d in group1:
            cell_colors.setdefault((r, c), set()).add(1)
            by_color_digit[1][d].add((r, c))

        # Rule 3 (Two Colors in a Cell), Rule 4 (Two Colors Elsewhere), Rule 5 (Unit + Cell)
        elims_345: Dict[Cell, Set[int]] = {}
        reason_345 = ""
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                if board[r][c] != 0:
                    continue
                cell = (r, c)
                c_cols = cell_colors.get(cell, set())
                for d in sorted(cands[r][c]):
                    if (r, c, d) in color:
                        continue
                    # Rule 3: cell already holds both colors on other digits
                    if 0 in c_cols and 1 in c_cols:
                        elims_345.setdefault(cell, set()).add(d)
                        reason_345 = reason_345 or f"cell {cell_name(r, c)} already contains candidates of both colors, so uncolored candidates cannot survive"
                        continue
                    sees0 = bool(PEERS[cell] & by_color_digit[0][d])
                    sees1 = bool(PEERS[cell] & by_color_digit[1][d])
                    # Rule 4: sees both colors on digit d
                    if sees0 and sees1:
                        elims_345.setdefault(cell, set()).add(d)
                        reason_345 = reason_345 or f"candidate {d} in {cell_name(r, c)} sees both colored sets of {d}"
                        continue
                    # Rule 5: cell has one color on another digit and sees opposite color on d
                    if (0 in c_cols and sees1) or (1 in c_cols and sees0):
                        elims_345.setdefault(cell, set()).add(d)
                        reason_345 = reason_345 or f"candidate {d} in {cell_name(r, c)} shares its cell with one color and sees the opposite color on {d}"
        if elims_345:
            keep_map = _lits_to_map(group0 + group1)
            return _make_result(
                move_kind="elimination",
                strategy_id="medusa_3d",
                strategy_name="3D Medusa",
                tier="Diabolical",
                needs_pencil_marks=True,
                stages=[
                    {
                        "title": "Step 1 of 3 · Look for a 3D Medusa Network",
                        "text": f"Trace the alternating two-color candidate web across {format_cells(sorted(set(cells0) | set(cells1)))}.",
                        "highlights": _make_highlights(pattern_cells=cells0, pivot_cells=cells1),
                    },
                    {
                        "title": "Step 2 of 3 · Both Colors Block Uncolored Candidates",
                        "text": f"Either all solid-framed candidates are true or all dashed-framed candidates are true — and {reason_345}.",
                        "highlights": _make_highlights(
                            pattern_cells=cells0,
                            pivot_cells=cells1,
                            keep_candidates=keep_map,
                        ),
                    },
                    {
                        "title": "Step 3 of 3 · Candidate Elimination",
                        "text": f"Because neither color allows the blocked candidates, eliminate {format_elim_summary(elims_345)}.",
                        "highlights": _make_highlights(
                            pattern_cells=cells0,
                            pivot_cells=cells1,
                            target_cells=list(elims_345.keys()),
                            keep_candidates=keep_map,
                            eliminate_candidates=elims_345,
                        ),
                    },
                ],
                eliminations=elims_345,
            )

        # Rule 6: Uncolored empty cell whose EVERY candidate sees the same color -> that color empties the cell!
        for bad_idx, bad_group, good_group in ((0, group0, group1), (1, group1, group0)):
            emptied_cell: Optional[Cell] = None
            for r in range(GRID_SIZE):
                for c in range(GRID_SIZE):
                    cell = (r, c)
                    if board[r][c] != 0 or cell in cell_colors or not cands[r][c]:
                        continue
                    if all(bool(PEERS[cell] & by_color_digit[bad_idx][d]) for d in cands[r][c]):
                        emptied_cell = cell
                        break
                if emptied_cell is not None:
                    break
            if emptied_cell is not None:
                elims = {}
                for r, c, d in bad_group:
                    elims.setdefault((r, c), set()).add(d)
                good_cells = sorted({(r, c) for r, c, _ in good_group})
                bad_cells = sorted(elims.keys())
                keep_map = _lits_to_map(good_group)
                return _make_result(
                    move_kind="elimination",
                    strategy_id="medusa_3d",
                    strategy_name="3D Medusa",
                    tier="Diabolical",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Look for a 3D Medusa (Emptied Cell)",
                            "text": f"Examine the two-color network alongside uncolored cell {cell_name(*emptied_cell)}.",
                            "highlights": _make_highlights(
                                pattern_cells=good_cells,
                                pivot_cells=bad_cells,
                                secondary_cells=[emptied_cell],
                            ),
                        },
                        {
                            "title": f"Step 2 of 3 · One Color Empties {cell_name(*emptied_cell)}",
                            "text": f"Every candidate of {cell_name(*emptied_cell)} ({format_digits(cands[emptied_cell[0]][emptied_cell[1]])}) sees a dashed-color candidate, so assuming that color leaves {cell_name(*emptied_cell)} with no legal digit.",
                            "highlights": _make_highlights(
                                pattern_cells=good_cells,
                                pivot_cells=bad_cells,
                                secondary_cells=[emptied_cell],
                                keep_candidates=keep_map,
                            ),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Eliminate the invalid color set: remove {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pattern_cells=good_cells,
                                secondary_cells=[emptied_cell],
                                target_cells=bad_cells,
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


def _find_wxyz_wing(board: Board, cands: CandsGrid) -> Optional[dict]:
    """4-cell Bent Quad (WXYZ-Wing) with 4 digits and at most 1 non-restricted digit."""
    eligible = {
        (r, c)
        for r in range(GRID_SIZE)
        for c in range(GRID_SIZE)
        if board[r][c] == 0 and 2 <= len(cands[r][c]) <= 4
    }
    if len(eligible) < 4:
        return None

    seen_quads: Set[Tuple[Cell, Cell, Cell, Cell]] = set()
    house_pairs: Set[Tuple[Cell, Cell]] = set()
    for _, _, _, cells in ALL_UNITS:
        in_h = [c for c in cells if c in eligible]
        for c1, c2 in combinations(in_h, 2):
            u12 = cands[c1[0]][c1[1]] | cands[c2[0]][c2[1]]
            if 3 <= len(u12) <= 4:
                house_pairs.add((c1, c2) if c1 < c2 else (c2, c1))

    for c1, c2 in sorted(house_pairs):
        u12 = cands[c1[0]][c1[1]] | cands[c2[0]][c2[1]]
        pool12 = [
            c for c in sorted((PEERS[c1] | PEERS[c2]) & eligible)
            if c not in (c1, c2) and len(u12 | cands[c[0]][c[1]]) <= 4
        ]
        for idx, c3 in enumerate(pool12):
            u123 = u12 | cands[c3[0]][c3[1]]
            c4_pool = sorted(
                (set(pool12[idx + 1:]) | ((PEERS[c3] & eligible) - {c1, c2, c3}))
            )
            for c4 in c4_pool:
                u1234 = u123 | cands[c4[0]][c4[1]]
                if len(u1234) != 4:
                    continue
                quad = tuple(sorted((c1, c2, c3, c4)))
                if quad in seen_quads:
                    continue
                seen_quads.add(quad)
                # Exclude single-house Naked Quads
                if (
                    len({r for r, _ in quad}) == 1
                    or len({c for _, c in quad}) == 1
                    or len({box_index(r, c) for r, c in quad}) == 1
                ):
                    continue

                non_restricted: List[int] = []
                holders_by_d: Dict[int, List[Cell]] = {}
                for d in sorted(u1234):
                    holders = [q for q in quad if d in cands[q[0]][q[1]]]
                    holders_by_d[d] = holders
                    if any(v not in PEERS[u] for u, v in combinations(holders, 2)):
                        non_restricted.append(d)
                        if len(non_restricted) > 1:
                            break
                if len(non_restricted) > 1:
                    continue

                z_candidates = non_restricted if len(non_restricted) == 1 else sorted(u1234)
                quad_set = set(quad)
                for z in z_candidates:
                    z_holders = holders_by_d[z]
                    if len(z_holders) < 2:
                        continue
                    common_peers = frozenset.intersection(*(PEERS[q] for q in z_holders))
                    elims = {
                        cell: {z}
                        for cell in sorted(common_peers)
                        if cell not in quad_set and board[cell[0]][cell[1]] == 0 and z in cands[cell[0]][cell[1]]
                    }
                    if elims:
                        # Highlight most-connected cell as pivot for human clarity
                        pivot = max(quad, key=lambda q: sum(1 for o in quad if o != q and o in PEERS[q]))
                        wings = [q for q in quad if q != pivot]
                        keep_map = {q: sorted(cands[q[0]][q[1]]) for q in quad}
                        rest_digits = sorted(u1234 - {z})
                        return _make_result(
                            move_kind="elimination",
                            strategy_id="wxyz_wing",
                            strategy_name="WXYZ-Wing",
                            tier="Diabolical",
                            needs_pencil_marks=True,
                            stages=[
                                {
                                    "title": "Step 1 of 3 · Look for a WXYZ-Wing",
                                    "text": f"Examine the 4-cell bent quad {format_cells(quad)} holding only four candidates {format_digits(u1234)}.",
                                    "highlights": _make_highlights(pivot_cells=[pivot], pattern_cells=wings),
                                },
                                {
                                    "title": f"Step 2 of 3 · Restricted Digits Lock {z}",
                                    "text": f"Digits {format_digits(rest_digits)} are each mutually visible across {format_cells(quad)}, so they can fill at most 3 of the 4 cells. Therefore at least one of {format_cells(z_holders)} must be {z}.",
                                    "highlights": _make_highlights(
                                        pivot_cells=[pivot],
                                        pattern_cells=wings,
                                        keep_candidates=keep_map,
                                    ),
                                },
                                {
                                    "title": "Step 3 of 3 · Candidate Elimination",
                                    "text": f"Any cell seeing all {z}-holders ({format_cells(z_holders)}) cannot be {z}: eliminate {format_elim_summary(elims)}.",
                                    "highlights": _make_highlights(
                                        pivot_cells=[pivot],
                                        pattern_cells=wings,
                                        target_cells=list(elims.keys()),
                                        keep_candidates=keep_map,
                                        eliminate_candidates=elims,
                                    ),
                                },
                            ],
                            eliminations=elims,
                        )
    return None


# ---------------------------------------------------------------------------
# Tier 4 — Extreme Strategies (Finned Swordfish, Sue de Coq, ALS-XZ,
# ALS-XY-Wing, AIC, Grouped AIC) & Extreme Fallback
# ---------------------------------------------------------------------------

def _find_sue_de_coq(board: Board, cands: CandsGrid) -> Optional[dict]:
    """Two-Sector Disjoint Subsets (Sue de Coq) at Box-Line intersections."""
    lines = [(row_name(r), ROW_UNITS[r]) for r in range(GRID_SIZE)] + [
        (col_name(c), COL_UNITS[c]) for c in range(GRID_SIZE)
    ]

    for b_idx, b_cells in enumerate(BOX_UNITS):
        b_set = set(b_cells)
        for l_label, l_cells in lines:
            inter = sorted(c for c in l_cells if c in b_set and board[c[0]][c[1]] == 0)
            if len(inter) < 2:
                continue
            l_set = set(l_cells)
            line_rest = [c for c in l_cells if c not in b_set and board[c[0]][c[1]] == 0 and len(cands[c[0]][c[1]]) >= 2]
            box_rest = [c for c in b_cells if c not in l_set and board[c[0]][c[1]] == 0 and len(cands[c[0]][c[1]]) >= 2]
            if not line_rest or not box_rest:
                continue

            for inter_size in (2, 3):
                if len(inter) < inter_size:
                    continue
                for I in combinations(inter, inter_size):
                    V_I: Set[int] = set().union(*(cands[r][c] for r, c in I))
                    if len(V_I) < inter_size + 2:
                        continue
                    # Pre-build valid C_L and C_B subsets (1..2 cells each) that overlap V_I
                    cand_L = []
                    for sz_l in (1, 2):
                        for C_L in combinations(line_rest, sz_l):
                            V_L: Set[int] = set().union(*(cands[r][c] for r, c in C_L))
                            if V_L & V_I:
                                cand_L.append((C_L, V_L))
                    cand_B = []
                    for sz_b in (1, 2):
                        for C_B in combinations(box_rest, sz_b):
                            V_B: Set[int] = set().union(*(cands[r][c] for r, c in C_B))
                            if V_B & V_I:
                                cand_B.append((C_B, V_B))

                    for C_L, V_L in cand_L:
                        for C_B, V_B in cand_B:
                            if not V_L.isdisjoint(V_B):
                                continue
                            V_all = V_I | V_L | V_B
                            total_cells = len(I) + len(C_L) + len(C_B)
                            if len(V_all) != total_cells:
                                continue

                            V_line_lock = V_L | (V_I - V_B)
                            V_box_lock = V_B | (V_I - V_L)
                            C_L_set = set(C_L)
                            C_B_set = set(C_B)
                            elims: Dict[Cell, Set[int]] = {}

                            for cell in line_rest:
                                if cell not in C_L_set:
                                    rem = cands[cell[0]][cell[1]] & V_line_lock
                                    if rem:
                                        elims.setdefault(cell, set()).update(rem)
                            for cell in box_rest:
                                if cell not in C_B_set:
                                    rem = cands[cell[0]][cell[1]] & V_box_lock
                                    if rem:
                                        elims.setdefault(cell, set()).update(rem)

                            if elims:
                                keep_map: Dict[Cell, Sequence[int]] = {}
                                for cell in list(I) + list(C_L) + list(C_B):
                                    keep_map[cell] = sorted(cands[cell[0]][cell[1]])
                                return _make_result(
                                    move_kind="elimination",
                                    strategy_id="sue_de_coq",
                                    strategy_name="Sue de Coq",
                                    tier="Extreme",
                                    needs_pencil_marks=True,
                                    stages=[
                                        {
                                            "title": "Step 1 of 3 · Look for a Sue de Coq",
                                            "text": f"Examine intersection {format_cells(I)} ({box_name(b_idx)} & {l_label}) together with line subset {format_cells(C_L)} and box subset {format_cells(C_B)}.",
                                            "highlights": _make_highlights(
                                                pivot_cells=I,
                                                pattern_cells=C_L,
                                                secondary_cells=C_B,
                                            ),
                                        },
                                        {
                                            "title": f"Step 2 of 3 · {total_cells} Cells Lock {format_digits(V_all)}",
                                            "text": f"Because {format_cells(C_L)} ({format_digits(V_L)}) and {format_cells(C_B)} ({format_digits(V_B)}) share no candidates, all {total_cells} digits {format_digits(V_all)} must appear once across {format_cells(list(I) + list(C_L) + list(C_B))} — locking {format_digits(V_line_lock)} in {l_label} and {format_digits(V_box_lock)} in {box_name(b_idx)}.",
                                            "highlights": _make_highlights(
                                                pivot_cells=I,
                                                pattern_cells=C_L,
                                                secondary_cells=C_B,
                                                keep_candidates=keep_map,
                                            ),
                                        },
                                        {
                                            "title": "Step 3 of 3 · Candidate Elimination",
                                            "text": f"Clear the locked line and box digits elsewhere in {l_label} and {box_name(b_idx)}: eliminate {format_elim_summary(elims)}.",
                                            "highlights": _make_highlights(
                                                pivot_cells=I,
                                                pattern_cells=C_L,
                                                secondary_cells=C_B,
                                                target_cells=list(elims.keys()),
                                                keep_candidates=keep_map,
                                                eliminate_candidates=elims,
                                            ),
                                        },
                                    ],
                                    eliminations=elims,
                                )
    return None


@dataclass
class _ALS:
    cells: Tuple[Cell, ...]
    cell_set: FrozenSet[Cell]
    digits: FrozenSet[int]
    house_label: str
    d_cells: Dict[int, FrozenSet[Cell]]
    d_peers: Dict[int, FrozenSet[Cell]]


def _collect_als_list(board: Board, cands: CandsGrid, max_size: int = 4) -> List[_ALS]:
    empty_total = sum(1 for r in range(GRID_SIZE) for c in range(GRID_SIZE) if board[r][c] == 0)
    eff_max = min(max_size, 3) if empty_total > 45 else max_size
    seen: Set[Tuple[Tuple[Cell, ...], FrozenSet[int]]] = set()
    als_list: List[_ALS] = []

    for _, _, unit_label, cells in ALL_UNITS:
        empties = [(r, c) for r, c in cells if board[r][c] == 0 and 2 <= len(cands[r][c]) <= eff_max + 1]
        for n in range(1, min(eff_max, len(empties)) + 1):
            for combo in combinations(empties, n):
                digits_set: Set[int] = set()
                for r, c in combo:
                    digits_set |= cands[r][c]
                if len(digits_set) != n + 1:
                    continue
                ordered = tuple(sorted(combo))
                f_digits = frozenset(digits_set)
                key = (ordered, f_digits)
                if key in seen:
                    continue
                seen.add(key)
                d_cells: Dict[int, FrozenSet[Cell]] = {}
                d_peers: Dict[int, FrozenSet[Cell]] = {}
                for d in f_digits:
                    holders = frozenset(cell for cell in ordered if d in cands[cell[0]][cell[1]])
                    d_cells[d] = holders
                    d_peers[d] = frozenset.intersection(*(PEERS[cell] for cell in holders))
                als_list.append(
                    _ALS(
                        cells=ordered,
                        cell_set=frozenset(ordered),
                        digits=f_digits,
                        house_label=unit_label,
                        d_cells=d_cells,
                        d_peers=d_peers,
                    )
                )
    return als_list


def _shared_rccs(als_a: _ALS, als_b: _ALS) -> List[int]:
    common = als_a.digits & als_b.digits
    if not common:
        return []
    return [x for x in sorted(common) if als_b.d_cells[x].issubset(als_a.d_peers[x])]


def _find_als_xz(board: Board, cands: CandsGrid) -> Optional[dict]:
    """Almost Locked Sets XZ-Rule (Singly Linked & Doubly Linked)."""
    als_list = _collect_als_list(board, cands, max_size=4)
    if len(als_list) < 2:
        return None
    # Prefer smaller, easier-to-read ALSs first
    als_list.sort(key=lambda a: (len(a.cells), a.cells))

    for i in range(len(als_list)):
        A = als_list[i]
        for j in range(i + 1, len(als_list)):
            B = als_list[j]
            if not A.cell_set.isdisjoint(B.cell_set):
                continue
            common = A.digits & B.digits
            if len(common) < 2:
                continue
            rccs = _shared_rccs(A, B)
            if not rccs:
                continue

            elims: Dict[Cell, Set[int]] = {}
            is_doubly = len(rccs) >= 2
            if is_doubly:
                x1, x2 = rccs[0], rccs[1]
                rcc_pair = {x1, x2}
                union_cells = A.cell_set | B.cell_set
                for x in rccs:
                    for t in sorted((A.d_peers[x] & B.d_peers[x]) - union_cells):
                        if board[t[0]][t[1]] == 0 and x in cands[t[0]][t[1]]:
                            elims.setdefault(t, set()).add(x)
                for d in sorted(A.digits - rcc_pair):
                    for t in sorted(A.d_peers[d] - A.cell_set):
                        if board[t[0]][t[1]] == 0 and d in cands[t[0]][t[1]]:
                            elims.setdefault(t, set()).add(d)
                for d in sorted(B.digits - rcc_pair):
                    for t in sorted(B.d_peers[d] - B.cell_set):
                        if board[t[0]][t[1]] == 0 and d in cands[t[0]][t[1]]:
                            elims.setdefault(t, set()).add(d)
            else:
                x = rccs[0]
                union_cells = A.cell_set | B.cell_set
                for z in sorted(common - {x}):
                    for t in sorted((A.d_peers[z] & B.d_peers[z]) - union_cells):
                        if board[t[0]][t[1]] == 0 and z in cands[t[0]][t[1]]:
                            elims.setdefault(t, set()).add(z)

            if elims:
                keep_map = {cell: sorted(cands[cell[0]][cell[1]]) for cell in A.cells + B.cells}
                if is_doubly:
                    title_suffix = "Doubly-Linked ALS-XZ"
                    step2_text = (
                        f"ALS A ({format_cells(A.cells)}, {format_digits(A.digits)}) and ALS B "
                        f"({format_cells(B.cells)}, {format_digits(B.digits)}) share two Restricted Common Candidates "
                        f"{format_digits(rccs[:2])}. Because neither set can hold both, all remaining candidates lock inside their own ALS."
                    )
                else:
                    x = rccs[0]
                    z_list = sorted({d for ds in elims.values() for d in ds})
                    title_suffix = "ALS-XZ"
                    step2_text = (
                        f"ALS A ({format_cells(A.cells)}, {format_digits(A.digits)}) and ALS B "
                        f"({format_cells(B.cells)}, {format_digits(B.digits)}) share Restricted Common Candidate {x}. "
                        f"Because {x} cannot appear in both sets, at least one set locks onto {format_digits(z_list)}."
                    )
                return _make_result(
                    move_kind="elimination",
                    strategy_id="als_xz",
                    strategy_name="ALS-XZ",
                    tier="Extreme",
                    needs_pencil_marks=True,
                    stages=[
                        {
                            "title": f"Step 1 of 3 · Look for an {title_suffix}",
                            "text": f"Examine Almost Locked Set A ({format_cells(A.cells)} in {A.house_label}) and Almost Locked Set B ({format_cells(B.cells)} in {B.house_label}).",
                            "highlights": _make_highlights(pivot_cells=A.cells, pattern_cells=B.cells),
                        },
                        {
                            "title": f"Step 2 of 3 · Restricted Common Candidate(s) {format_digits(rccs)}",
                            "text": step2_text,
                            "highlights": _make_highlights(
                                pivot_cells=A.cells,
                                pattern_cells=B.cells,
                                keep_candidates=keep_map,
                            ),
                        },
                        {
                            "title": "Step 3 of 3 · Candidate Elimination",
                            "text": f"Eliminate candidates seeing all occurrences in the locked ALS structure: remove {format_elim_summary(elims)}.",
                            "highlights": _make_highlights(
                                pivot_cells=A.cells,
                                pattern_cells=B.cells,
                                target_cells=list(elims.keys()),
                                keep_candidates=keep_map,
                                eliminate_candidates=elims,
                            ),
                        },
                    ],
                    eliminations=elims,
                )
    return None


def _find_als_xy_wing(board: Board, cands: CandsGrid) -> Optional[dict]:
    """Three-ALS XY-Wing: hinge ALS C linked to pincer ALSs A (via RCC x) and B (via RCC y)."""
    als_list = _collect_als_list(board, cands, max_size=3)
    if len(als_list) < 3:
        return None
    als_list.sort(key=lambda a: (len(a.cells), a.cells))
    if len(als_list) > 180:
        als_list = als_list[:180]

    n = len(als_list)
    rcc_adj: List[List[Tuple[int, List[int]]]] = [[] for _ in range(n)]
    for i in range(n):
        Ai = als_list[i]
        for j in range(i + 1, n):
            Aj = als_list[j]
            if not Ai.cell_set.isdisjoint(Aj.cell_set):
                continue
            rccs = _shared_rccs(Ai, Aj)
            if rccs:
                rcc_adj[i].append((j, rccs))
                rcc_adj[j].append((i, rccs))

    for c_idx in range(n):
        neighbors = rcc_adj[c_idx]
        if len(neighbors) < 2:
            continue
        C = als_list[c_idx]
        for (a_idx, rccs_ac), (b_idx, rccs_bc) in combinations(neighbors, 2):
            A = als_list[a_idx]
            B = als_list[b_idx]
            if not A.cell_set.isdisjoint(B.cell_set):
                continue
            common_ab = A.digits & B.digits
            if not common_ab:
                continue
            for x in rccs_ac:
                for y in rccs_bc:
                    if x == y:
                        continue
                    z_pool = sorted(common_ab - {x, y})
                    if not z_pool:
                        continue
                    union_abc = A.cell_set | B.cell_set | C.cell_set
                    for z in z_pool:
                        targets = (A.d_peers[z] & B.d_peers[z]) - union_abc
                        elims = {
                            t: {z}
                            for t in sorted(targets)
                            if board[t[0]][t[1]] == 0 and z in cands[t[0]][t[1]]
                        }
                        if elims:
                            keep_map = {cell: sorted(cands[cell[0]][cell[1]]) for cell in A.cells + B.cells + C.cells}
                            return _make_result(
                                move_kind="elimination",
                                strategy_id="als_xy_wing",
                                strategy_name="ALS-XY-Wing",
                                tier="Extreme",
                                needs_pencil_marks=True,
                                stages=[
                                    {
                                        "title": "Step 1 of 3 · Look for an ALS-XY-Wing",
                                        "text": f"Examine hinge ALS C ({format_cells(C.cells)}) linking pincer ALS A ({format_cells(A.cells)}) and pincer ALS B ({format_cells(B.cells)}).",
                                        "highlights": _make_highlights(
                                            pivot_cells=C.cells,
                                            pattern_cells=A.cells + B.cells,
                                        ),
                                    },
                                    {
                                        "title": f"Step 2 of 3 · Hinge Links RCC {x} and RCC {y}",
                                        "text": f"Hinge C ({format_digits(C.digits)}) shares RCC {x} with A ({format_digits(A.digits)}) and RCC {y} with B ({format_digits(B.digits)}). Because C can only drop at most one candidate, either A drops {x} or B drops {y} — locking {z} in A or B.",
                                        "highlights": _make_highlights(
                                            pivot_cells=C.cells,
                                            pattern_cells=A.cells + B.cells,
                                            keep_candidates=keep_map,
                                        ),
                                    },
                                    {
                                        "title": "Step 3 of 3 · Candidate Elimination",
                                        "text": f"Any cell seeing all {z}-holders in both A and B cannot be {z}: eliminate {format_elim_summary(elims)}.",
                                        "highlights": _make_highlights(
                                            pivot_cells=C.cells,
                                            pattern_cells=A.cells + B.cells,
                                            target_cells=list(elims.keys()),
                                            keep_candidates=keep_map,
                                            eliminate_candidates=elims,
                                        ),
                                    },
                                ],
                                eliminations=elims,
                            )
    return None


def _find_aic(
    board: Board,
    cands: CandsGrid,
    allow_groups: bool = False,
    max_nodes: int = 10,
) -> Optional[dict]:
    """Alternating Inference Chains (AIC Type 1 & Type 2), optionally with Box-Line grouped strong links."""
    # Node format: (kind: "cell"|"group", cells: Tuple[Cell, ...], digit: int)
    Node = Tuple[str, Tuple[Cell, ...], int]

    all_nodes: List[Node] = []
    node_cell_sets: Dict[Node, FrozenSet[Cell]] = {}
    node_peers: Dict[Node, FrozenSet[Cell]] = {}
    by_digit: Dict[int, List[Node]] = {d: [] for d in range(1, 10)}
    by_cell: Dict[Cell, List[Node]] = {}

    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0:
                for d in sorted(cands[r][c]):
                    nd: Node = ("cell", ((r, c),), d)
                    all_nodes.append(nd)
                    node_cell_sets[nd] = frozenset(((r, c),))
                    node_peers[nd] = PEERS[(r, c)]
                    by_digit[d].append(nd)
                    by_cell.setdefault((r, c), []).append(nd)

    if allow_groups:
        seen_groups: Set[Tuple[Tuple[Cell, ...], int]] = set()
        for b_idx, b_cells in enumerate(BOX_UNITS):
            b_set = set(b_cells)
            br, bc = (b_idx // 3) * 3, (b_idx % 3) * 3
            mini_lines = [tuple((r, c) for c in range(bc, bc + 3)) for r in range(br, br + 3)] + [
                tuple((r, c) for r in range(br, br + 3)) for c in range(bc, bc + 3)
            ]
            for seg in mini_lines:
                for d in range(1, 10):
                    holders = tuple(sorted(cell for cell in seg if board[cell[0]][cell[1]] == 0 and d in cands[cell[0]][cell[1]]))
                    if 2 <= len(holders) <= 3 and (holders, d) not in seen_groups:
                        seen_groups.add((holders, d))
                        nd = ("group", holders, d)
                        all_nodes.append(nd)
                        node_cell_sets[nd] = frozenset(holders)
                        node_peers[nd] = frozenset.intersection(*(PEERS[cell] for cell in holders))
                        by_digit[d].append(nd)

    strong_adj: Dict[Node, Set[Node]] = {nd: set() for nd in all_nodes}

    # Bi-value cell strong links
    for cell, c_nodes in by_cell.items():
        if len(c_nodes) == 2:
            u, v = c_nodes
            strong_adj[u].add(v)
            strong_adj[v].add(u)

    # House strong links (standard 2-cell pairs + exact 2-way partitions when allow_groups=True)
    for _, _, _, u_cells in ALL_UNITS:
        u_set = frozenset(u_cells)
        for d in range(1, 10):
            spots = frozenset((r, c) for r, c in u_cells if board[r][c] == 0 and d in cands[r][c])
            if len(spots) < 2:
                continue
            if len(spots) == 2:
                c1, c2 = sorted(spots)
                u_nd: Node = ("cell", (c1,), d)
                v_nd: Node = ("cell", (c2,), d)
                strong_adj[u_nd].add(v_nd)
                strong_adj[v_nd].add(u_nd)
            elif allow_groups:
                in_unit = [nd for nd in by_digit[d] if node_cell_sets[nd].issubset(u_set)]
                for i in range(len(in_unit)):
                    n1 = in_unit[i]
                    s1 = node_cell_sets[n1]
                    for j in range(i + 1, len(in_unit)):
                        n2 = in_unit[j]
                        s2 = node_cell_sets[n2]
                        if s1.isdisjoint(s2) and (s1 | s2) == spots:
                            strong_adj[n1].add(n2)
                            strong_adj[n2].add(n1)

    strong_nodes = [nd for nd in all_nodes if strong_adj[nd]]
    if len(strong_nodes) < 4:
        return None

    # Weak links
    weak_adj: Dict[Node, List[Node]] = {nd: [] for nd in all_nodes}
    for nd in all_nodes:
        w_list: List[Node] = []
        if nd[0] == "cell":
            for other in by_cell[nd[1][0]]:
                if other != nd:
                    w_list.append(other)
        s_nd = node_cell_sets[nd]
        p_nd = node_peers[nd]
        for other in by_digit[nd[2]]:
            if other != nd and s_nd.isdisjoint(node_cell_sets[other]) and node_cell_sets[other].issubset(p_nd):
                w_list.append(other)
        weak_adj[nd] = w_list

    strong_sorted: Dict[Node, List[Node]] = {nd: sorted(strong_adj[nd]) for nd in strong_nodes}

    def _overlaps_path(path: Tuple[Node, ...], nxt: Node) -> bool:
        nxt_d = nxt[2]
        nxt_s = node_cell_sets[nxt]
        return any(n[2] == nxt_d and not node_cell_sets[n].isdisjoint(nxt_s) for n in path)

    def _format_node(nd: Node) -> str:
        if nd[0] == "cell":
            return f"{cell_name(*nd[1][0])}({nd[2]})"
        return f"({'/'.join(cell_name(*c) for c in nd[1])})({nd[2]})"

    max_expansions = 20_000
    expansions = 0
    frontier: List[Tuple[Tuple[Node, ...], bool]] = [
        ((u, v), True) for u in strong_nodes for v in strong_sorted[u]
    ]
    visit_counts: Dict[Tuple[Node, Node, bool], int] = {}

    for depth in range(2, max_nodes + 1):
        next_frontier: List[Tuple[Tuple[Node, ...], bool]] = []
        for path, last_was_strong in frontier:
            start, last = path[0], path[-1]
            if last_was_strong:
                if depth >= 4 and depth % 2 == 0 and (not allow_groups or any(n[0] == "group" for n in path)):
                    elims: Dict[Cell, Set[int]] = {}
                    aic_type_label = ""
                    # Type 1: Same-digit endpoints -> eliminate d from common peers seeing both endpoints
                    if start[2] == last[2]:
                        d = start[2]
                        excl = node_cell_sets[start] | node_cell_sets[last]
                        for t in sorted((node_peers[start] & node_peers[last]) - excl):
                            if board[t[0]][t[1]] == 0 and d in cands[t[0]][t[1]]:
                                elims[t] = {d}
                        if elims:
                            aic_type_label = "Type 1"
                    # Type 2: Different-digit single-cell endpoints seeing each other (or same cell)
                    elif start[0] == "cell" and last[0] == "cell":
                        c1, d1 = start[1][0], start[2]
                        c2, d2 = last[1][0], last[2]
                        if c1 == c2:
                            extra = cands[c1[0]][c1[1]] - {d1, d2}
                            if extra:
                                elims[c1] = extra
                                aic_type_label = "Type 2"
                        elif c2 in PEERS[c1]:
                            if d2 in cands[c1[0]][c1[1]]:
                                elims.setdefault(c1, set()).add(d2)
                            if d1 in cands[c2[0]][c2[1]]:
                                elims.setdefault(c2, set()).add(d1)
                            if elims:
                                aic_type_label = "Type 2"

                    if elims:
                        strat_id = "grouped_aic" if allow_groups else "aic"
                        strat_name = "Grouped AIC" if allow_groups else f"Alternating Inference Chain ({aic_type_label})"
                        end_cells = sorted(node_cell_sets[start] | node_cell_sets[last])
                        mid_cells = sorted({c for nd in path[1:-1] for c in nd[1]} - set(end_cells))
                        keep_map: Dict[Cell, Set[int]] = {}
                        for nd in path:
                            for cell in nd[1]:
                                keep_map.setdefault(cell, set()).add(nd[2])
                        chain_str = " ".join(
                            (f"{_format_node(path[i])} =" if i % 2 == 0 else f"{_format_node(path[i])} —")
                            if i < depth - 1 else _format_node(path[i])
                            for i in range(depth)
                        )
                        return _make_result(
                            move_kind="elimination",
                            strategy_id=strat_id,
                            strategy_name=strat_name,
                            tier="Extreme",
                            needs_pencil_marks=True,
                            stages=[
                                {
                                    "title": f"Step 1 of 3 · Look for a {strat_name}",
                                    "text": f"Trace the {depth}-node alternating strong/weak chain linking {_format_node(start)} to {_format_node(last)}.",
                                    "highlights": _make_highlights(pivot_cells=end_cells, pattern_cells=mid_cells),
                                },
                                {
                                    "title": "Step 2 of 3 · At Least One Chain Endpoint Must Be True",
                                    "text": f"Following {chain_str}: if {_format_node(start)} is false, alternating strong (=) and weak (—) links force {_format_node(last)} to be true.",
                                    "highlights": _make_highlights(
                                        pivot_cells=end_cells,
                                        pattern_cells=mid_cells,
                                        keep_candidates={k: sorted(v) for k, v in keep_map.items()},
                                    ),
                                },
                                {
                                    "title": "Step 3 of 3 · Candidate Elimination",
                                    "text": f"Any candidate ruled out by both endpoints cannot survive: eliminate {format_elim_summary(elims)}.",
                                    "highlights": _make_highlights(
                                        pivot_cells=end_cells,
                                        pattern_cells=mid_cells,
                                        target_cells=list(elims.keys()),
                                        keep_candidates={k: sorted(v) for k, v in keep_map.items()},
                                        eliminate_candidates=elims,
                                    ),
                                },
                            ],
                            eliminations=elims,
                        )

                if depth < max_nodes:
                    for nxt in weak_adj[last]:
                        if _overlaps_path(path, nxt):
                            continue
                        expansions += 1
                        if expansions > max_expansions:
                            break
                        vkey = (start, nxt, False)
                        cnt = visit_counts.get(vkey, 0)
                        if cnt < 2:
                            visit_counts[vkey] = cnt + 1
                            next_frontier.append((path + (nxt,), False))
            else:
                if depth < max_nodes:
                    for nxt in strong_sorted.get(last, ()):
                        if _overlaps_path(path, nxt):
                            continue
                        expansions += 1
                        if expansions > max_expansions:
                            break
                        vkey = (start, nxt, True)
                        cnt = visit_counts.get(vkey, 0)
                        if cnt < 2:
                            visit_counts[vkey] = cnt + 1
                            next_frontier.append((path + (nxt,), True))

            if expansions > max_expansions:
                break
        if expansions > max_expansions or not next_frontier:
            break
        frontier = next_frontier
    return None


def _find_xy_chain(board: Board, cands: CandsGrid, max_len: int = 8) -> Optional[dict]:
    bivalue = [(r, c) for r in range(GRID_SIZE) for c in range(GRID_SIZE) if board[r][c] == 0 and len(cands[r][c]) == 2]
    if len(bivalue) < 4:
        return None
    bivalue_set = set(bivalue)
    bi_peers: Dict[Cell, List[Cell]] = {
        cell: sorted(PEERS[cell] & bivalue_set) for cell in bivalue
    }

    # Single-pass level-synchronous BFS across chain lengths 2..max_len:
    # guarantees shortest chain first, allows up to K=3 distinct prefixes per
    # (start, x, cell, cur_y) to avoid single-witness vertex-disjoint pruning,
    # and enforces a hard expansion cap so adversarial dense grids stay fast.
    max_expansions = 20_000
    frontier: List[Tuple[Tuple[Cell, ...], int, Cell, int, Tuple[Cell, ...]]] = []
    for start in bivalue:
        for x in sorted(cands[start[0]][start[1]]):
            x_peers = tuple(
                cell for cell in sorted(PEERS[start])
                if board[cell[0]][cell[1]] == 0 and x in cands[cell[0]][cell[1]]
            )
            if not x_peers:
                continue
            y0 = next(iter(cands[start[0]][start[1]] - {x}))
            frontier.append(((start,), y0, start, x, x_peers))

    best_chain: Optional[Tuple[Tuple[Cell, ...], int, Dict[Cell, Set[int]]]] = None
    visit_counts: Dict[Tuple[Cell, int, Cell, int], int] = {}
    expansions = 0

    for depth in range(2, max_len + 1):
        next_frontier: List[Tuple[Tuple[Cell, ...], int, Cell, int, Tuple[Cell, ...]]] = []
        for path, cur_y, start, x, x_peers in frontier:
            last = path[-1]
            for nxt in bi_peers[last]:
                if nxt in path:
                    continue
                nxt_cands = cands[nxt[0]][nxt[1]]
                if cur_y not in nxt_cands:
                    continue
                expansions += 1
                if expansions > max_expansions:
                    break
                nxt_y = next(iter(nxt_cands - {cur_y}))
                new_path = path + (nxt,)
                if depth >= 4 and nxt_y == x:
                    nxt_peers = PEERS[nxt]
                    elims = {
                        cell: {x}
                        for cell in x_peers
                        if cell != nxt and cell in nxt_peers
                    }
                    if elims:
                        best_chain = (new_path, x, elims)
                        break
                if depth < max_len:
                    state_key = (start, x, nxt, nxt_y)
                    cnt = visit_counts.get(state_key, 0)
                    if cnt < 3:
                        visit_counts[state_key] = cnt + 1
                        next_frontier.append((new_path, nxt_y, start, x, x_peers))
            if best_chain is not None or expansions > max_expansions:
                break
        if best_chain is not None or expansions > max_expansions or not next_frontier:
            break
        frontier = next_frontier

    if best_chain is None:
        return None

    path, x, elims = best_chain
    start, end = path[0], path[-1]
    middle = list(path[1:-1])
    chain_str = " → ".join(f"{cell_name(*c)}{format_digits(cands[c[0]][c[1]])}" for c in path)
    keep_map = {cell: sorted(cands[cell[0]][cell[1]]) for cell in path}
    return _make_result(
        move_kind="elimination",
        strategy_id="xy_chain",
        strategy_name="XY-Chain",
        tier="Diabolical",
        needs_pencil_marks=True,
        stages=[
            {
                "title": "Step 1 of 3 · Look for an XY-Chain",
                "text": f"Trace a {len(path)}-cell chain of bi-value cells starting at {cell_name(*start)} and ending at {cell_name(*end)}.",
                "highlights": _make_highlights(pivot_cells=[start, end], pattern_cells=middle),
            },
            {
                "title": f"Step 2 of 3 · Chain Implication on Digit {x}",
                "text": f"Follow {chain_str}: if {cell_name(*start)} is not {x}, the chain forces {cell_name(*end)} to be {x}. Either way, at least one endpoint must hold {x}.",
                "highlights": _make_highlights(
                    pivot_cells=[start, end],
                    pattern_cells=middle,
                    keep_candidates=keep_map,
                ),
            },
            {
                "title": "Step 3 of 3 · Candidate Elimination",
                "text": f"Any cell seeing both {cell_name(*start)} and {cell_name(*end)} cannot be {x}: eliminate {format_elim_summary(elims)}.",
                "highlights": _make_highlights(
                    pivot_cells=[start, end],
                    pattern_cells=middle,
                    target_cells=list(elims.keys()),
                    keep_candidates=keep_map,
                    eliminate_candidates=elims,
                ),
            },
        ],
        eliminations=elims,
    )


def _find_logical_step(
    board: Board,
    cands: CandsGrid,
    has_unique_solution: bool,
    original_board: Optional[Board] = None,
    max_tier: str = "Extreme",
) -> Optional[dict]:
    """Runs up to 39 ordered SudokuWiki human strategy families and returns the first actionable move."""
    max_rank = _TIER_ORDER.get(max_tier, 4)

    basic_detectors = (
        lambda: _find_full_house(board, cands),
        lambda: _find_hidden_single(board, cands),
        lambda: _find_naked_single(board, cands),
        lambda: _find_naked_subset(board, cands, 2),
        lambda: _find_pointing_tuple(board, cands),
        lambda: _find_box_line_reduction(board, cands),
        lambda: _find_hidden_subset(board, cands, 2),
        lambda: _find_naked_subset(board, cands, 3),
        lambda: _find_hidden_subset(board, cands, 3),
    )
    for detect in basic_detectors:
        result = detect()
        if result is not None:
            return result
    if max_rank < 2:
        return None

    orig = original_board if original_board is not None else board
    tough_detectors = (
        lambda: _find_bug_plus_one(board, cands, has_unique_solution),
        lambda: _find_fish(board, cands, 2),
        lambda: _find_unique_rectangle(board, cands, has_unique_solution),
        lambda: _find_avoidable_rectangle(board, orig, cands, has_unique_solution),
        lambda: _find_skyscraper(board, cands),
        lambda: _find_two_string_kite(board, cands),
        lambda: _find_turbot_fish(board, cands),
        lambda: _find_chute_remote_pairs(board, cands),
        lambda: _find_remote_pairs(board, cands),
        lambda: _find_y_wing(board, cands),
        lambda: _find_xyz_wing(board, cands),
        lambda: _find_w_wing(board, cands),
        lambda: _find_empty_rectangle(board, cands),
        lambda: _find_simple_colouring(board, cands),
        lambda: _find_naked_subset(board, cands, 4),
        lambda: _find_hidden_subset(board, cands, 4),
        lambda: _find_fish(board, cands, 3),
    )
    for detect in tough_detectors:
        result = detect()
        if result is not None:
            return result
    if max_rank < 3:
        return None

    diabolical_detectors = (
        lambda: _find_unique_rectangle_diabolical(board, cands, has_unique_solution),
        lambda: _find_fish(board, cands, 4),
        lambda: _find_finned_fish(board, cands, 2),
        lambda: _find_x_cycle(board, cands),
        lambda: _find_xy_chain(board, cands),
        lambda: _find_3d_medusa(board, cands),
        lambda: _find_wxyz_wing(board, cands),
    )
    for detect in diabolical_detectors:
        result = detect()
        if result is not None:
            return result
    if max_rank < 4:
        return None

    extreme_detectors = (
        lambda: _find_finned_fish(board, cands, 3),
        lambda: _find_sue_de_coq(board, cands),
        lambda: _find_als_xz(board, cands),
        lambda: _find_als_xy_wing(board, cands),
        lambda: _find_aic(board, cands, allow_groups=False),
        lambda: _find_aic(board, cands, allow_groups=True),
    )
    for detect in extreme_detectors:
        result = detect()
        if result is not None:
            return result
    return None


def _build_extreme_fallback(board: Board, cands: CandsGrid) -> dict:
    # Focus the player on the tightest unsolved bi-value/low-candidate cell without spoiling its value
    best_cell: Optional[Cell] = None
    best_count = 10
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0 and 0 < len(cands[r][c]) < best_count:
                best_count = len(cands[r][c])
                best_cell = (r, c)
    focus = [best_cell] if best_cell else []
    focus_text = (
        f"Tight cell {cell_name(*best_cell)} ({format_digits(cands[best_cell[0]][best_cell[1]])}) is a strong starting point for a forcing chain, or open the board in SudokuWiki."
        if best_cell
        else "Open the current board in SudokuWiki to explore the next Forcing Net / Exocet step."
    )
    return _make_result(
        move_kind="extreme_fallback",
        strategy_id="extreme_fallback",
        strategy_name="Extreme Strategy Needed",
        tier="Extreme",
        needs_pencil_marks=True,
        stages=[
            {
                "title": "Step 1 of 3 · Beyond Standard Logical & AIC Moves",
                "text": "No Basic, Tough, Diabolical, or Extreme (Sue de Coq, ALS, or Grouped AIC) move is available right now — this position requires a multi-branch Forcing Net or Exocet.",
                "highlights": _make_highlights(),
            },
            {
                "title": "Step 2 of 3 · Suggested Starting Cell",
                "text": focus_text,
                "highlights": _make_highlights(pivot_cells=focus),
            },
            {
                "title": "Step 3 of 3 · Inspect in SudokuWiki Solver",
                "text": "Use 'Open in SudokuWiki ↗' below to view the full Forcing Net / Extreme diagram without giving away the rest of the puzzle.",
                "highlights": _make_highlights(pivot_cells=focus),
            },
        ],
    )


def get_next_hint(
    board: Board,
    original_board: Board,
    pencil_marks: Optional[List[List[List[int]]]] = None,
    manual_removals: Optional[List[List[List[int]]]] = None,
) -> dict:
    """Computes the next 3-stage SudokuWiki-aligned coaching hint for the current game state."""
    if _is_board_valid_and_complete(board):
        return _make_result(
            move_kind="solved",
            strategy_id="solved",
            strategy_name="Puzzle Solved",
            tier="Check",
            needs_pencil_marks=False,
            stages=[
                {
                    "title": "Complete",
                    "text": "Every cell is filled correctly — the puzzle is already solved!",
                    "highlights": _make_highlights(),
                }
            ],
            wiki_url="",
        )

    # 0a. Original clue consistency check (guards uniqueness strategies on direct API/Python calls)
    mismatched_clues = [
        (r, c)
        for r in range(GRID_SIZE)
        for c in range(GRID_SIZE)
        if original_board[r][c] != 0 and board[r][c] != original_board[r][c]
    ]
    if mismatched_clues:
        return _make_result(
            move_kind="conflict",
            strategy_id="clue_mismatch",
            strategy_name="Modified Clue",
            tier="Check",
            needs_pencil_marks=False,
            stages=[
                {
                    "title": "Step 1 of 3 · Original Clue Mismatch",
                    "text": "One or more starting clues on the board no longer match the original puzzle.",
                    "highlights": _make_highlights(),
                },
                {
                    "title": "Step 2 of 3 · Inspect Altered Clue Cells",
                    "text": f"Check the starting clue cell(s) at {format_cells(mismatched_clues)}.",
                    "highlights": _make_highlights(pattern_cells=mismatched_clues),
                },
                {
                    "title": "Step 3 of 3 · Restore Original Clues",
                    "text": f"Restore the original starting clue value(s) at {format_cells(mismatched_clues)} or restart the puzzle.",
                    "highlights": _make_highlights(target_cells=mismatched_clues),
                },
            ],
            clear_cells=mismatched_clues,
            wiki_url="",
        )

    # 0b. Rule conflicts on board
    conflict = _detect_rule_conflict(board, original_board)
    if conflict is not None:
        return conflict

    # Solve original_board via cached MRV to check uniqueness & catch hidden mistakes
    solutions = _solve_board_cached(original_board)
    is_unique = len(solutions) == 1
    solution_grid = solutions[0] if solutions else None

    # Build effective candidates honoring player's valid pencil eliminations
    cands = _build_peer_candidates(board)
    all_empty_have_marks = pencil_marks is not None and all(
        len(pencil_marks[r][c]) > 0
        for r in range(GRID_SIZE)
        for c in range(GRID_SIZE)
        if board[r][c] == 0
    )
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0:
                if manual_removals is not None:
                    cands[r][c] -= set(manual_removals[r][c])
                if all_empty_have_marks and pencil_marks is not None:
                    cands[r][c] &= set(pencil_marks[r][c])

    # 0c. Hidden mistake or accidental fatal pencil elimination
    if solution_grid is not None:
        mistake = _detect_hidden_mistake(board, original_board, solution_grid, cands, is_unique)
        if mistake is not None:
            return mistake

    # 0d. Dead-end empty cell check (guards non-unique or 0-solution boards)
    raw_peer_cands: Optional[CandsGrid] = None
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if board[r][c] == 0 and len(cands[r][c]) == 0:
                if raw_peer_cands is None:
                    raw_peer_cands = _build_peer_candidates(board)
                b = box_index(r, c)
                if len(raw_peer_cands[r][c]) > 0:
                    return _make_result(
                        move_kind="mistake",
                        strategy_id="missing_candidate",
                        strategy_name="Candidate Check",
                        tier="Check",
                        needs_pencil_marks=True,
                        stages=[
                            {
                                "title": "Step 1 of 3 · Missing Candidate in Notes",
                                "text": "Every legal candidate has been crossed out in one of the empty cells.",
                                "highlights": _make_highlights(),
                            },
                            {
                                "title": f"Step 2 of 3 · Check Notes in {box_name(b)}",
                                "text": f"Look closely at the pencil candidates inside {box_name(b)}.",
                                "highlights": _make_highlights(
                                    secondary_cells=[cell for cell in BOX_UNITS[b] if board[cell[0]][cell[1]] == 0]
                                ),
                            },
                            {
                                "title": f"Step 3 of 3 · Restore Notes on {cell_name(r, c)}",
                                "text": f"Cell {cell_name(r, c)} has no candidates left in your pencil notes. Clear {cell_name(r, c)} (Backspace) and reload pencil marks (H).",
                                "highlights": _make_highlights(target_cells=[(r, c)]),
                            },
                        ],
                        clear_cells=[(r, c)],
                        wiki_url="",
                    )
                editable_peers = [
                    (pr, pc)
                    for pr, pc in sorted(PEERS[(r, c)])
                    if original_board[pr][pc] == 0 and board[pr][pc] != 0
                ]
                clear_targets = editable_peers if editable_peers else [(r, c)]
                return _make_result(
                    move_kind="mistake",
                    strategy_id="wrong_entry",
                    strategy_name="Dead End Detected",
                    tier="Check",
                    needs_pencil_marks=False,
                    stages=[
                        {
                            "title": "Step 1 of 3 · Dead End Detected",
                            "text": f"Cell {cell_name(r, c)} has no legal digits remaining — an earlier entry created a dead end.",
                            "highlights": _make_highlights(pivot_cells=[(r, c)]),
                        },
                        {
                            "title": f"Step 2 of 3 · Inspect Peers of {cell_name(r, c)}",
                            "text": f"Review your entries seeing {cell_name(r, c)} ({format_cells(clear_targets)}).",
                            "highlights": _make_highlights(pivot_cells=[(r, c)], secondary_cells=clear_targets),
                        },
                        {
                            "title": "Step 3 of 3 · Re-evaluate Peer Entries",
                            "text": f"Clear or revisit your entries at {format_cells(clear_targets)} to reopen a legal candidate for {cell_name(r, c)}.",
                            "highlights": _make_highlights(pivot_cells=[(r, c)], target_cells=clear_targets),
                        },
                    ],
                    clear_cells=clear_targets,
                    wiki_url="",
                )

    # 1..39. Ordered human strategies (Basic -> Tough -> Diabolical -> Extreme)
    step = _find_logical_step(
        board,
        cands,
        is_unique,
        original_board=original_board,
        max_tier="Extreme",
    )
    if step is not None:
        return step

    # Extreme fallback bridge (Forcing Nets / Exocet / POM)
    return _build_extreme_fallback(board, cands)


def solve_with_max_tier(
    board: Board,
    max_tier: str = "Diabolical",
    max_steps: int = 250,
) -> Tuple[bool, str]:
    """Simulates logical solving up to `max_tier` and returns `(is_solved, highest_tier_used)`."""
    work = [row[:] for row in board]
    solutions = _solve_board_cached(work)
    is_unique = len(solutions) == 1
    cands = _build_peer_candidates(work)
    highest_tier = "Basic"

    for _ in range(max_steps):
        if all(val != 0 for row in work for val in row):
            return _is_board_valid_and_complete(work), highest_tier

        step = _find_logical_step(
            work,
            cands,
            is_unique,
            original_board=board,
            max_tier=max_tier,
        )
        if step is None:
            return False, highest_tier

        step_tier = step.get("tier", "Basic")
        if _TIER_ORDER.get(step_tier, 0) > _TIER_ORDER.get(highest_tier, 0):
            highest_tier = step_tier

        comp = step["expected_completion"]
        progressed = False
        for p in comp["placements"]:
            r, c = p["cell"]
            d = p["digit"]
            if work[r][c] == 0:
                work[r][c] = d
                cands[r][c].clear()
                for pr, pc in PEERS[(r, c)]:
                    cands[pr][pc].discard(d)
                progressed = True

        for e in comp["eliminations"]:
            r, c = e["cell"]
            for d in e["digits"]:
                if d in cands[r][c]:
                    cands[r][c].discard(d)
                    progressed = True

        if not progressed:
            return False, highest_tier

    return False, highest_tier


def is_human_solvable(
    board: Board,
    max_steps: int = 250,
    max_tier: str = "Diabolical",
) -> bool:
    """Returns True if `board` can be fully solved using logical strategies up to `max_tier`."""
    solved, _ = solve_with_max_tier(board, max_tier=max_tier, max_steps=max_steps)
    return solved
