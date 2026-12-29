"""SudokuWiki-aligned pure-Python human strategy solver and progressive hint engine.

Provides:
- `get_next_hint(board, original_board, pencil_marks, manual_removals)`:
  Pre-flight conflict/mistake checks followed by 21 ordered human strategies
  (Basic -> Tough -> Diabolical -> Extreme fallback), returning 3 progressive
  Socratic hint stages without playing the move for the user.
- `is_human_solvable(board)`:
  Fast logical solver simulation used to verify that generated "hard" puzzles
  can be solved cleanly by human strategies (Basic + Tough + XY-Chain).
"""

from collections import deque
from functools import lru_cache
from itertools import combinations
from typing import Deque, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

Board = List[List[int]]
CandsGrid = List[List[Set[int]]]
Cell = Tuple[int, int]

GRID_SIZE = 9
ROW_LABELS = ("A", "B", "C", "D", "E", "F", "G", "H", "J")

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
    "hidden_triple": "https://www.sudokuwiki.org/Hidden_Candidates",
    "bug_plus_one": "https://www.sudokuwiki.org/BUG",
    "x_wing": "https://www.sudokuwiki.org/X_Wing_Strategy",
    "unique_rectangle_1": "https://www.sudokuwiki.org/Unique_Rectangles",
    "unique_rectangle_2": "https://www.sudokuwiki.org/Unique_Rectangles",
    "unique_rectangle_4": "https://www.sudokuwiki.org/Unique_Rectangles",
    "skyscraper": "https://www.sudokuwiki.org/Skyscraper",
    "two_string_kite": "https://www.sudokuwiki.org/2_String_Kite",
    "y_wing": "https://www.sudokuwiki.org/Y_Wing_Strategy",
    "xyz_wing": "https://www.sudokuwiki.org/XYZ_Wing",
    "w_wing": "https://www.sudokuwiki.org/W_Wing",
    "empty_rectangle": "https://www.sudokuwiki.org/Empty_Rectangles",
    "simple_colouring_trap": "https://www.sudokuwiki.org/Simple_Colouring",
    "simple_colouring_wrap": "https://www.sudokuwiki.org/Simple_Colouring",
    "naked_quad": "https://www.sudokuwiki.org/Naked_Candidates",
    "hidden_quad": "https://www.sudokuwiki.org/Hidden_Candidates",
    "swordfish": "https://www.sudokuwiki.org/Sword_Fish_Strategy",
    "xy_chain": "https://www.sudokuwiki.org/XY_Chains",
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
    return {
        "move_kind": move_kind,
        "strategy_id": strategy_id,
        "strategy_name": strategy_name,
        "tier": tier,
        "wiki_url": resolved_url,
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
            # Locked Pair bonus: if 2 cells share both a Box and a Row/Col, eliminate in both houses
            if size == 2:
                (r1, c1), (r2, c2) = combo
                if box_index(r1, c1) == box_index(r2, c2):
                    if unit_type == "box":
                        if r1 == r2:
                            elim_scope |= set(ROW_UNITS[r1]) - combo_set
                            extra_house_label = f" and {row_name(r1)}"
                        elif c1 == c2:
                            elim_scope |= set(COL_UNITS[c1]) - combo_set
                            extra_house_label = f" and {col_name(c1)}"
                    else:
                        elim_scope |= set(BOX_UNITS[box_index(r1, c1)]) - combo_set
                        extra_house_label = f" and {box_name(box_index(r1, c1))}"

            elims: Dict[Cell, Set[int]] = {}
            for er, ec in sorted(elim_scope):
                if board[er][ec] == 0:
                    rem = cands[er][ec] & union_digits
                    if rem:
                        elims[(er, ec)] = rem

            if elims:
                is_locked = bool(extra_house_label)
                use_id = "locked_pair" if is_locked else strat_id
                use_name = "Locked Pair" if is_locked else strat_name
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
    strat_id = "x_wing" if size == 2 else "swordfish"
    strat_name = "X-Wing" if size == 2 else "Swordfish"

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
                        tier="Tough",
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
                        tier="Tough",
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
# Tier 3 — Diabolical Strategy (XY-Chain) & Extreme Fallback
# ---------------------------------------------------------------------------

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


def _find_logical_step(board: Board, cands: CandsGrid, has_unique_solution: bool) -> Optional[dict]:
    """Runs the 21 ordered SudokuWiki human strategies and returns the first actionable move."""
    detectors = (
        lambda: _find_full_house(board, cands),
        lambda: _find_hidden_single(board, cands),
        lambda: _find_naked_single(board, cands),
        lambda: _find_naked_subset(board, cands, 2),
        lambda: _find_pointing_tuple(board, cands),
        lambda: _find_box_line_reduction(board, cands),
        lambda: _find_hidden_subset(board, cands, 2),
        lambda: _find_naked_subset(board, cands, 3),
        lambda: _find_hidden_subset(board, cands, 3),
        lambda: _find_bug_plus_one(board, cands, has_unique_solution),
        lambda: _find_fish(board, cands, 2),
        lambda: _find_unique_rectangle(board, cands, has_unique_solution),
        lambda: _find_skyscraper(board, cands),
        lambda: _find_two_string_kite(board, cands),
        lambda: _find_y_wing(board, cands),
        lambda: _find_xyz_wing(board, cands),
        lambda: _find_w_wing(board, cands),
        lambda: _find_empty_rectangle(board, cands),
        lambda: _find_simple_colouring(board, cands),
        lambda: _find_naked_subset(board, cands, 4),
        lambda: _find_hidden_subset(board, cands, 4),
        lambda: _find_fish(board, cands, 3),
        lambda: _find_xy_chain(board, cands),
    )
    for detect in detectors:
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
        else "Open the current board in SudokuWiki to explore the next Extreme chain step."
    )
    return _make_result(
        move_kind="extreme_fallback",
        strategy_id="extreme_fallback",
        strategy_name="Extreme Strategy Needed",
        tier="Extreme",
        needs_pencil_marks=True,
        stages=[
            {
                "title": "Step 1 of 3 · Beyond Standard Tough / XY-Chain Moves",
                "text": "No Basic, Tough, or XY-Chain move is available right now — this position needs an Extreme chain (such as an AIC, ALS, or Finned Fish).",
                "highlights": _make_highlights(),
            },
            {
                "title": "Step 2 of 3 · Suggested Starting Cell",
                "text": focus_text,
                "highlights": _make_highlights(pivot_cells=focus),
            },
            {
                "title": "Step 3 of 3 · Inspect in SudokuWiki Solver",
                "text": "Use 'Open in SudokuWiki ↗' below to view the full Extreme chain diagram without giving away the rest of the puzzle.",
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

    # 1..21. Ordered human strategies
    step = _find_logical_step(board, cands, is_unique)
    if step is not None:
        return step

    # 22. Extreme fallback bridge
    return _build_extreme_fallback(board, cands)


def is_human_solvable(board: Board, max_steps: int = 250) -> bool:
    """Returns True if `board` can be fully solved using our Basic + Tough + XY-Chain strategies."""
    work = [row[:] for row in board]
    solutions = _solve_board_cached(work)
    is_unique = len(solutions) == 1
    cands = _build_peer_candidates(work)

    for _ in range(max_steps):
        if all(val != 0 for row in work for val in row):
            return _is_board_valid_and_complete(work)

        step = _find_logical_step(work, cands, is_unique)
        if step is None:
            return False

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
            return False

    return False
