from collections import deque
from enum import Enum
import hashlib
import logging
import os
from pathlib import Path
import time
from typing import Any, Deque, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, StrictInt, field_validator, model_validator

from game import SudokuGame
from hint_engine import _build_peer_candidates, get_next_hint
from strategy_guide import get_index_context, get_lesson_context

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

GRID_SIZE = 9
MAX_POST_BODY_BYTES = 16 * 1024
NEW_GAME_RATE_LIMIT = 20
NEW_GAME_RATE_WINDOW_S = 60.0
HINT_RATE_LIMIT = 120
HINT_RATE_WINDOW_S = 60.0
MAX_TRACKED_IPS = 2048


def _compute_asset_version() -> str:
    """Computes a short content hash across static CSS/JS for automatic cache-busting."""
    digest = hashlib.sha256()
    for rel_name in ("style.css", "script.js", "learn.css"):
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
    diabolical = "diabolical"
    extreme = "extreme"


app = FastAPI(
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)

_new_game_rate_buckets: Dict[str, Deque[float]] = {}
_hint_rate_buckets: Dict[str, Deque[float]] = {}


def _extract_client_ip(host: str, forwarded_for: Optional[str]) -> str:
    """Extracts client IP safely behind a local single-hop reverse proxy (e.g. Caddy).

    When the TCP peer is loopback, trusts the rightmost X-Forwarded-For entry
    appended by the local proxy rather than the client-spoofable leftmost entry.
    """
    if forwarded_for and host in ("127.0.0.1", "::1"):
        parts = [part.strip() for part in forwarded_for.split(",") if part.strip()]
        if parts:
            return parts[-1]
    return host


def _check_rate_limit(
    buckets: Dict[str, Deque[float]],
    client_ip: str,
    limit: int,
    window_s: float,
) -> bool:
    now = time.monotonic()
    cutoff = now - window_s

    if len(buckets) >= MAX_TRACKED_IPS and client_ip not in buckets:
        stale_ips = [
            ip for ip, timestamps in buckets.items()
            if not timestamps or timestamps[-1] < cutoff
        ]
        for ip in stale_ips:
            del buckets[ip]
        if len(buckets) >= MAX_TRACKED_IPS:
            oldest_ip = next(iter(buckets))
            del buckets[oldest_ip]

    bucket = buckets.setdefault(client_ip, deque())
    while bucket and bucket[0] < cutoff:
        bucket.popleft()

    if len(bucket) >= limit:
        return False

    bucket.append(now)
    return True


class _PayloadTooLargeError(Exception):
    """Internal sentinel raised when an incoming POST body stream exceeds MAX_POST_BODY_BYTES."""


class SecurityAndCacheMiddleware:
    """Pure ASGI middleware enforcing streaming POST size caps, per-IP rate limits, and Cache-Control."""

    def __init__(self, asgi_app: Any) -> None:
        self.app = asgi_app

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")
        raw_headers = scope.get("headers") or []
        headers_map: Dict[bytes, bytes] = {}
        for k, v in raw_headers:
            kl = k.lower()
            if kl in headers_map:
                headers_map[kl] = headers_map[kl] + b", " + v
            else:
                headers_map[kl] = v

        client = scope.get("client")
        client_host = client[0] if client else "unknown"
        xff_bytes = headers_map.get(b"x-forwarded-for")
        xff_str = xff_bytes.decode("latin-1") if xff_bytes else None
        client_ip = _extract_client_ip(client_host, xff_str)

        norm_path = path.rstrip("/") or "/"

        cache_value: Optional[bytes] = None
        if (
            norm_path == "/"
            or norm_path == "/learn"
            or norm_path.startswith("/learn/")
            or norm_path == "/static"
            or norm_path.startswith("/static/")
        ):
            cache_value = b"no-cache"
        elif norm_path == "/api" or norm_path.startswith("/api/"):
            cache_value = b"no-store"

        response_started = False

        async def wrapped_send(message: Dict[str, Any]) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
                if cache_value is not None:
                    out_headers = [
                        (k, v) for k, v in message.get("headers", [])
                        if k.lower() != b"cache-control"
                    ]
                    out_headers.append((b"cache-control", cache_value))
                    message = {**message, "headers": out_headers}
            await send(message)

        cl_bytes = headers_map.get(b"content-length")
        if cl_bytes is not None:
            raw_cl = cl_bytes.decode("latin-1").strip()
            if not raw_cl.isascii() or not raw_cl.isdigit():
                resp = JSONResponse(status_code=400, content={"detail": "Invalid Content-Length header."})
                await resp(scope, receive, wrapped_send)
                return
            if int(raw_cl) > MAX_POST_BODY_BYTES:
                resp = JSONResponse(status_code=413, content={"detail": "Request payload too large."})
                await resp(scope, receive, wrapped_send)
                return

        if method == "POST" and norm_path in ("/api/get-hints", "/api/next-hint"):
            if not _check_rate_limit(_hint_rate_buckets, client_ip, HINT_RATE_LIMIT, HINT_RATE_WINDOW_S):
                resp = JSONResponse(
                    status_code=429,
                    content={"detail": "Too many hint requests. Please wait a moment and try again."},
                    headers={"Retry-After": str(int(HINT_RATE_WINDOW_S))},
                )
                await resp(scope, receive, wrapped_send)
                return

        if norm_path == "/api/new-game" and method == "GET":
            if not _check_rate_limit(_new_game_rate_buckets, client_ip, NEW_GAME_RATE_LIMIT, NEW_GAME_RATE_WINDOW_S):
                resp = JSONResponse(
                    status_code=429,
                    content={"detail": "Too many new game requests. Please wait a moment and try again."},
                    headers={"Retry-After": str(int(NEW_GAME_RATE_WINDOW_S))},
                )
                await resp(scope, receive, wrapped_send)
                return

        total_received = 0

        async def limited_receive() -> Dict[str, Any]:
            nonlocal total_received
            message = await receive()
            if message.get("type") == "http.request":
                body_chunk = message.get("body", b"")
                total_received += len(body_chunk)
                if total_received > MAX_POST_BODY_BYTES:
                    raise _PayloadTooLargeError()
            return message

        try:
            await self.app(scope, limited_receive, wrapped_send)
        except _PayloadTooLargeError:
            if not response_started:
                resp = JSONResponse(status_code=413, content={"detail": "Request payload too large."})
                await resp(scope, receive, wrapped_send)


