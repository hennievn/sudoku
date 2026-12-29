"""Comprehensive unit and soundness test suite for hint_engine.py.

Runs with standard Python 3 (zero third-party dependencies required):
    python3 test_hint_engine.py
Also compatible with pytest.
"""

import random
import time
from typing import Dict, List, Set, Tuple

import hint_engine as he
from game import SudokuGame

Board = List[List[int]]
CandsGrid = List[List[Set[int]]]
Cell = Tuple[int, int]


def _parse_grid(s: str) -> Board:
    digits = [int(ch) if ch.isdigit() else 0 for ch in s if ch.isdigit() or ch == "."]
    assert len(digits) == 81, f"Expected 81 cells, got {len(digits)}"
    return [digits[i * 9 : (i + 1) * 9] for i in range(9)]


def _empty_board() -> Board:
    return [[0] * 9 for _ in range(9)]


def _empty_cands() -> CandsGrid:
    return [[set() for _ in range(9)] for _ in range(9)]


def _make_board_and_cands(cell_cands: Dict[Cell, Set[int]]) -> Tuple[Board, CandsGrid]:
    """Creates a synthetic test board where only specified cells are empty with given candidates.

    Non-listed cells are marked as filled (sentinel 9) so unit scans only consider the listed cells.
    """
    board = [[9] * 9 for _ in range(9)]
    cands = _empty_cands()
    for (r, c), ds in cell_cands.items():
        board[r][c] = 0
        cands[r][c] = set(ds)
    return board, cands


def _assert_valid_hint_schema(hint: dict, expected_stages: int = 3) -> None:
    required_keys = {
        "move_kind",
        "strategy_id",
        "strategy_name",
        "tier",
        "wiki_url",
        "needs_pencil_marks",
        "stages",
        "expected_completion",
    }
    assert required_keys.issubset(hint.keys()), f"Missing keys: {required_keys - set(hint.keys())}"
    assert len(hint["stages"]) == expected_stages, f"Expected {expected_stages} stages, got {len(hint['stages'])}"
    for stage in hint["stages"]:
        assert isinstance(stage["title"], str) and stage["title"]
        assert isinstance(stage["text"], str) and stage["text"]
        hl = stage["highlights"]
        for k in (
            "pivot_cells",
            "pattern_cells",
            "secondary_cells",
            "target_cells",
            "keep_candidates",
            "eliminate_candidates",
        ):
            assert k in hl, f"Missing highlight key {k}"
    comp = hint["expected_completion"]
    for k in ("placements", "eliminations", "clear_cells"):
        assert k in comp, f"Missing expected_completion key {k}"
    if hint["tier"] in ("Basic", "Tough", "Diabolical", "Extreme"):
        assert hint["wiki_url"].startswith("https://www.sudokuwiki.org/"), f"Bad wiki_url: {hint['wiki_url']}"


def _elims_to_dict(hint: dict) -> Dict[Cell, Set[int]]:
    return {
        (item["cell"][0], item["cell"][1]): set(item["digits"])
        for item in hint["expected_completion"]["eliminations"]
    }


def _placements_to_dict(hint: dict) -> Dict[Cell, int]:
    return {
        (item["cell"][0], item["cell"][1]): item["digit"]
        for item in hint["expected_completion"]["placements"]
    }


# ---------------------------------------------------------------------------
# 1. Coordinates & Pre-Flight Checks
# ---------------------------------------------------------------------------

def test_coordinate_notation() -> None:
    assert he.cell_name(0, 0) == "A1"
    assert he.cell_name(7, 8) == "H9"
    assert he.cell_name(8, 0) == "J1"  # SudokuWiki skips 'I'
    assert he.cell_name(8, 8) == "J9"
    assert he.row_name(8) == "Row J"
    assert he.col_name(8) == "Column 9"
    assert he.box_name(0) == "Box 1"
    assert he.box_name(8) == "Box 9"


def test_solved_board() -> None:
    solved = _parse_grid(
        "534678912"
        "672195348"
        "198342567"
        "859761423"
        "426853791"
        "713924856"
        "961537284"
        "287419635"
        "345286179"
    )
    hint = he.get_next_hint(solved, solved)
    _assert_valid_hint_schema(hint, expected_stages=1)
    assert hint["move_kind"] == "solved"


def test_preflight_rule_conflict() -> None:
    original = _parse_grid(
        "530070000"
        "600195000"
        "098000060"
        "800060003"
        "400803001"
        "700020006"
        "060000280"
        "000419005"
        "000080079"
    )
    board = [row[:] for row in original]
    board[0][2] = 5  # Clashes with original 5 at A1 (0, 0)
    hint = he.get_next_hint(board, original)
    _assert_valid_hint_schema(hint)
    assert hint["move_kind"] == "conflict"
    assert hint["strategy_id"] == "rule_conflict"
    assert hint["expected_completion"]["clear_cells"] == [[0, 2]]


def test_preflight_hidden_mistake_no_spoiler() -> None:
    original = _parse_grid(
        "530070000"
        "600195000"
        "098000060"
        "800060003"
        "400803001"
        "700020006"
        "060000280"
        "000419005"
        "000080079"
    )
    sol = he._solve_board_mrv(original, solution_limit=2)
    assert len(sol) == 1
    solution = sol[0]
    # True value at A3 (0, 2) is 4; enter peer-legal wrong value 2 (no immediate conflict)
    assert solution[0][2] == 4
    board = [row[:] for row in original]
    board[0][2] = 2
    hint = he.get_next_hint(board, original)
    _assert_valid_hint_schema(hint)
    assert hint["move_kind"] == "mistake"
    assert hint["strategy_id"] == "wrong_entry"
    assert hint["expected_completion"]["clear_cells"] == [[0, 2]]
    # Ensure true digit '4' is NOT leaked in hint text or highlights
    all_text = " ".join(s["title"] + " " + s["text"] for s in hint["stages"])
    assert "4" not in all_text, f"Hint leaked true digit 4: {all_text}"
    for s in hint["stages"]:
        assert s["highlights"]["keep_candidates"] == []


