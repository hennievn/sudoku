import logging
import time

from game import SudokuGame

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")


def _count_clues(board) -> int:
    return sum(1 for row in board for val in row if val != 0)


def _is_valid_solution(board) -> bool:
    expected = set(range(1, 10))
    if any(set(row) != expected for row in board):
        return False
    if any({board[r][c] for r in range(9)} != expected for c in range(9)):
        return False
    for br in range(0, 9, 3):
        for bc in range(0, 9, 3):
            box = {board[r][c] for r in range(br, br + 3) for c in range(bc, bc + 3)}
            if box != expected:
                return False
    return True


def test_invalid_difficulty_raises():
    try:
        SudokuGame(difficulty="invalid")
    except ValueError:
        return
    raise AssertionError("Expected ValueError for invalid difficulty")


def test_all_difficulty_levels_generation():
    for diff in ("easy", "medium", "hard", "diabolical", "extreme"):
        t0 = time.perf_counter()
        game = SudokuGame(difficulty=diff)
        elapsed = time.perf_counter() - t0
        clues = _count_clues(game.original_board)
        assert _is_valid_solution(game.solution), f"{diff} solution is invalid"
        for r in range(9):
            for c in range(9):
                orig = game.original_board[r][c]
                if orig != 0:
                    assert orig == game.solution[r][c], f"{diff} clue mismatch at ({r},{c})"
        is_basic, steps, _ = game._solve_basic(game.original_board)
        print(f"[{diff}] clues={clues}, is_basic={is_basic}, basic_steps={steps}, elapsed={elapsed:.3f}s")
        assert elapsed < 2.0, f"{diff} puzzle generation too slow: {elapsed:.3f}s"
        if diff in ("hard", "diabolical", "extreme"):
            assert not is_basic, f"Generated '{diff}' puzzle was solvable by basic singles in {steps} steps."
        else:
            assert is_basic, f"Generated '{diff}' puzzle was not solvable by basic singles."


def test_mrv_fallback_generation():
    game = SudokuGame.__new__(SudokuGame)
    game.difficulty = "hard"
    t0 = time.perf_counter()
    puzzle, solution = game._original_generate_puzzle()
    elapsed = time.perf_counter() - t0
    print(f"[fallback hard] clues={_count_clues(puzzle)}, elapsed={elapsed:.3f}s")
    assert elapsed < 1.0, f"MRV fallback took too long: {elapsed:.3f}s"
    assert _is_valid_solution(solution), "Fallback solution is invalid"
    assert game._original_has_unique_solution(puzzle), "Fallback puzzle does not have a unique solution"


if __name__ == "__main__":
    test_invalid_difficulty_raises()
    test_mrv_fallback_generation()
    test_all_difficulty_levels_generation()
    print("All difficulty & solver verification tests passed!")