app.add_middleware(SecurityAndCacheMiddleware)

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


def _validate_candidates_grid(grid: List[List[List[int]]], field_name: str) -> List[List[List[int]]]:
    if len(grid) != GRID_SIZE or any(len(row) != GRID_SIZE for row in grid):
        raise ValueError(f"{field_name} must be a 9x9 grid of lists.")
    for row in grid:
        for cell_items in row:
            if len(cell_items) > GRID_SIZE:
                raise ValueError(f"Each cell in {field_name} can have at most 9 values.")
            for val in cell_items:
                if not isinstance(val, int) or isinstance(val, bool) or not (1 <= val <= 9):
                    raise ValueError(f"{field_name} values must be integers between 1 and 9.")
    return grid


class HintRequest(BaseModel):
    board: List[List[StrictInt]]
    manual_removals: List[List[List[StrictInt]]]

    @field_validator("board")
    @classmethod
    def validate_board(cls, v: List[List[int]]) -> List[List[int]]:
        return _validate_board_grid(v)

    @field_validator("manual_removals")
    @classmethod
    def validate_manual_removals(cls, v: List[List[List[int]]]) -> List[List[List[int]]]:
        return _validate_candidates_grid(v, "manual_removals")


class NextHintRequest(BaseModel):
    board: List[List[StrictInt]]
    original_board: List[List[StrictInt]]
    pencil_marks: List[List[List[StrictInt]]]
    manual_removals: List[List[List[StrictInt]]]

    @field_validator("board", "original_board")
    @classmethod
    def validate_boards(cls, v: List[List[int]]) -> List[List[int]]:
        return _validate_board_grid(v)

    @field_validator("pencil_marks")
    @classmethod
    def validate_pencil_marks(cls, v: List[List[List[int]]]) -> List[List[List[int]]]:
        return _validate_candidates_grid(v, "pencil_marks")

    @field_validator("manual_removals")
    @classmethod
    def validate_manual_removals(cls, v: List[List[List[int]]]) -> List[List[List[int]]]:
        return _validate_candidates_grid(v, "manual_removals")

    @model_validator(mode="after")
    def validate_clues_preserved(self) -> "NextHintRequest":
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                orig = self.original_board[r][c]
                if orig != 0 and self.board[r][c] != orig:
                    raise ValueError("Board must preserve all non-zero clues from original_board.")
        return self


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def read_root(request: Request) -> HTMLResponse:
    """Serves the main HTML page for the Sudoku game."""
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"asset_version": ASSET_VERSION},
    )


@app.api_route("/learn", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def learn_index(request: Request) -> HTMLResponse:
    """Serves the local illustrated Sudoku Strategy Learning Library hub."""
    return templates.TemplateResponse(
        request=request,
        name="learn_index.html",
        context={**get_index_context(), "asset_version": ASSET_VERSION},
    )


@app.api_route("/learn/{slug}", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def learn_strategy(request: Request, slug: str) -> HTMLResponse:
    """Serves a teacher-style lesson page for a specific Sudoku strategy."""
    ctx = get_lesson_context(slug)
    if ctx is None:
        raise HTTPException(status_code=404, detail="Strategy lesson not found.")
    return templates.TemplateResponse(
        request=request,
        name="learn_strategy.html",
        context={**ctx, "asset_version": ASSET_VERSION},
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
        logger.info("Computing peer-legal candidates...")
        candidates = _build_peer_candidates(hint_request.board)
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                candidates[r][c] -= set(hint_request.manual_removals[r][c])

        serializable_hints = [[sorted(s) for s in row] for row in candidates]
        logger.info("Hints generated successfully.")
        return {"hints": serializable_hints}
    except Exception as e:
        logger.error("Error getting hints: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get hints.")


@app.post("/api/next-hint")
def next_hint(request_body: NextHintRequest) -> Dict[str, Any]:
    """Computes a progressive 3-stage SudokuWiki-aligned coaching hint for the next logical move."""
    try:
        logger.info("Computing next move strategy hint...")
        result = get_next_hint(
            board=request_body.board,
            original_board=request_body.original_board,
            pencil_marks=request_body.pencil_marks,
            manual_removals=request_body.manual_removals,
        )
        logger.info("Next move hint computed: %s (%s)", result["strategy_name"], result["tier"])
        return result
    except Exception as e:
        logger.error("Error computing next move hint: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to compute next move hint.")