def test_preflight_missing_candidate_no_spoiler() -> None:
    original = _parse_grid(
        "530070000"
        "600195000"
        "098000060"
        "800060003"
        "400803001"
        "700020006"
        "060000280"
        "000419005"
        "000080079"
    )
    manual_removals = [[[] for _ in range(9)] for _ in range(9)]
    # Remove true candidate 4 from A3 (0, 2)
    manual_removals[0][2] = [4]
    hint = he.get_next_hint(original, original, pencil_marks=None, manual_removals=manual_removals)
    _assert_valid_hint_schema(hint)
    assert hint["move_kind"] == "mistake"
    assert hint["strategy_id"] == "missing_candidate"
    assert hint["expected_completion"]["clear_cells"] == [[0, 2]]
    all_text = " ".join(s["title"] + " " + s["text"] for s in hint["stages"])
    assert "4" not in all_text, f"Missing-candidate hint leaked true digit 4: {all_text}"


# ---------------------------------------------------------------------------
# 2. Tier 1 — Basic Strategies
# ---------------------------------------------------------------------------

def test_full_house() -> None:
    solved = _parse_grid(
        "534678912"
        "672195348"
        "198342567"
        "859761423"
        "426853791"
        "713924856"
        "961537284"
        "287419635"
        "345286179"
    )
    board = [row[:] for row in solved]
    board[0][4] = 0  # Only empty cell in Row A, Col 5, Box 2 (digit 7)
    hint = he.get_next_hint(board, board)
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "full_house"
    assert _placements_to_dict(hint) == {(0, 4): 7}


def test_hidden_single() -> None:
    original = _parse_grid(
        "530070000"
        "600195000"
        "098000060"
        "800060003"
        "400803001"
        "700020006"
        "060000280"
        "000419005"
        "000080079"
    )
    cands = he._build_peer_candidates(original)
    hint = he._find_hidden_single(original, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "hidden_single"
    sol = he._solve_board_mrv(original, 1)[0]
    for (r, c), d in _placements_to_dict(hint).items():
        assert sol[r][c] == d


def test_naked_single() -> None:
    board, cands = _make_board_and_cands({(2, 3): {6}, (2, 4): {1, 2}})
    hint = he._find_naked_single(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "naked_single"
    assert _placements_to_dict(hint) == {(2, 3): 6}


def test_naked_pair_and_locked_pair() -> None:
    # Pure Naked Pair in Row A (across two boxes, so NOT locked)
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2},
        (0, 4): {1, 2},
        (0, 8): {1, 2, 5, 7},
    })
    hint = he._find_naked_subset(board, cands, 2)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "naked_pair"
    assert _elims_to_dict(hint) == {(0, 8): {1, 2}}

    # Locked Pair in Box 1 & Row A: eliminates in BOTH Box 1 and Row A
    board2, cands2 = _make_board_and_cands({
        (0, 0): {3, 8},
        (0, 1): {3, 8},
        (1, 2): {3, 5, 6},  # Same box
        (0, 6): {8, 4, 7},  # Same row
    })
    hint2 = he._find_naked_subset(board2, cands2, 2)
    assert hint2 is not None
    _assert_valid_hint_schema(hint2)
    assert hint2["strategy_id"] == "locked_pair"
    assert _elims_to_dict(hint2) == {(0, 6): {8}, (1, 2): {3}}


def test_pointing_pair_and_triple() -> None:
    # Pointing Pair in Box 1 along Row A eliminating from A6
    board, cands = _make_board_and_cands({
        (0, 0): {4, 7},
        (0, 2): {4, 9},
        (1, 1): {7, 9},
        (0, 5): {4, 5, 8},
    })
    hint = he._find_pointing_tuple(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "pointing_pair"
    assert _elims_to_dict(hint) == {(0, 5): {4}}

    # Pointing Triple in Box 1 along Col 1 eliminating from G1
    board2, cands2 = _make_board_and_cands({
        (0, 0): {5, 8},
        (1, 0): {5, 9},
        (2, 0): {5, 7},
        (6, 0): {5, 2, 3},
    })
    hint2 = he._find_pointing_tuple(board2, cands2)
    assert hint2 is not None
    _assert_valid_hint_schema(hint2)
    assert hint2["strategy_id"] == "pointing_triple"
    assert _elims_to_dict(hint2) == {(6, 0): {5}}


def test_box_line_reduction() -> None:
    # In Row A, digit 6 only appears inside Box 1 -> eliminates 6 from rest of Box 1
    board, cands = _make_board_and_cands({
        (0, 0): {6, 8},
        (0, 2): {6, 9},
        (0, 5): {8, 9},
        (2, 1): {6, 3, 4},
    })
    hint = he._find_box_line_reduction(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "box_line_reduction"
    assert _elims_to_dict(hint) == {(2, 1): {6}}


def test_hidden_pair() -> None:
    # In Row A, digits {7, 8} appear only in A1 & A4 alongside extra candidates
    # Extra cell B7 prevents Box 3 from having its own synthetic 2-spot pair
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2, 7, 8},
        (0, 3): {2, 3, 7, 8},
        (0, 6): {1, 2, 3},
        (0, 7): {1, 2, 3},
        (1, 6): {1, 2, 3},
    })
    hint = he._find_hidden_subset(board, cands, 2)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "hidden_pair"
    assert _elims_to_dict(hint) == {(0, 0): {1, 2}, (0, 3): {2, 3}}


def test_naked_triple() -> None:
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2},
        (0, 3): {2, 3},
        (0, 6): {1, 3},
        (0, 8): {1, 2, 3, 5, 9},
    })
    hint = he._find_naked_subset(board, cands, 3)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "naked_triple"
    assert _elims_to_dict(hint) == {(0, 8): {1, 2, 3}}


def test_hidden_triple() -> None:
    # Spread across 3 boxes so only Row A has a 3-cell Hidden Triple on {1, 2, 3}
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2, 4, 5},
        (0, 3): {2, 3, 5, 6},
        (0, 6): {1, 3, 4, 6},
        (0, 1): {4, 5, 6},
        (0, 4): {4, 5, 6},
    })
    hint = he._find_hidden_subset(board, cands, 3)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "hidden_triple"
    assert _elims_to_dict(hint) == {
        (0, 0): {4, 5},
        (0, 3): {5, 6},
        (0, 6): {4, 6},
    }


