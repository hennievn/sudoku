import logging
import random
from typing import List, Optional, Set, Tuple

from hint_engine import is_human_solvable

try:
    from sudokutools import generate
    from sudokutools.solve import bruteforce
except ImportError:  # pragma: no cover - fallback used when sudokutools is unavailable
    generate = None
    bruteforce = None

logger = logging.getLogger(__name__)

Board = List[List[int]]
VALID_DIFFICULTIES = ("easy", "medium", "hard")


class SudokuGame:
    """Handles the core logic of a Sudoku game using native 9x9 integer lists.

    Attributes:
        GRID_SIZE (int): The size of the Sudoku grid (9 for standard Sudoku).
        BLOCK_SIZE (int): The size of each block within the Sudoku grid (3 for standard Sudoku).
        board (Board): The current state of the Sudoku board.
        original_board (Board): The initial state of the Sudoku puzzle (with empty cells as 0).
        solution (Board): The solved state of the Sudoku board.
    """

    GRID_SIZE: int = 9
    BLOCK_SIZE: int = 3

    board: Board
    original_board: Board
    solution: Board

    def __init__(self, difficulty: str = "hard"):
        """Initializes a new Sudoku game.

        Args:
            difficulty (str): The difficulty level of the puzzle ("easy", "medium", or "hard").

        Raises:
            ValueError: If difficulty is not one of "easy", "medium", or "hard".
        """
        if difficulty not in VALID_DIFFICULTIES:
            raise ValueError(f"Invalid difficulty '{difficulty}'. Expected one of {VALID_DIFFICULTIES}.")

        logger.info("Creating new game with difficulty: %s", difficulty)
        self.difficulty = difficulty
        self.original_board, self.solution = self.generate_puzzle()
        self.board = self._copy_board(self.original_board)
        logger.info("Game created successfully")

    @staticmethod
    def _copy_board(board: Board) -> Board:
        return [row[:] for row in board]

    def generate_puzzle(self) -> Tuple[Board, Board]:
        """Generates a new Sudoku puzzle and its solution using sudokutools.

        Difficulty consistency is validated before running brute-force solving, and
        Easy/Medium puzzles reuse the logical solver's completed grid directly.
        If sudokutools fails, falls back to a fast MRV backtracking generator.

        Returns:
            Tuple[Board, Board]: A tuple containing the generated puzzle board and its solution.
        """
        try:
            if generate is None or bruteforce is None:
                raise RuntimeError("sudokutools is not installed")

            logger.info("Attempting to generate puzzle using sudokutools...")
            difficulty_mapping = {
                "easy": 35,
                "medium": 30,
                "hard": 25,
            }
            min_clues = difficulty_mapping[self.difficulty]

            max_retries = 20
            best_candidate: Optional[Tuple[Board, Optional[Board], object]] = None
            last_puzzle_grid: Optional[Board] = None
            last_solved_grid: Optional[Board] = None
            last_raw_puzzle = None

            for attempt in range(max_retries):
                puzzle = generate.generate(min_count=min_clues)
                py_puzzle = self._convert_sudoku_to_grid(puzzle)
                initial_cands = self._build_candidate_grid(py_puzzle)
                initial_naked = sum(
                    1
                    for r in range(self.GRID_SIZE)
                    for c in range(self.GRID_SIZE)
                    if py_puzzle[r][c] == 0 and len(initial_cands[r][c]) == 1
                )

                is_basic, _, solved_board = self._solve_basic(py_puzzle)
                last_puzzle_grid = py_puzzle
                last_solved_grid = solved_board if is_basic else None
                last_raw_puzzle = puzzle

                if self.difficulty == "hard":
                    if not is_basic:
                        if is_human_solvable(py_puzzle):
                            logger.info(
                                "Generated puzzle passed 'hard' human-solvable check (Attempt %d/%d).",
                                attempt + 1,
                                max_retries,
                            )
                            solution = self._convert_sudoku_to_grid(next(bruteforce(puzzle)))
                            return py_puzzle, solution
                        logger.info(
                            "Generated 'hard' puzzle required Extreme chains (Attempt %d/%d). Retrying...",
                            attempt + 1,
                            max_retries,
                        )
                        best_candidate = (py_puzzle, None, puzzle)
                        continue
                    logger.info(
                        "Generated puzzle was too easy for 'hard' (Attempt %d/%d). Retrying...",
                        attempt + 1,
                        max_retries,
                    )
                    if best_candidate is None:
                        best_candidate = (py_puzzle, solved_board, puzzle)

                elif self.difficulty == "medium":
                    if is_basic and initial_naked <= 5:
                        logger.info(
                            "Generated puzzle passed 'medium' difficulty check (Attempt %d/%d).",
                            attempt + 1,
                            max_retries,
                        )
                        return py_puzzle, solved_board
                    logger.info(
                        "Generated puzzle did not match 'medium' criteria "
                        "(is_basic=%s, initial_naked=%d, Attempt %d/%d). Retrying...",
                        is_basic,
                        initial_naked,
                        attempt + 1,
                        max_retries,
                    )
                    if is_basic and best_candidate is None:
                        best_candidate = (py_puzzle, solved_board, puzzle)

                else:  # Easy
                    if is_basic and initial_naked >= 4:
                        logger.info(
                            "Generated puzzle passed 'easy' difficulty check (Attempt %d/%d).",
                            attempt + 1,
                            max_retries,
                        )
                        return py_puzzle, solved_board
                    logger.info(
                        "Generated puzzle did not match 'easy' criteria "
                        "(is_basic=%s, initial_naked=%d, Attempt %d/%d). Retrying...",
                        is_basic,
                        initial_naked,
                        attempt + 1,
                        max_retries,
                    )
                    if is_basic and best_candidate is None:
                        best_candidate = (py_puzzle, solved_board, puzzle)

            logger.warning("Max retries reached for '%s' generation. Returning best candidate.", self.difficulty)
            if best_candidate is not None:
                cand_puzzle, cand_solution, cand_raw = best_candidate
                if cand_solution is None:
                    cand_solution = self._convert_sudoku_to_grid(next(bruteforce(cand_raw)))
                return cand_puzzle, cand_solution

            assert last_puzzle_grid is not None and last_raw_puzzle is not None
            if last_solved_grid is None:
                last_solved_grid = self._convert_sudoku_to_grid(next(bruteforce(last_raw_puzzle)))
            return last_puzzle_grid, last_solved_grid
        except Exception as e:
            logger.error("Error generating puzzle with sudokutools: %s", e, exc_info=True)
            logger.warning("Falling back to pure-Python MRV puzzle generation method.")
            return self._original_generate_puzzle()

    def _original_generate_puzzle(self) -> Tuple[Board, Board]:
        """Generates a uniquely solvable Sudoku puzzle via MRV backtracking (fallback)."""
        board: Board = self._original_generate_solved_board()
        solution_board: Board = self._copy_board(board)
        squares_to_remove: int = {"easy": 43, "medium": 51, "hard": 55}[self.difficulty]

        cells: List[Tuple[int, int]] = [(r, c) for r in range(self.GRID_SIZE) for c in range(self.GRID_SIZE)]
        random.shuffle(cells)

        squares_removed: int = 0
        for r, c in cells:
            if squares_removed >= squares_to_remove:
                break

            backup: int = board[r][c]
            board[r][c] = 0

            if not self._original_has_unique_solution(board):
                board[r][c] = backup
            else:
                squares_removed += 1

        return board, solution_board

    def _original_generate_solved_board(self) -> Board:
        """Generates a complete and valid solved Sudoku board using randomized MRV backtracking."""
        board: Board = [[0] * self.GRID_SIZE for _ in range(self.GRID_SIZE)]
        self._original_solve_sudoku(board, randomize=True)
        return board

    def _original_has_unique_solution(self, board: Board) -> bool:
        """Checks if a given Sudoku board has exactly one solution using MRV backtracking."""
        solutions: List[Board] = []
        self._original_solve_sudoku(
            self._copy_board(board),
            find_all=True,
            solutions_list=solutions,
            solution_limit=2,
        )
        return len(solutions) == 1

    def _original_solve_sudoku(
        self,
        board: Board,
        randomize: bool = False,
        find_all: bool = False,
        solutions_list: Optional[List[Board]] = None,
        solution_limit: Optional[int] = None,
    ) -> bool:
        """Solves a Sudoku board using backtracking with Minimum Remaining Values (MRV)."""
        choice = self._original_find_empty_cell(board)
        if choice is None:
            if find_all and solutions_list is not None:
                solutions_list.append(self._copy_board(board))
            return True

        row, col, nums = choice
        if not nums:
            return False

        if randomize:
            random.shuffle(nums)

        for num in nums:
            board[row][col] = num
            if self._original_solve_sudoku(board, randomize, find_all, solutions_list, solution_limit):
                if not find_all:
                    return True

            if find_all and solution_limit and solutions_list is not None and len(solutions_list) >= solution_limit:
                board[row][col] = 0
                return True

            board[row][col] = 0
        return False

    def _original_find_empty_cell(self, board: Board) -> Optional[Tuple[int, int, List[int]]]:
        """Selects the empty cell with Minimum Remaining Values (fewest legal digits)."""
        row_used = [0] * self.GRID_SIZE
        col_used = [0] * self.GRID_SIZE
        box_used = [0] * self.GRID_SIZE

        for r in range(self.GRID_SIZE):
            row = board[r]
            box_row_base = (r // 3) * 3
            for c in range(self.GRID_SIZE):
                val = row[c]
                if val != 0:
                    bit = 1 << val
                    row_used[r] |= bit
                    col_used[c] |= bit
                    box_used[box_row_base + (c // 3)] |= bit

        best_cell: Optional[Tuple[int, int, int]] = None
        best_count = 10
        full_mask = 0b1111111110  # Bits 1..9

        for r in range(self.GRID_SIZE):
            row = board[r]
            r_mask = row_used[r]
            box_row_base = (r // 3) * 3
            for c in range(self.GRID_SIZE):
                if row[c] == 0:
                    avail = full_mask & ~(r_mask | col_used[c] | box_used[box_row_base + (c // 3)])
                    count = avail.bit_count()
                    if count == 0:
                        return r, c, []
                    if count < best_count:
                        best_count = count
                        best_cell = (r, c, avail)
                        if count == 1:
                            break
            if best_count == 1:
                break

        if best_cell is None:
            return None

        r, c, avail = best_cell
        nums = [d for d in range(1, 10) if avail & (1 << d)]
        return r, c, nums

    def _convert_sudoku_to_grid(self, sudoku_obj) -> Board:
        return [[int(sudoku_obj[r, c]) for c in range(self.GRID_SIZE)] for r in range(self.GRID_SIZE)]

    def _build_candidate_grid(self, board: Board) -> List[List[Set[int]]]:
        """Precomputes legal candidate sets for all 81 cells in a single O(81) pass."""
        row_used: List[Set[int]] = [set() for _ in range(self.GRID_SIZE)]
        col_used: List[Set[int]] = [set() for _ in range(self.GRID_SIZE)]
        box_used: List[Set[int]] = [set() for _ in range(self.GRID_SIZE)]

        for r in range(self.GRID_SIZE):
            box_row_base = (r // 3) * 3
            for c in range(self.GRID_SIZE):
                val = board[r][c]
                if val != 0:
                    row_used[r].add(val)
                    col_used[c].add(val)
                    box_used[box_row_base + (c // 3)].add(val)

        all_digits = set(range(1, 10))
        cands: List[List[Set[int]]] = [[set() for _ in range(self.GRID_SIZE)] for _ in range(self.GRID_SIZE)]
        for r in range(self.GRID_SIZE):
            box_row_base = (r // 3) * 3
            for c in range(self.GRID_SIZE):
                if board[r][c] == 0:
                    cands[r][c] = all_digits - row_used[r] - col_used[c] - box_used[box_row_base + (c // 3)]
        return cands

    def _solve_basic(self, board: Board) -> Tuple[bool, int, Board]:
        """Solves the board using ONLY Naked Singles and Hidden Singles.

        Returns:
            Tuple[bool, int, Board]: (is_solved, steps_taken, resulting_board)
        """
        work = self._copy_board(board)
        changed = True
        steps = 0

        while changed:
            changed = False
            cands = self._build_candidate_grid(work)

            # 1. Naked Singles (recomputing peers immediately on placement)
            for r in range(self.GRID_SIZE):
                for c in range(self.GRID_SIZE):
                    if work[r][c] == 0 and len(cands[r][c]) == 1:
                        val = next(iter(cands[r][c]))
                        work[r][c] = val
                        cands[r][c].clear()
                        for i in range(self.GRID_SIZE):
                            cands[r][i].discard(val)
                            cands[i][c].discard(val)
                        br, bc = (r // 3) * 3, (c // 3) * 3
                        for rr in range(br, br + 3):
                            for cc in range(bc, bc + 3):
                                cands[rr][cc].discard(val)
                        changed = True
                        steps += 1

            if changed:
                continue

            # 2. Hidden Singles — Rows
            for r in range(self.GRID_SIZE):
                positions: List[List[int]] = [[] for _ in range(10)]
                for c in range(self.GRID_SIZE):
                    if work[r][c] == 0:
                        for num in cands[r][c]:
                            positions[num].append(c)
                for num in range(1, 10):
                    if len(positions[num]) == 1:
                        work[r][positions[num][0]] = num
                        changed = True
                        steps += 1
                        break
                if changed:
                    break

            if changed:
                continue

            # 3. Hidden Singles — Columns
            for c in range(self.GRID_SIZE):
                positions_col: List[List[int]] = [[] for _ in range(10)]
                for r in range(self.GRID_SIZE):
                    if work[r][c] == 0:
                        for num in cands[r][c]:
                            positions_col[num].append(r)
                for num in range(1, 10):
                    if len(positions_col[num]) == 1:
                        work[positions_col[num][0]][c] = num
                        changed = True
                        steps += 1
                        break
                if changed:
                    break

            if changed:
                continue

            # 4. Hidden Singles — 3x3 Boxes
            for br in range(0, self.GRID_SIZE, 3):
                for bc in range(0, self.GRID_SIZE, 3):
                    positions_box: List[List[Tuple[int, int]]] = [[] for _ in range(10)]
                    for r in range(br, br + 3):
                        for c in range(bc, bc + 3):
                            if work[r][c] == 0:
                                for num in cands[r][c]:
                                    positions_box[num].append((r, c))
                    for num in range(1, 10):
                        if len(positions_box[num]) == 1:
                            rr, cc = positions_box[num][0]
                            work[rr][cc] = num
                            changed = True
                            steps += 1
                            break
                    if changed:
                        break
                if changed:
                    break

        is_complete = all(val != 0 for row in work for val in row)
        return is_complete, steps, work

    def _get_candidates(self, board: Board, r: int, c: int) -> Set[int]:
        if board[r][c] != 0:
            return set()

        candidates = set(range(1, 10))
        candidates.difference_update(board[r])
        candidates.difference_update(board[row][c] for row in range(self.GRID_SIZE))
        br, bc = (r // 3) * 3, (c // 3) * 3
        for rr in range(br, br + 3):
            candidates.difference_update(board[rr][bc : bc + 3])
        return candidates
