from collections import deque
from enum import Enum
import hashlib
import logging
import os
from pathlib import Path
import time
from typing import Deque, Dict, List

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, field_validator
from sudokutools.solve import init_candidates
from sudokutools.sudoku import Sudoku

from game import SudokuGame

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

GRID_SIZE = 9
MAX_POST_BODY_BYTES = 16 * 1024
NEW_GAME_RATE_LIMIT = 20
NEW_GAME_RATE_WINDOW_S = 60.0
MAX_TRACKED_IPS = 2048


def _compute_asset_version() -> str:
    """Computes a short content hash across static CSS/JS for automatic cache-busting."""
    digest = hashlib.sha256()
    for rel_name in ("style.css", "script.js"):
        asset_path = STATIC_DIR / rel_name
        if asset_path.is_file():
            digest.update(asset_path.read_bytes())
    return digest.hexdigest()[:10]


ASSET_VERSION = _compute_asset_version()
ENABLE_DOCS = os.getenv("SUDOKU_ENABLE_DOCS") == "1"


class Difficulty(str, Enum):
    easy = "easy"
    medium = "medium"
    hard = "hard"


app = FastAPI(
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)

_new_game_rate_buckets: Dict[str, Deque[float]] = {}


def _get_client_ip(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for and host in ("127.0.0.1", "::1"):
        return forwarded_for.split(",")[0].strip() or host
    return host


def _check_new_game_rate_limit(client_ip: str) -> bool:
    now = time.monotonic()
    cutoff = now - NEW_GAME_RATE_WINDOW_S

    if len(_new_game_rate_buckets) >= MAX_TRACKED_IPS and client_ip not in _new_game_rate_buckets:
        stale_ips = [
            ip for ip, timestamps in _new_game_rate_buckets.items()
            if not timestamps or timestamps[-1] < cutoff
        ]
        for ip in stale_ips:
            del _new_game_rate_buckets[ip]
        if len(_new_game_rate_buckets) >= MAX_TRACKED_IPS:
            oldest_ip = next(iter(_new_game_rate_buckets))
            del _new_game_rate_buckets[oldest_ip]

    bucket = _new_game_rate_buckets.setdefault(client_ip, deque())
    while bucket and bucket[0] < cutoff:
        bucket.popleft()

    if len(bucket) >= NEW_GAME_RATE_LIMIT:
        return False

    bucket.append(now)
    return True


@app.middleware("http")
async def security_and_cache_middleware(request: Request, call_next):
    """Enforces POST payload size caps, /api/new-game rate limiting, and Cache-Control headers."""
    path = request.url.path

    if request.method == "POST":
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_POST_BODY_BYTES:
                    return JSONResponse(status_code=413, content={"detail": "Request payload too large."})
            except ValueError:
                return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length header."})
        body = await request.body()
        if len(body) > MAX_POST_BODY_BYTES:
            return JSONResponse(status_code=413, content={"detail": "Request payload too large."})

    if path == "/api/new-game" and request.method == "GET":
        client_ip = _get_client_ip(request)
        if not _check_new_game_rate_limit(client_ip):
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many new game requests. Please wait a moment and try again."},
                headers={"Retry-After": str(int(NEW_GAME_RATE_WINDOW_S))},
            )

    response = await call_next(request)
    if path.startswith("/static"):
        response.headers["Cache-Control"] = "no-cache"
    elif path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _validate_board_grid(board: List[List[int]]) -> List[List[int]]:
    if len(board) != GRID_SIZE or any(len(row) != GRID_SIZE for row in board):
        raise ValueError("Board must be a 9x9 grid.")
    for row in board:
        for val in row:
            if not isinstance(val, int) or isinstance(val, bool) or not (0 <= val <= 9):
                raise ValueError("Board cell values must be integers between 0 and 9.")
    return board


class HintRequest(BaseModel):
    board: List[List[int]]
    manual_removals: List[List[List[int]]]

    @field_validator("board")
    @classmethod
    def validate_board(cls, v: List[List[int]]) -> List[List[int]]:
        return _validate_board_grid(v)

    @field_validator("manual_removals")
    @classmethod
    def validate_manual_removals(cls, v: List[List[List[int]]]) -> List[List[List[int]]]:
        if len(v) != GRID_SIZE or any(len(row) != GRID_SIZE for row in v):
            raise ValueError("manual_removals must be a 9x9 grid of lists.")
        for row in v:
            for cell_removals in row:
                if len(cell_removals) > GRID_SIZE:
                    raise ValueError("Each cell can have at most 9 manual removals.")
                for val in cell_removals:
                    if not isinstance(val, int) or isinstance(val, bool) or not (1 <= val <= 9):
                        raise ValueError("manual_removals values must be integers between 1 and 9.")
        return v


@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request) -> HTMLResponse:
    """Serves the main HTML page for the Sudoku game."""
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"asset_version": ASSET_VERSION},
    )


@app.get("/api/new-game")
def new_game(difficulty: Difficulty = Difficulty.hard) -> Dict[str, List[List[int]]]:
    """Generates a new Sudoku puzzle based on the specified difficulty."""
    try:
        logger.info("Generating new game with difficulty: %s", difficulty.value)
        game = SudokuGame(difficulty=difficulty.value)
        logger.info("New game generated successfully")
    except Exception as e:
        logger.error("Error generating new game: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to generate new Sudoku puzzle.")
    return {
        "board": game.board,
        "original_board": game.original_board,
        "solution": game.solution,
    }


@app.post("/api/get-hints")
def get_hints(hint_request: HintRequest) -> Dict[str, List[List[List[int]]]]:
    """Provides possible peer-legal candidates for empty cells on the Sudoku board."""
    try:
        logger.info("Getting hints using sudokutools...")
        board_str = "\n".join("".join(map(str, row)) for row in hint_request.board)
        board = Sudoku.decode(board_str)
        init_candidates(board)

        candidates = [[board.get_candidates(r, c) for c in range(GRID_SIZE)] for r in range(GRID_SIZE)]
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                candidates[r][c] -= set(hint_request.manual_removals[r][c])

        serializable_hints = [[sorted(s) for s in row] for row in candidates]
        logger.info("Hints generated successfully.")
        return {"hints": serializable_hints}
    except Exception as e:
        logger.error("Error getting hints: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get hints.")