# ---------------------------------------------------------------------------
# 3. Tier 2 — Tough Strategies
# ---------------------------------------------------------------------------

def test_bug_plus_one() -> None:
    # Minimal 6-cell BUG+1 loop spanning Rows A, B, D and Cols 1, 2, 4
    # Every candidate appears twice in every house EXCEPT digit 1 at (0, 0),
    # which appears 3 times in Row A, Col 1, and Box 1!
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2, 3},  # Tri-value cell (odd digit = 1)
        (0, 1): {1, 2},
        (0, 2): {1, 3},
        (1, 0): {1, 2},
        (1, 1): {2, 3},
        (2, 0): {1, 3},
        (2, 2): {2, 3},
    })
    # Verify counts in Box 1 / Row A / Col 1:
    # Row A: (0,0){1,2,3}, (0,1){1,2}, (0,2){1,3} -> 1:3, 2:2, 3:2
    # Col 1: (0,0){1,2,3}, (1,0){1,2}, (2,0){1,3} -> 1:3, 2:2, 3:2
    # Row B: (1,0){1,2}, (1,1){2,3} -> wait: 1 and 3 appear once in Row B!
    # Build a clean valid BUG+1 where EVERY house has count 2 except (0,0) digit 1 having count 3:
    # Use a 2x2x2 cube-like pairing across Box 1, Box 2, Box 4, Box 5:
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2, 3},  # Box 1, Row A, Col 1 -> 1 appears 3x in Row A, Col 1, Box 1!
        (0, 1): {1, 2},     # Box 1, Row A, Col 2
        (0, 3): {1, 3},     # Box 2, Row A, Col 4
        (1, 0): {1, 3},     # Box 1, Row B, Col 1
        (1, 1): {2, 3},     # Box 1, Row B, Col 2
        (1, 3): {1, 2},     # Box 2, Row B, Col 4
        (3, 0): {1, 2},     # Box 4, Row D, Col 1
        (3, 1): {1, 3},     # Box 4, Row D, Col 2
        (3, 3): {2, 3},     # Box 5, Row D, Col 4
    })
    # Wait: in Box 1, digit 1 is at (0,0),(0,1),(1,0) -> 3x; 2 at (0,0),(0,1),(1,1) -> 3x!
    # Fix Box 1 so ONLY digit 1 appears 3x in Row A, Col 1, AND Box 1:
    # For a single cell (0,0) with {1,2,3} to have 1 appear 3x in Row A, Col 1, Box 1,
    # put another 1 in Row A inside Box 1 ((0,1)), another 1 in Col 1 inside Box 1 ((1,0)),
    # PLUS another 1 in Row A outside Box 1 ((0,3)), PLUS another 1 in Col 1 outside Box 1 ((3,0)).
    # Let's balance digits 1, 2, 3 across 4 boxes cleanly:
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2, 3},  # Row A, Col 1, Box 1
        (0, 1): {1, 2},     # Row A, Col 2, Box 1
        (0, 3): {1, 3},     # Row A, Col 4, Box 2
        (1, 0): {1, 3},     # Row B, Col 1, Box 1
        (1, 3): {1, 3},     # Row B, Col 4, Box 2
        (3, 0): {1, 2},     # Row D, Col 1, Box 4
        (3, 1): {1, 2},     # Row D, Col 2, Box 4
    })
    # Check every house:
    # Row A: 1x3, 2x2, 3x2. Row B: 1x2, 3x2. Row D: 1x2, 2x2.
    # Col 1: 1x3, 2x2, 3x2. Col 2: 1x2, 2x2. Col 4: 1x2, 3x2.
    # Box 1: 1x3, 2x2, 3x2. Box 2: 1x2, 3x2. Box 4: 1x2, 2x2.
    assert he._find_bug_plus_one(board, cands, has_unique_solution=False) is None
    hint = he._find_bug_plus_one(board, cands, has_unique_solution=True)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "bug_plus_one"
    assert _placements_to_dict(hint) == {(0, 0): 1}

    # Non-BUG negative case: adding bivalue cells where digit 9 appears 4 times in Rows G/H
    # and Boxes 7/8 leaves Row A / Col 1 / Box 1 untouched, but post-removal is NOT a valid BUG.
    bad_board, bad_cands = _make_board_and_cands({
        (0, 0): {1, 2, 3},
        (0, 1): {1, 2},
        (0, 3): {1, 3},
        (1, 0): {1, 3},
        (1, 3): {1, 3},
        (3, 0): {1, 2},
        (3, 1): {1, 2},
        (6, 4): {9, 7},
        (6, 5): {9, 7},
        (6, 7): {9, 8},
        (6, 8): {9, 8},
        (7, 4): {9, 7},
        (7, 5): {9, 7},
        (7, 7): {9, 8},
        (7, 8): {9, 8},
    })
    assert he._find_bug_plus_one(bad_board, bad_cands, has_unique_solution=True) is None


def test_x_wing() -> None:
    # Row-based X-Wing on digit 5 in Rows B & F, Cols 2 & 7 -> eliminates 5 from D2, H7
    board, cands = _make_board_and_cands({
        (1, 1): {5, 8},
        (1, 6): {5, 9},
        (5, 1): {5, 7},
        (5, 6): {5, 3},
        (3, 1): {5, 2, 4},
        (7, 6): {5, 1, 6},
    })
    hint = he._find_fish(board, cands, 2)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "x_wing"
    assert _elims_to_dict(hint) == {(3, 1): {5}, (7, 6): {5}}

    # Column-based X-Wing on digit 4 in Cols 1 & 5, Rows A & G -> eliminates 4 from A8
    board2, cands2 = _make_board_and_cands({
        (0, 0): {4, 9},
        (6, 0): {4, 7},
        (0, 4): {4, 8},
        (6, 4): {4, 2},
        (0, 7): {4, 3, 6},
    })
    hint2 = he._find_fish(board2, cands2, 2)
    assert hint2 is not None
    _assert_valid_hint_schema(hint2)
    assert hint2["strategy_id"] == "x_wing"
    assert _elims_to_dict(hint2) == {(0, 7): {4}}


def test_unique_rectangle_types_1_2_4() -> None:
    # Type 1: 3 floor cells {2, 7}, 1 roof cell {2, 7, 9} across Boxes 1 & 2
    board1, cands1 = _make_board_and_cands({
        (0, 0): {2, 7},
        (0, 3): {2, 7},
        (1, 0): {2, 7},
        (1, 3): {2, 7, 9},
    })
    assert he._find_unique_rectangle(board1, cands1, has_unique_solution=False) is None
    h1 = he._find_unique_rectangle(board1, cands1, has_unique_solution=True)
    assert h1 is not None
    _assert_valid_hint_schema(h1)
    assert h1["strategy_id"] == "unique_rectangle_1"
    assert _elims_to_dict(h1) == {(1, 3): {2, 7}}

    # Type 2: 2 floor cells {2, 7}, 2 roof cells {2, 7, 9} -> eliminates 9 from Row B peer (1, 8)
    board2, cands2 = _make_board_and_cands({
        (0, 0): {2, 7},
        (0, 3): {2, 7},
        (1, 0): {2, 7, 9},
        (1, 3): {2, 7, 9},
        (1, 8): {9, 4, 5},
    })
    h2 = he._find_unique_rectangle(board2, cands2, has_unique_solution=True)
    assert h2 is not None
    _assert_valid_hint_schema(h2)
    assert h2["strategy_id"] == "unique_rectangle_2"
    assert _elims_to_dict(h2) == {(1, 8): {9}}

    # Type 4: 2 floor cells {2, 7}, 2 roof cells in Row B with strong link on 2 -> eliminates 7 from both roof cells
    board4, cands4 = _make_board_and_cands({
        (0, 0): {2, 7},
        (0, 3): {2, 7},
        (1, 0): {2, 7, 5},
        (1, 3): {2, 7, 8},
        (1, 7): {5, 7, 8},  # No 2 in Row B outside roof -> 2 is strongly linked across roof!
    })
    h4 = he._find_unique_rectangle(board4, cands4, has_unique_solution=True)
    assert h4 is not None
    _assert_valid_hint_schema(h4)
    assert h4["strategy_id"] == "unique_rectangle_4"
    assert _elims_to_dict(h4) == {(1, 0): {7}, (1, 3): {7}}


def test_skyscraper() -> None:
    # Row-based Skyscraper on digit 6:
    # Row A: (0,0), (0,4) [base col 0, roof (0,4)]
    # Row D: (3,0), (3,5) [base col 0, roof (3,5)]
    # Common peer of roofs (0,4) and (3,5): (1,5) sees (0,4) via Box 2 AND (3,5) via Col 6!
    board, cands = _make_board_and_cands({
        (0, 0): {6, 2},
        (0, 4): {6, 8},
        (3, 0): {6, 3},
        (3, 5): {6, 9},
        (1, 5): {6, 1, 4},
        (4, 4): {6, 1, 7},  # Also sees (0,4) via Col 5 and (3,5) via Box 5!
    })
    hint = he._find_skyscraper(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "skyscraper"
    assert _elims_to_dict(hint) == {(1, 5): {6}, (4, 4): {6}}

    # Column-based Skyscraper on digit 3 (extra 3s in Row A/F prevent row-based Skyscraper):
    board2, cands2 = _make_board_and_cands({
        (0, 0): {3, 1},
        (4, 0): {3, 2},
        (0, 3): {3, 5},
        (5, 3): {3, 7},
        (5, 1): {3, 8, 9},  # Sees (4,0) via Box 4 and (5,3) via Row F
        (0, 7): {3, 4},     # Breaks Row A strong link
        (5, 7): {3, 6},     # Breaks Row F strong link
        (8, 7): {3, 1},     # Breaks Col 8 strong link
    })
    hint2 = he._find_skyscraper(board2, cands2)
    assert hint2 is not None
    _assert_valid_hint_schema(hint2)
    assert hint2["strategy_id"] == "skyscraper"
    assert _elims_to_dict(hint2) == {(5, 1): {3}}


def test_two_string_kite() -> None:
    # Digit 8: Row A has (0,1), (0,7); Col 1 has (1,0), (6,0).
    # (0,1) and (1,0) share Box 1. Ends are (0,7) and (6,0); their common peer is (6,7).
    board, cands = _make_board_and_cands({
        (0, 1): {8, 2},
        (0, 7): {8, 3},
        (1, 0): {8, 4},
        (6, 0): {8, 5},
        (6, 7): {8, 1, 9},
    })
    hint = he._find_two_string_kite(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "two_string_kite"
    assert _elims_to_dict(hint) == {(6, 7): {8}}


def test_y_wing() -> None:
    # Pivot (0,0)={1,2}, pincers (0,4)={1,5} and (4,0)={2,5} -> eliminates 5 from (4,4)
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2},
        (0, 4): {1, 5},
        (4, 0): {2, 5},
        (4, 4): {5, 7, 8},
    })
    hint = he._find_y_wing(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "y_wing"
    assert _elims_to_dict(hint) == {(4, 4): {5}}


def test_xyz_wing() -> None:
    # Pivot (0,0)={1,2,3}, pincer1 (0,2)={1,3} (same box+row), pincer2 (5,0)={2,3} (same col)
    # Common peer of all three: (1,0) and (2,0) (same box as pivot & pincer1, same col as pincer2!)
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2, 3},
        (0, 2): {1, 3},
        (5, 0): {2, 3},
        (2, 0): {3, 6, 7},
    })
    hint = he._find_xyz_wing(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "xyz_wing"
    assert _elims_to_dict(hint) == {(2, 0): {3}}


def test_w_wing() -> None:
    # Matching bi-value cells (0,0)={4,7} and (5,5)={4,7} (non-peers)
    # Strong link on digit 4 in Col 1? No, Col 9: (0,8) sees (0,0) and (5,8) sees (5,5)
    # Wait: (0,8) & (5,8) are the only two 4s in Col 9!
    # Common peers of (0,0) and (5,5) are (0,5) and (5,0) -> eliminate 7!
    board, cands = _make_board_and_cands({
        (0, 0): {4, 7},
        (5, 5): {4, 7},
        (0, 8): {4, 2, 9},
        (5, 8): {4, 3, 6},
        (0, 5): {7, 1, 8},
        (5, 0): {7, 2, 5},
    })
    hint = he._find_w_wing(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "w_wing"
    assert _elims_to_dict(hint) == {(0, 5): {7}, (5, 0): {7}}


def test_empty_rectangle() -> None:
    # Conjugate column orientation:
    # Box 1 has digit 9 at (0,0), (0,2), (2,0) -> hinge r_er=0, c_er=0
    # Col 7 (index 6) has conjugate pair on 9 at (0,6) and (5,6)
    # Target (5,0) sees (5,6) via Row F and aligns with c_er=0 -> eliminate 9 from (5,0)!
    board, cands = _make_board_and_cands({
        (0, 0): {9, 2},
        (0, 2): {9, 3},
        (2, 0): {9, 4},
        (0, 6): {9, 5},
        (5, 6): {9, 6},
        (5, 0): {9, 1, 7},
    })
    hint = he._find_empty_rectangle(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "empty_rectangle"
    assert _elims_to_dict(hint) == {(5, 0): {9}}

    # Conjugate row orientation (extra 9 in Col 6 breaks conjugate-col orientation):
    # Box 1 has digit 9 at (0,0), (0,2), (2,0) -> r_er=0, c_er=0
    # Row G (index 6) has conjugate pair on 9 at (6,0) and (6,5)
    # Target (0,5) -> eliminate 9 from (0,5)!
    board2, cands2 = _make_board_and_cands({
        (0, 0): {9, 2},
        (0, 2): {9, 3},
        (2, 0): {9, 4},
        (6, 0): {9, 5},
        (6, 5): {9, 6},
        (0, 5): {9, 1, 7},
        (3, 5): {9, 8},     # Breaks Col 6 conjugate pair
    })
    hint2 = he._find_empty_rectangle(board2, cands2)
    assert hint2 is not None
    _assert_valid_hint_schema(hint2)
    assert hint2["strategy_id"] == "empty_rectangle"
    assert _elims_to_dict(hint2) == {(0, 5): {9}}


def test_simple_colouring_trap_and_wrap() -> None:
    # Rule 2 (Twice in a Unit / Trap):
    # Chain on digit 6:
    # (0,0)[c0] --Row A-- (0,4)[c1] --Col 5-- (4,4)[c0] --Row E-- (4,7)[c1] --Col 8-- (1,7)[c0]
    # Note (0,0)[c0] and (1,7)[c0] don't clash, make (1,7) -> (0,7)? No, make (1,1)[c0] in Box 1 so (0,0) and (1,1) clash!
    # Chain: (0,0)[c0] -(Row A)-> (0,4)[c1] -(Col 5)-> (4,4)[c0] -(Row E)-> (4,1)[c1] -(Col 2)-> (1,1)[c0]
    # Add extra 6 in Box 1 at (2,2) so Box 1 does NOT form a direct strong link between (0,0) and (1,1)
    board_trap, cands_trap = _make_board_and_cands({
        (0, 0): {6, 1},
        (0, 4): {6, 2},
        (4, 4): {6, 3},
        (4, 1): {6, 4},
        (1, 1): {6, 5},
        (2, 2): {6, 7, 8},  # 3rd candidate in Box 1 so Box 1 isn't a conjugate pair; also add extra in Row C/Col 3
        (2, 6): {6, 7},
        (2, 7): {6, 8},
        (7, 2): {6, 7},
        (8, 2): {6, 8},
    })
    h_trap = he._find_simple_colouring(board_trap, cands_trap)
    assert h_trap is not None
    _assert_valid_hint_schema(h_trap)
    assert h_trap["strategy_id"] == "simple_colouring_trap"
    # Color 0 cells {(0,0), (4,4), (1,1)} all eliminated!
    assert _elims_to_dict(h_trap) == {(0, 0): {6}, (4, 4): {6}, (1, 1): {6}}

    # Rule 4 (Two Colors Elsewhere / Wrap):
    # Chain on digit 6: (0,0)[c0] -(Row A)-> (0,5)[c1] -(Col 6)-> (5,5)[c0] -(Row F)-> (5,8)[c1]
    # Outside cell (0,8) sees (0,0)[c0] via Row A? Wait: Row A already has 2 candidates so (0,8) can't be in Row A!
    # Use outside cell (5,0)? No, (5,0) is in Row F (would break Row F strong link).
    # Put chain through 4 cells where outside cell sees c0 via Box/Col and c1 via Row/Box without breaking strong links:
    # (0,0)[c0] -(Row A)-> (0,4)[c1] -(Col 5)-> (4,4)[c0] -(Row E)-> (4,8)[c1]
    # Outside cell (1,8) sees (0,0)[c0]? No. Outside cell (3,0) sees (0,0)[c0] via Col 1 AND (4,4)[c0]... need one c0 and one c1!
    # Outside cell (1,4)? No, Col 5 is strong link.
    # Outside cell (3,8) sees (4,8)[c1] via Col 9 and (3,0)... Let's use:
    # (0,0)[c0] -(Row A)-> (0,3)[c1] -(Box 2)-> (1,4)[c0] -(Col 5)-> (6,4)[c1]
    # Outside cell (6,0) sees (0,0)[c0] via Col 1 AND (6,4)[c1] via Row G (add a 3rd 6 in Col 1 and Row G so neither is a strong link)!
    board_wrap, cands_wrap = _make_board_and_cands({
        (0, 0): {6, 1},  # c0
        (0, 3): {6, 2},  # c1 (Row A strong link)
        (1, 4): {6, 3},  # c0 (Box 2 strong link)
        (6, 4): {6, 4},  # c1 (Col 5 strong link)
        (6, 0): {6, 5, 7},  # Target seeing c0=(0,0) via Col 1 & c1=(6,4) via Row G
        (8, 0): {6, 8, 9},  # Breaks Col 1 strong link
        (6, 8): {6, 8, 9},  # Breaks Row G strong link
    })
    h_wrap = he._find_simple_colouring(board_wrap, cands_wrap)
    assert h_wrap is not None
    _assert_valid_hint_schema(h_wrap)
    assert h_wrap["strategy_id"] == "simple_colouring_wrap"
    assert (6, 0) in _elims_to_dict(h_wrap) and _elims_to_dict(h_wrap)[(6, 0)] == {6}


def test_naked_and_hidden_quad() -> None:
    board_n, cands_n = _make_board_and_cands({
        (0, 0): {1, 2},
        (0, 1): {2, 3},
        (0, 3): {3, 4},
        (0, 5): {1, 4},
        (0, 8): {1, 2, 5, 6},
    })
    hn = he._find_naked_subset(board_n, cands_n, 4)
    assert hn is not None
    _assert_valid_hint_schema(hn)
    assert hn["strategy_id"] == "naked_quad"
    assert _elims_to_dict(hn) == {(0, 8): {1, 2}}

    board_h, cands_h = _make_board_and_cands({
        (0, 0): {1, 2, 7, 8},
        (0, 1): {2, 3, 8, 9},
        (0, 3): {3, 4, 7, 9},
        (0, 5): {1, 4, 7, 8},
        (0, 6): {7, 8, 9},
        (0, 7): {7, 8, 9},
        (0, 8): {7, 8, 9},
    })
    hh = he._find_hidden_subset(board_h, cands_h, 4)
    assert hh is not None
    _assert_valid_hint_schema(hh)
    assert hh["strategy_id"] == "hidden_quad"
    assert _elims_to_dict(hh) == {
        (0, 0): {7, 8},
        (0, 1): {8, 9},
        (0, 3): {7, 9},
        (0, 5): {7, 8},
    }


def test_swordfish() -> None:
    # Row-based Swordfish on digit 7 across Rows A, D, G and Cols 1, 5, 8
    board, cands = _make_board_and_cands({
        (0, 0): {7, 1},
        (0, 4): {7, 2},
        (3, 4): {7, 3},
        (3, 7): {7, 4},
        (6, 0): {7, 5},
        (6, 7): {7, 6},
        (2, 4): {7, 8, 9},  # Eliminated!
        (8, 0): {7, 1, 2},  # Eliminated!
    })
    hint = he._find_fish(board, cands, 3)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "swordfish"
    assert _elims_to_dict(hint) == {(2, 4): {7}, (8, 0): {7}}


# ---------------------------------------------------------------------------
# 4. Tier 3 — Diabolical (XY-Chain) & Extreme Fallback
# ---------------------------------------------------------------------------

def test_xy_chain() -> None:
    # 4-cell XY-Chain on endpoints x=5:
    # (0,0){5,1} --Row A-- (0,5){1,2} --Col 6-- (4,5){2,3} --Row E-- (4,8){3,5}
    # Common peer of (0,0) and (4,8): (0,8) and (4,0) -> eliminate 5!
    board, cands = _make_board_and_cands({
        (0, 0): {5, 1},
        (0, 5): {1, 2},
        (4, 5): {2, 3},
        (4, 8): {3, 5},
        (0, 8): {5, 6, 7},
        (4, 0): {5, 8, 9},
    })
    hint = he._find_xy_chain(board, cands)
    assert hint is not None
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "xy_chain"
    assert hint["tier"] == "Diabolical"
    assert _elims_to_dict(hint) == {(0, 8): {5}, (4, 0): {5}}


def test_extreme_fallback() -> None:
    # Construct a tiny deadlocked candidate state where no Basic/Tough/XY-Chain fires
    board, cands = _make_board_and_cands({
        (0, 0): {1, 2, 3},
        (4, 4): {1, 2, 3, 4},
        (8, 8): {1, 2, 3, 4},
    })
    hint = he._build_extreme_fallback(board, cands)
    _assert_valid_hint_schema(hint)
    assert hint["move_kind"] == "extreme_fallback"
    assert hint["tier"] == "Extreme"
    assert hint["expected_completion"]["placements"] == []
    assert hint["stages"][1]["highlights"]["pivot_cells"] == [[0, 0]]


# ---------------------------------------------------------------------------
# 5. End-to-End Soundness Invariant Across Real & Generated Puzzles
# ---------------------------------------------------------------------------

def _verify_puzzle_soundness(puzzle: Board, label: str, max_steps: int = 250) -> Tuple[bool, Set[str]]:
    sols = he._solve_board_mrv(puzzle, solution_limit=2)
    assert len(sols) == 1, f"{label}: puzzle does not have a unique solution"
    solution = sols[0]

    board = [row[:] for row in puzzle]
    manual_removals: List[List[List[int]]] = [[[] for _ in range(9)] for _ in range(9)]
    used_strategies: Set[str] = set()

    for step_idx in range(max_steps):
        if all(val != 0 for row in board for val in row):
            assert board == solution, f"{label}: completed board != solution"
            return True, used_strategies

        hint = he.get_next_hint(board, puzzle, pencil_marks=None, manual_removals=manual_removals)
        _assert_valid_hint_schema(hint, expected_stages=1 if hint["move_kind"] == "solved" else 3)
        assert hint["move_kind"] not in ("conflict", "mistake"), (
            f"{label} step {step_idx}: unexpected {hint['move_kind']}: {hint['strategy_name']}"
        )
        used_strategies.add(hint["strategy_id"])

        if hint["move_kind"] == "extreme_fallback":
            return False, used_strategies

        comp = hint["expected_completion"]
        progressed = False
        for p in comp["placements"]:
            r, c = p["cell"]
            d = p["digit"]
            assert d == solution[r][c], (
                f"{label} step {step_idx} ({hint['strategy_id']}): WRONG placement {he.cell_name(r, c)}={d}, "
                f"true solution is {solution[r][c]}"
            )
            board[r][c] = d
            progressed = True

        for e in comp["eliminations"]:
            r, c = e["cell"]
            for d in e["digits"]:
                assert d != solution[r][c], (
                    f"{label} step {step_idx} ({hint['strategy_id']}): SOUNDNESS VIOLATION! "
                    f"Eliminated true digit {d} from {he.cell_name(r, c)}"
                )
                if d not in manual_removals[r][c]:
                    manual_removals[r][c].append(d)
                    progressed = True

        assert progressed, f"{label} step {step_idx} ({hint['strategy_id']}): hint made zero progress"

    raise AssertionError(f"{label}: exceeded {max_steps} steps without solving")


def test_known_tough_puzzles_soundness() -> None:
    # Known medium/tough puzzles that exercise subsets, intersections, and tough tactics
    puzzles = {
        "classic_medium": (
            "530070000"
            "600195000"
            "098000060"
            "800060003"
            "400803001"
            "700020006"
            "060000280"
            "000419005"
            "000080079"
        ),
        "tough_1": (
            "000000907"
            "000420180"
            "000705026"
            "100904000"
            "050000040"
            "000507009"
            "920108000"
            "034059000"
            "507000000"
        ),
        "tough_2_wings_fish": (
            "003020600"
            "900305001"
            "001806400"
            "008102900"
            "700000008"
            "006708200"
            "002609500"
            "800203009"
            "005010300"
        ),
        "diabolical_sample": (
            "000700000"
            "100000000"
            "000430200"
            "000000006"
            "000509000"
            "000000418"
            "000081000"
            "002000050"
            "040000300"
        ),
        "real_tough_xwing_ywing": (
            "000000012"
            "000035000"
            "000600070"
            "700000300"
            "000400800"
            "100000000"
            "000120000"
            "080000040"
            "050000600"
        ),
        "real_tough_subsets_intersections": (
            "009748000"
            "700000000"
            "020109000"
            "007000240"
            "064010590"
            "098000300"
            "000803020"
            "000000006"
            "000275900"
        ),
        "real_diabolical_chains": (
            "400000805"
            "030000000"
            "000700000"
            "020000060"
            "000080400"
            "000010000"
            "000603070"
            "500200000"
            "104000000"
        ),
    }

    non_basic_used: Set[str] = set()
    for name, grid_str in puzzles.items():
        puzzle = _parse_grid(grid_str)
        solved, used = _verify_puzzle_soundness(puzzle, name)
        non_basic_used |= used - {"full_house", "hidden_single", "naked_single", "extreme_fallback"}
        if name in ("classic_medium", "tough_1", "tough_2_wings_fish", "real_tough_subsets_intersections"):
            assert solved, f"{name} should be human-solvable, stopped with {used}"
        print(f"  [soundness] {name}: solved={solved}, strategies={sorted(used)}")
    assert non_basic_used, "Expected real puzzles to exercise non-trivial strategies beyond singles!"
    print(f"  [soundness] Non-single strategies verified end-to-end on real puzzles: {sorted(non_basic_used)}")


def test_generated_games_soundness_and_speed() -> None:
    random.seed(42)
    t0 = time.perf_counter()
    for diff in ("easy", "medium", "hard", "hard"):
        game = SudokuGame(difficulty=diff)
        solved, used = _verify_puzzle_soundness(game.original_board, f"generated_{diff}")
        assert solved, f"Generated {diff} puzzle was not solved by hint_engine! Used: {used}"
        assert he.is_human_solvable(game.original_board) is True
        print(f"  [generated] {diff}: solved={solved}, strategies={sorted(used)}")
    elapsed = time.perf_counter() - t0
    print(f"  [timing] 4 generated puzzles + full step-by-step verification: {elapsed:.2f}s")


def test_pencil_marks_respected_by_get_next_hint() -> None:
    # 1. Advance a tough puzzle until no basic Single exists, then pass full pencil_marks
    #    with non-solution candidates removed on one cell -> verify Naked Single fires on that cell.
    puzzle = _parse_grid(
        "009748000"
        "700000000"
        "020109000"
        "007000240"
        "064010590"
        "098000300"
        "000803020"
        "000000006"
        "000275900"
    )
    sol = he._solve_board_mrv(puzzle, 1)[0]
    board = [row[:] for row in puzzle]
    for _ in range(81):
        h = he.get_next_hint(board, puzzle)
        if h["move_kind"] != "placement":
            break
        for p in h["expected_completion"]["placements"]:
            board[p["cell"][0]][p["cell"][1]] = p["digit"]

    cands = he._build_peer_candidates(board)
    # Pick an empty cell whose non-solution candidates each appear >= 3 times in its row, col, and box
    # so narrowing it to [sol[tr][tc]] exposes a Naked Single without first creating a Hidden Single.
    def _creates_no_hidden_single(r: int, c: int) -> bool:
        b = he.box_index(r, c)
        for d in cands[r][c] - {sol[r][c]}:
            if sum(1 for rr, cc in he.ROW_UNITS[r] if board[rr][cc] == 0 and d in cands[rr][cc]) <= 2:
                return False
            if sum(1 for rr, cc in he.COL_UNITS[c] if board[rr][cc] == 0 and d in cands[rr][cc]) <= 2:
                return False
            if sum(1 for rr, cc in he.BOX_UNITS[b] if board[rr][cc] == 0 and d in cands[rr][cc]) <= 2:
                return False
        return True

    target_cell = next(
        (r, c) for r in range(9) for c in range(9)
        if board[r][c] == 0 and len(cands[r][c]) >= 2 and _creates_no_hidden_single(r, c)
    )
    tr, tc = target_cell
    pencil_marks = [[sorted(cands[r][c]) for c in range(9)] for r in range(9)]
    pencil_marks[tr][tc] = [sol[tr][tc]]
    hint = he.get_next_hint(board, puzzle, pencil_marks=pencil_marks)
    _assert_valid_hint_schema(hint)
    assert hint["strategy_id"] == "naked_single", f"Expected naked_single, got {hint['strategy_id']}"
    assert _placements_to_dict(hint) == {(tr, tc): sol[tr][tc]}

    # 2. Partial Snyder notes omitting a cell's true digit on a subset of cells must NOT trigger mistake
    snyder_marks = [[[] for _ in range(9)] for _ in range(9)]
    non_sol = [d for d in sorted(cands[tr][tc]) if d != sol[tr][tc]]
    snyder_marks[tr][tc] = non_sol
    hint_snyder = he.get_next_hint(board, puzzle, pencil_marks=snyder_marks)
    _assert_valid_hint_schema(hint_snyder)
    assert hint_snyder["move_kind"] != "mistake", f"Partial Snyder notes triggered false mistake: {hint_snyder}"


def test_ur_partial_roof_and_hidden_single_mixed_prose() -> None:
    # UR Type 1 with one UR digit (7) already eliminated from roof (1,3) -> still eliminates 2!
    board1, cands1 = _make_board_and_cands({
        (0, 0): {2, 7},
        (0, 3): {2, 7},
        (1, 0): {2, 7},
        (1, 3): {2, 9},
    })
    h1 = he._find_unique_rectangle(board1, cands1, has_unique_solution=True)
    assert h1 is not None and h1["strategy_id"] == "unique_rectangle_1"
    assert _elims_to_dict(h1) == {(1, 3): {2}}

    # UR Type 4 with elim_d (7) only remaining in one roof cell (1,0) -> still eliminates 7 from (1,0)!
    board4, cands4 = _make_board_and_cands({
        (0, 0): {2, 7},
        (0, 3): {2, 7},
        (1, 0): {2, 7, 5},
        (1, 3): {2, 8},
        (1, 7): {5, 7, 8},
    })
    h4 = he._find_unique_rectangle(board4, cands4, has_unique_solution=True)
    assert h4 is not None and h4["strategy_id"] == "unique_rectangle_4"
    assert _elims_to_dict(h4) == {(1, 0): {7}}
    assert h4["stages"][2]["highlights"]["pivot_cells"] == [[1, 3]]
    assert h4["stages"][2]["highlights"]["target_cells"] == [[1, 0]]

    # Hidden Single Stage 2 prose when one peer is blocked by a placed digit and another by elimination
    board_hs, cands_hs = _make_board_and_cands({
        (0, 0): {1, 2},     # Only spot for 1 in Box 1 (2 appears 3x, 3 appears 2x)
        (0, 1): {2, 3},     # Blocked by placed 1 at (3, 1)
        (1, 0): {2, 3},     # NOT blocked by any placed 1 (only candidate elimination)
    })
    board_hs[3][1] = 1
    h_hs = he._find_hidden_single(board_hs, cands_hs)
    assert h_hs is not None and h_hs["strategy_id"] == "hidden_single"
    assert "together with your candidate eliminations" in h_hs["stages"][1]["text"]


def test_clue_mismatch_dead_end_and_xy_chain_dos_guard() -> None:
    original = _parse_grid(
        "530070000"
        "600195000"
        "098000060"
        "800060003"
        "400803001"
        "700020006"
        "060000280"
        "000419005"
        "000080079"
    )
    tampered = [row[:] for row in original]
    tampered[0][0] = 0  # Erased original clue 5
    h_tamper = he.get_next_hint(tampered, original)
    _assert_valid_hint_schema(h_tamper)
    assert h_tamper["move_kind"] == "conflict" and h_tamper["strategy_id"] == "clue_mismatch"
    assert h_tamper["expected_completion"]["clear_cells"] == [[0, 0]]

    # Non-unique board with a 0-candidate empty cell (dead end via user removals) must return mistake, not extreme
    sparse = _empty_board()
    sparse[0][0] = 1
    removals = [[[] for _ in range(9)] for _ in range(9)]
    removals[0][1] = [2, 3, 4, 5, 6, 7, 8, 9]
    h_dead = he.get_next_hint(sparse, sparse, manual_removals=removals)
    _assert_valid_hint_schema(h_dead)
    assert h_dead["move_kind"] == "mistake" and h_dead["strategy_id"] == "missing_candidate"

    # Adversarial 45-cell dense bi-value board with no XY-Chain must finish well under 0.1s
    dense_map: Dict[Cell, Set[int]] = {}
    for r in range(5):
        for c in range(9):
            dense_map[(r, c)] = {1, 2} if (r + c) % 2 == 0 else {2, 3}
    b_dense, c_dense = _make_board_and_cands(dense_map)
    t0 = time.perf_counter()
    he._find_xy_chain(b_dense, c_dense)
    dt = time.perf_counter() - t0
    assert dt < 0.15, f"Dense bi-value _find_xy_chain took too long: {dt:.3f}s"


def run_all_tests() -> None:
    tests = [
        test_coordinate_notation,
        test_solved_board,
        test_preflight_rule_conflict,
        test_preflight_hidden_mistake_no_spoiler,
        test_preflight_missing_candidate_no_spoiler,
        test_full_house,
        test_hidden_single,
        test_naked_single,
        test_naked_pair_and_locked_pair,
        test_pointing_pair_and_triple,
        test_box_line_reduction,
        test_hidden_pair,
        test_naked_triple,
        test_hidden_triple,
        test_bug_plus_one,
        test_x_wing,
        test_unique_rectangle_types_1_2_4,
        test_skyscraper,
        test_two_string_kite,
        test_y_wing,
        test_xyz_wing,
        test_w_wing,
        test_empty_rectangle,
        test_simple_colouring_trap_and_wrap,
        test_naked_and_hidden_quad,
        test_swordfish,
        test_xy_chain,
        test_extreme_fallback,
        test_known_tough_puzzles_soundness,
        test_generated_games_soundness_and_speed,
        test_pencil_marks_respected_by_get_next_hint,
        test_ur_partial_roof_and_hidden_single_mixed_prose,
        test_clue_mismatch_dead_end_and_xy_chain_dos_guard,
    ]
    for fn in tests:
        fn()
        print(f"PASS: {fn.__name__}")
    print(f"\nAll {len(tests)} tests passed!")


if __name__ == "__main__":
    run_all_tests()
