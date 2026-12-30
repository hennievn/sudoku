#!/usr/bin/env python3
"""Automated production test suite for https://sudoku.vanniekerks.net/.

Zero third-party dependencies (uses Python 3 standard library only).
Runs two layers:
  1. Live HTTP, static cache-busting, security/validation boundaries,
     /api/new-game, /api/get-hints, and multi-step /api/next-hint soundness tests.
  2. Real headless Google Chrome E2E & responsive layout tests via
     test_production_browser.mjs (Node v24 + Chrome DevTools Protocol).

Rate-limit hygiene:
  Production enforces 20 requests / 60s per IP on GET /api/new-game.
  A full run uses only 6 GET /api/new-game requests total (5 API + 1 Browser).

Usage:
  python3 test_production.py
  python3 test_production.py --api-only
  python3 test_production.py --browser-only
  python3 test_production.py --url http://127.0.0.1:8000
"""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import urllib.error
import urllib.request

DEFAULT_URL = os.environ.get("SUDOKU_PROD_URL", "https://sudoku.vanniekerks.net")
GRID_SIZE = 9
ROW_LABELS = ("A", "B", "C", "D", "E", "F", "G", "H", "J")
SSL_CONTEXT = ssl.create_default_context()


def http_request(
    url: str,
    method: str = "GET",
    body: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Tuple[int, Dict[str, str], bytes]:
    req_headers = {"User-Agent": "SudokuProdTest/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, resp_headers, resp.read()
    except urllib.error.HTTPError as err:
        resp_headers = {k.lower(): v for k, v in err.headers.items()}
        return err.code, resp_headers, err.read()


def post_json(
    url: str, payload: Any, timeout: float = 15.0
) -> Tuple[int, Dict[str, str], bytes]:
    raw = json.dumps(payload).encode("utf-8")
    return http_request(
        url,
        method="POST",
        body=raw,
        headers={"Content-Type": "application/json"},
        timeout=timeout,
    )


def _assert_valid_grid(grid: Any, allow_zero: bool = True) -> None:
    assert isinstance(grid, list) and len(grid) == GRID_SIZE, "Expected 9 rows"
    lo = 0 if allow_zero else 1
    for row in grid:
        assert isinstance(row, list) and len(row) == GRID_SIZE, "Expected 9 cols"
        for val in row:
            assert isinstance(val, int) and not isinstance(val, bool), f"Non-int cell: {val!r}"
            assert lo <= val <= 9, f"Out-of-range cell value: {val}"


def _assert_complete_valid_sudoku(grid: List[List[int]]) -> None:
    _assert_valid_grid(grid, allow_zero=False)
    expected = set(range(1, 10))
    for r in range(GRID_SIZE):
        assert set(grid[r]) == expected, f"Row {r} invalid: {grid[r]}"
    for c in range(GRID_SIZE):
        col = {grid[r][c] for r in range(GRID_SIZE)}
        assert col == expected, f"Col {c} invalid: {col}"
    for br in range(0, GRID_SIZE, 3):
        for bc in range(0, GRID_SIZE, 3):
            box = {grid[br + dr][bc + dc] for dr in range(3) for dc in range(3)}
            assert box == expected, f"Box ({br},{bc}) invalid: {box}"


def _peer_digits(board: List[List[int]], r: int, c: int) -> Set[int]:
    used: Set[int] = set()
    for i in range(GRID_SIZE):
        if board[r][i] != 0:
            used.add(board[r][i])
        if board[i][c] != 0:
            used.add(board[i][c])
    br, bc = (r // 3) * 3, (c // 3) * 3
    for dr in range(3):
        for dc in range(3):
            v = board[br + dr][bc + dc]
            if v != 0:
                used.add(v)
    return used


def _empty_cands_payload() -> List[List[List[int]]]:
    return [[[] for _ in range(GRID_SIZE)] for _ in range(GRID_SIZE)]


def _assert_valid_hint_schema(hint: dict, expected_stages: int = 3) -> None:
    required = {
        "move_kind",
        "strategy_id",
        "strategy_name",
        "tier",
        "wiki_url",
        "learn_url",
        "needs_pencil_marks",
        "stages",
        "expected_completion",
    }
    missing = required - set(hint.keys())
    assert not missing, f"Hint response missing keys: {missing}"
    assert len(hint["stages"]) == expected_stages, (
        f"Expected {expected_stages} stages, got {len(hint['stages'])}"
    )
    for stage in hint["stages"]:
        assert isinstance(stage["title"], str) and stage["title"], "Empty stage title"
        assert isinstance(stage["text"], str) and stage["text"], "Empty stage text"
        hl = stage["highlights"]
        for k in (
            "pivot_cells",
            "pattern_cells",
            "secondary_cells",
            "target_cells",
            "keep_candidates",
            "eliminate_candidates",
        ):
            assert k in hl, f"Missing highlight key: {k}"
    comp = hint["expected_completion"]
    for k in ("placements", "eliminations", "clear_cells"):
        assert k in comp, f"Missing expected_completion key: {k}"
    if hint["tier"] in ("Basic", "Tough", "Diabolical", "Extreme"):
        assert hint["wiki_url"].startswith("https://www.sudokuwiki.org/"), (
            f"Unexpected wiki_url: {hint['wiki_url']!r}"
        )
        assert hint["learn_url"].startswith("/learn"), (
            f"Unexpected learn_url: {hint['learn_url']!r}"
        )


# ---------------------------------------------------------------------------
# Suite A: HTML, Static Assets, Caching & Security Boundaries
# ---------------------------------------------------------------------------

def check_html_and_static_assets(base_url: str, timeout: float) -> None:
    status, headers, raw = http_request(f"{base_url}/", timeout=timeout)
    assert status == 200, f"GET / returned HTTP {status}"
    ctype = headers.get("content-type", "")
    assert "text/html" in ctype, f"Expected text/html, got {ctype!r}"
    html = raw.decode("utf-8")

    head_status, head_headers, head_raw = http_request(f"{base_url}/", method="HEAD", timeout=timeout)
    assert head_status == 200, f"HEAD / returned HTTP {head_status}"
    assert head_raw == b"", f"Expected empty body for HEAD /, got {len(head_raw)} bytes"
    assert "text/html" in head_headers.get("content-type", ""), (
        f"Expected text/html on HEAD /, got {head_headers.get('content-type')!r}"
    )

    # Core markup, coordinates, Hint Coach, 5 difficulties, LH/RH settings, Help, SudokuWiki button
    for marker in (
        'id="sudoku-board"',
        'id="next-hint-btn"',
        'id="hint-panel"',
        'id="hint-learn-link"',
        'id="hint-learn-btn"',
        'id="diabolical-difficulty-btn"',
        'id="extreme-difficulty-btn"',
        'id="lh-mode-btn"',
        'id="rh-mode-btn"',
        'id="help-modal"',
        'id="save-game-btn"',
    ):
        assert marker in html, f"GET / missing expected markup: {marker}"

    cell_count = html.count('role="gridcell"')
    assert cell_count == 81, f"Expected 81 gridcells in HTML, got {cell_count}"

    row_labels = re.findall(r'class="coord-label row-label"[^>]*>\s*([A-Z])\s*<', html)
    assert tuple(row_labels) == ROW_LABELS, f"Unexpected row labels: {row_labels}"
    col_labels = re.findall(r'class="coord-label col-label"[^>]*>\s*([1-9])\s*<', html)
    assert col_labels == [str(i) for i in range(1, 10)], f"Unexpected col labels: {col_labels}"

    css_match = re.search(r'href="(/static/style\.css\?v=([^"]+))"', html)
    js_match = re.search(r'src="(/static/script\.js\?v=([^"]+))"', html)
    assert css_match, "Missing versioned /static/style.css?v=... link in HTML"
    assert js_match, "Missing versioned /static/script.js?v=... script in HTML"
    css_path, css_ver = css_match.group(1), css_match.group(2)
    js_path, js_ver = js_match.group(1), js_match.group(2)
    assert css_ver == js_ver and len(css_ver) >= 8, f"Unexpected asset version hash: css={css_ver!r}, js={js_ver!r}"

    css_status, css_headers, css_raw = http_request(f"{base_url}{css_path}", timeout=timeout)
    assert css_status == 200, f"GET {css_path} returned HTTP {css_status}"
    assert "no-cache" in css_headers.get("cache-control", ""), (
        f"Expected Cache-Control: no-cache on CSS, got {css_headers.get('cache-control')!r}"
    )
    css_text = css_raw.decode("utf-8")
    assert ".hint-panel" in css_text and "body.left-handed" in css_text, "CSS missing expected hint/LH rules"

    js_status, js_headers, js_raw = http_request(f"{base_url}{js_path}", timeout=timeout)
    assert js_status == 200, f"GET {js_path} returned HTTP {js_status}"
    assert "no-cache" in js_headers.get("cache-control", ""), (
        f"Expected Cache-Control: no-cache on JS, got {js_headers.get('cache-control')!r}"
    )
    js_text = js_raw.decode("utf-8")
    assert "requestNextMoveHint" in js_text and "landscapeHandedness" in js_text, "JS missing expected hint/LH logic"
    print(f"PASS [API] HTML (GET & HEAD /), 81-cell grid, A-J/1-9 coords, static assets (v={css_ver}), Cache-Control: no-cache")


def check_learn_library_pages(base_url: str, timeout: float) -> None:
    # 1. GET & HEAD /learn hub
    st_idx, hdr_idx, raw_idx = http_request(f"{base_url}/learn", timeout=timeout)
    assert st_idx == 200, f"GET /learn returned HTTP {st_idx}"
    assert "text/html" in hdr_idx.get("content-type", ""), "GET /learn did not return text/html"
    assert "no-cache" in hdr_idx.get("cache-control", ""), (
        f"Expected Cache-Control: no-cache on /learn, got {hdr_idx.get('cache-control')!r}"
    )
    idx_html = raw_idx.decode("utf-8")
    assert "/learn/skyscraper" in idx_html and 'id="beyond-aic"' in idx_html, (
        "GET /learn missing expected strategy links or #beyond-aic section"
    )

    learn_css_match = re.search(r'href="(/static/learn\.css\?v=([^"]+))"', idx_html)
    assert learn_css_match, "GET /learn missing versioned /static/learn.css link"
    lcss_st, lcss_hdr, lcss_raw = http_request(f"{base_url}{learn_css_match.group(1)}", timeout=timeout)
    assert lcss_st == 200, f"GET {learn_css_match.group(1)} returned HTTP {lcss_st}"
    assert "no-cache" in lcss_hdr.get("cache-control", ""), "Expected no-cache on learn.css"
    assert ".learn-board-grid" in lcss_raw.decode("utf-8"), "learn.css missing diagram rules"

    st_head, _, raw_head = http_request(f"{base_url}/learn", method="HEAD", timeout=timeout)
    assert st_head == 200 and raw_head == b"", f"HEAD /learn unexpected: status={st_head}, len={len(raw_head)}"

    # 2. GET & HEAD /learn/skyscraper lesson page
    st_sky, hdr_sky, raw_sky = http_request(f"{base_url}/learn/skyscraper", timeout=timeout)
    assert st_sky == 200, f"GET /learn/skyscraper returned HTTP {st_sky}"
    assert "no-cache" in hdr_sky.get("cache-control", ""), "Expected no-cache on /learn/skyscraper"
    sky_html = raw_sky.decode("utf-8")
    assert "Skyscraper" in sky_html and "learn-svg-overlay" in sky_html and "What to Look For" in sky_html, (
        "GET /learn/skyscraper missing expected teacher content or SVG diagram"
    )

    st_sky_head, _, raw_sky_head = http_request(
        f"{base_url}/learn/skyscraper", method="HEAD", timeout=timeout
    )
    assert st_sky_head == 200 and raw_sky_head == b"", "HEAD /learn/skyscraper failed"

    # 3. Unknown strategy slug -> 404
    st_404, _, _ = http_request(f"{base_url}/learn/does-not-exist", timeout=timeout)
    assert st_404 == 404, f"Expected HTTP 404 on /learn/does-not-exist, got {st_404}"
    print("PASS [API] Local Strategy Learning Library (GET/HEAD /learn, /learn/skyscraper, learn.css, 404 unknown slug)")


def check_security_and_validation_boundaries(base_url: str, timeout: float) -> None:
    for disabled_path in ("/docs", "/openapi.json"):
        st, _, _ = http_request(f"{base_url}{disabled_path}", timeout=timeout)
        assert st == 404, f"Expected {disabled_path} to return 404 in production, got HTTP {st}"

    # Oversized POST and PUT (> 16 KB cap) -> 413
    oversized_body = b'{"pad":"' + (b"A" * 17000) + b'"}'
    st_big, _, _ = http_request(
        f"{base_url}/api/next-hint",
        method="POST",
        body=oversized_body,
        headers={"Content-Type": "application/json"},
        timeout=timeout,
    )
    assert st_big == 413, f"Expected HTTP 413 on >16KB POST payload, got {st_big}"

    st_big_put, _, _ = http_request(
        f"{base_url}/api/next-hint",
        method="PUT",
        body=oversized_body,
        headers={"Content-Type": "application/json"},
        timeout=timeout,
    )
    assert st_big_put == 413, f"Expected HTTP 413 on >16KB PUT payload, got {st_big_put}"

    # 8x9 malformed board -> 422
    st_dim, _, _ = post_json(
        f"{base_url}/api/get-hints",
        {"board": [[0] * 9 for _ in range(8)], "manual_removals": _empty_cands_payload()},
        timeout=timeout,
    )
    assert st_dim == 422, f"Expected HTTP 422 on 8x9 board, got {st_dim}"

    # Out-of-range digit (10) in board cell -> 422
    oob_board = [[0] * 9 for _ in range(9)]
    oob_board[0][0] = 10
    st_oob, _, _ = post_json(
        f"{base_url}/api/get-hints",
        {"board": oob_board, "manual_removals": _empty_cands_payload()},
        timeout=timeout,
    )
    assert st_oob == 422, f"Expected HTTP 422 on out-of-range board cell value 10, got {st_oob}"

    # Non-numeric string in board cell -> 422
    str_board = [[0] * 9 for _ in range(9)]
    str_board[0][0] = "x"  # type: ignore[assignment]
    st_str, _, _ = post_json(
        f"{base_url}/api/get-hints",
        {"board": str_board, "manual_removals": _empty_cands_payload()},
        timeout=timeout,
    )
    assert st_str == 422, f"Expected HTTP 422 on non-numeric board cell value, got {st_str}"

    # Boolean in board cell (StrictInt rejects bools) -> 422
    bool_board = [[0] * 9 for _ in range(9)]
    bool_board[0][0] = True  # type: ignore[assignment]
    st_bool, _, _ = post_json(
        f"{base_url}/api/get-hints",
        {"board": bool_board, "manual_removals": _empty_cands_payload()},
        timeout=timeout,
    )
    assert st_bool == 422, f"Expected HTTP 422 on boolean board cell value, got {st_bool}"

    # Tampered original_board clue (erased in board) -> 422
    tampered_orig = [[0] * 9 for _ in range(9)]
    tampered_orig[0][0] = 5
    st_tamper, _, _ = post_json(
        f"{base_url}/api/next-hint",
        {
            "board": [[0] * 9 for _ in range(9)],
            "original_board": tampered_orig,
            "pencil_marks": _empty_cands_payload(),
            "manual_removals": _empty_cands_payload(),
        },
        timeout=timeout,
    )
    assert st_tamper == 422, f"Expected HTTP 422 on tampered original_board clue, got {st_tamper}"

    # Out-of-range candidate (10) in pencil_marks -> 422
    bad_marks = _empty_cands_payload()
    bad_marks[0][0] = [10]
    st_cand, _, _ = post_json(
        f"{base_url}/api/next-hint",
        {
            "board": [[0] * 9 for _ in range(9)],
            "original_board": [[0] * 9 for _ in range(9)],
            "pencil_marks": bad_marks,
            "manual_removals": _empty_cands_payload(),
        },
        timeout=timeout,
    )
    assert st_cand == 422, f"Expected HTTP 422 on candidate digit 10, got {st_cand}"
    print("PASS [API] Security & validation boundaries (/docs 404, >16KB POST/PUT 413, StrictInt/tamper/range/type 422)")


# ---------------------------------------------------------------------------
# Suite B: Live /api/new-game, /api/get-hints, and /api/next-hint Soundness
# ---------------------------------------------------------------------------

def check_new_game_and_candidates(base_url: str, timeout: float) -> Dict[str, dict]:
    games: Dict[str, dict] = {}
    clue_bounds = {
        "easy": (35, 60),
        "medium": (26, 48),
        "hard": (17, 38),
        "diabolical": (17, 36),
        "extreme": (17, 36),
    }

    for diff, (min_clues, max_clues) in clue_bounds.items():
        st, headers, raw = http_request(f"{base_url}/api/new-game?difficulty={diff}", timeout=timeout)
        assert st == 200, f"GET /api/new-game?difficulty={diff} returned HTTP {st}"
        assert "no-store" in headers.get("cache-control", ""), (
            f"Expected Cache-Control: no-store on /api/new-game, got {headers.get('cache-control')!r}"
        )
        data = json.loads(raw.decode("utf-8"))
        board = data["board"]
        original = data["original_board"]
        solution = data["solution"]
        assert board == original, f"{diff}: initial board != original_board"
        _assert_valid_grid(original, allow_zero=True)
        _assert_complete_valid_sudoku(solution)

        clues = 0
        for r in range(GRID_SIZE):
            for c in range(GRID_SIZE):
                if original[r][c] != 0:
                    clues += 1
                    assert original[r][c] == solution[r][c], (
                        f"{diff}: clue at ({r},{c})={original[r][c]} disagrees with solution={solution[r][c]}"
                    )
        assert min_clues <= clues <= max_clues, (
            f"{diff}: clue count {clues} outside expected [{min_clues}, {max_clues}]"
        )
        games[diff] = data

    # Verify /api/get-hints on the live medium board
    med = games["medium"]
    st_h, headers_h, raw_h = post_json(
        f"{base_url}/api/get-hints",
        {"board": med["board"], "manual_removals": _empty_cands_payload()},
        timeout=timeout,
    )
    assert st_h == 200, f"POST /api/get-hints returned HTTP {st_h}"
    assert "no-store" in headers_h.get("cache-control", ""), "Missing Cache-Control: no-store on /api/get-hints"
    hints = json.loads(raw_h.decode("utf-8"))["hints"]
    assert len(hints) == GRID_SIZE and all(len(row) == GRID_SIZE for row in hints)

    sample_empty: Optional[Tuple[int, int, int]] = None
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if med["board"][r][c] == 0:
                cands = hints[r][c]
                sol_d = med["solution"][r][c]
                peers = _peer_digits(med["board"], r, c)
                assert sol_d in cands, f"/api/get-hints missing true digit {sol_d} at ({r},{c})"
                assert not (set(cands) & peers), f"/api/get-hints returned peer-conflicting digit at ({r},{c})"
                if sample_empty is None:
                    non_sol = [d for d in cands if d != sol_d]
                    sample_empty = (r, c, non_sol[0] if non_sol else cands[0])

    assert sample_empty is not None, "No empty cell found on medium board"
    r0, c0, remove_d = sample_empty
    removals = _empty_cands_payload()
    removals[r0][c0] = [remove_d]
    st_h2, _, raw_h2 = post_json(
        f"{base_url}/api/get-hints",
        {"board": med["board"], "manual_removals": removals},
        timeout=timeout,
    )
    assert st_h2 == 200, f"POST /api/get-hints (manual_removals) returned HTTP {st_h2}"
    hints2 = json.loads(raw_h2.decode("utf-8"))["hints"]
    assert remove_d not in hints2[r0][c0], (
        f"manual_removals did not exclude digit {remove_d} from ({r0},{c0})"
    )

    clue_summary = ", ".join(
        f"{d}={sum(1 for r in g['original_board'] for v in r if v != 0)} clues"
        for d, g in games.items()
    )
    print(f"PASS [API] /api/new-game ({clue_summary}) & /api/get-hints candidate/manual_removals checks")
    return games


def check_next_hint_coaching_and_gameplay(base_url: str, games: Dict[str, dict], timeout: float) -> None:
    hard = games["hard"]
    med = games["medium"]
    solution_h = hard["solution"]
    work_board = [row[:] for row in hard["original_board"]]
    work_removals = _empty_cands_payload()
    strategies_seen: List[str] = []

    # 1. Multi-step live solver progression (up to 8 consecutive coaching moves on hard board)
    for step_idx in range(8):
        st, headers, raw = post_json(
            f"{base_url}/api/next-hint",
            {
                "board": work_board,
                "original_board": hard["original_board"],
                "pencil_marks": _empty_cands_payload(),
                "manual_removals": work_removals,
            },
            timeout=timeout,
        )
        assert st == 200, f"POST /api/next-hint step {step_idx} returned HTTP {st}"
        assert "no-store" in headers.get("cache-control", ""), "Missing Cache-Control: no-store on /api/next-hint"
        hint = json.loads(raw.decode("utf-8"))

        if hint["move_kind"] == "solved":
            _assert_valid_hint_schema(hint, expected_stages=1)
            break
        _assert_valid_hint_schema(hint, expected_stages=3)
        assert hint["move_kind"] not in ("conflict", "mistake"), (
            f"Unexpected {hint['move_kind']} on clean hard board step {step_idx}: {hint['strategy_name']}"
        )
        strategies_seen.append(hint["strategy_id"])

        if hint["move_kind"] == "extreme_fallback":
            break

        comp = hint["expected_completion"]
        progressed = False
        for p in comp["placements"]:
            r, c = p["cell"]
            d = p["digit"]
            assert d == solution_h[r][c], (
                f"Live /api/next-hint WRONG placement ({r},{c})={d}, solution={solution_h[r][c]}"
            )
            work_board[r][c] = d
            progressed = True
        for e in comp["eliminations"]:
            r, c = e["cell"]
            for d in e["digits"]:
                assert d != solution_h[r][c], (
                    f"Live /api/next-hint SOUNDNESS VIOLATION: eliminated true digit {d} at ({r},{c})"
                )
                if d not in work_removals[r][c]:
                    work_removals[r][c].append(d)
                    progressed = True
        assert progressed, f"Step {step_idx} ({hint['strategy_id']}) yielded zero actionable moves"

    assert len(strategies_seen) >= 1, "Expected at least one coaching step on hard puzzle"

    # 2. Pre-flight Rule Conflict check
    conflict_board = [row[:] for row in med["original_board"]]
    conflict_cell: Optional[Tuple[int, int]] = None
    for r in range(GRID_SIZE):
        row_clues = [v for v in conflict_board[r] if v != 0]
        if not row_clues:
            continue
        for c in range(GRID_SIZE):
            if conflict_board[r][c] == 0:
                conflict_board[r][c] = row_clues[0]
                conflict_cell = (r, c)
                break
        if conflict_cell:
            break
    assert conflict_cell is not None, "Could not construct rule-conflict board"
    st_c, _, raw_c = post_json(
        f"{base_url}/api/next-hint",
        {
            "board": conflict_board,
            "original_board": med["original_board"],
            "pencil_marks": _empty_cands_payload(),
            "manual_removals": _empty_cands_payload(),
        },
        timeout=timeout,
    )
    assert st_c == 200, f"Rule-conflict /api/next-hint returned HTTP {st_c}"
    hint_c = json.loads(raw_c.decode("utf-8"))
    _assert_valid_hint_schema(hint_c, expected_stages=3)
    assert hint_c["move_kind"] == "conflict" and hint_c["strategy_id"] == "rule_conflict", (
        f"Expected rule_conflict, got {hint_c['move_kind']}/{hint_c['strategy_id']}"
    )
    assert [conflict_cell[0], conflict_cell[1]] in hint_c["expected_completion"]["clear_cells"], (
        f"Expected conflict cell {list(conflict_cell)} in clear_cells={hint_c['expected_completion']['clear_cells']}"
    )

    # 3. Pre-flight Hidden Mistake (no-spoiler) check on a peer-legal wrong Pen digit
    mistake_board = [row[:] for row in hard["original_board"]]
    mistake_cell: Optional[Tuple[int, int]] = None
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if mistake_board[r][c] == 0:
                legal = sorted(set(range(1, 10)) - _peer_digits(mistake_board, r, c))
                wrong_choices = [d for d in legal if d != solution_h[r][c]]
                if wrong_choices:
                    mistake_board[r][c] = wrong_choices[0]
                    mistake_cell = (r, c)
                    break
        if mistake_cell:
            break
    assert mistake_cell is not None, "Could not find cell with >=2 peer-legal candidates on hard board"
    st_m, _, raw_m = post_json(
        f"{base_url}/api/next-hint",
        {
            "board": mistake_board,
            "original_board": hard["original_board"],
            "pencil_marks": _empty_cands_payload(),
            "manual_removals": _empty_cands_payload(),
        },
        timeout=timeout,
    )
    assert st_m == 200, f"Hidden-mistake /api/next-hint returned HTTP {st_m}"
    hint_m = json.loads(raw_m.decode("utf-8"))
    _assert_valid_hint_schema(hint_m, expected_stages=3)
    assert hint_m["move_kind"] == "mistake" and hint_m["strategy_id"] == "wrong_entry", (
        f"Expected wrong_entry mistake, got {hint_m['move_kind']}/{hint_m['strategy_id']}"
    )
    assert hint_m["expected_completion"]["clear_cells"] == [[mistake_cell[0], mistake_cell[1]]]
    assert hint_m["expected_completion"]["placements"] == []
    assert all(s["highlights"]["keep_candidates"] == [] for s in hint_m["stages"]), (
        "Hidden-mistake hint leaked keep_candidates"
    )

    # 4. Pre-flight Missing Candidate check
    miss_removals = _empty_cands_payload()
    miss_cell: Optional[Tuple[int, int]] = None
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if med["original_board"][r][c] == 0:
                miss_removals[r][c] = [med["solution"][r][c]]
                miss_cell = (r, c)
                break
        if miss_cell:
            break
    assert miss_cell is not None
    st_mc, _, raw_mc = post_json(
        f"{base_url}/api/next-hint",
        {
            "board": med["original_board"],
            "original_board": med["original_board"],
            "pencil_marks": _empty_cands_payload(),
            "manual_removals": miss_removals,
        },
        timeout=timeout,
    )
    assert st_mc == 200, f"Missing-candidate /api/next-hint returned HTTP {st_mc}"
    hint_mc = json.loads(raw_mc.decode("utf-8"))
    _assert_valid_hint_schema(hint_mc, expected_stages=3)
    assert hint_mc["move_kind"] == "mistake" and hint_mc["strategy_id"] == "missing_candidate", (
        f"Expected missing_candidate, got {hint_mc['move_kind']}/{hint_mc['strategy_id']}"
    )
    assert hint_mc["expected_completion"]["clear_cells"] == [[miss_cell[0], miss_cell[1]]]
    assert all(s["highlights"]["keep_candidates"] == [] for s in hint_mc["stages"])

    # 5. Solved board check
    st_s, _, raw_s = post_json(
        f"{base_url}/api/next-hint",
        {
            "board": med["solution"],
            "original_board": med["original_board"],
            "pencil_marks": _empty_cands_payload(),
            "manual_removals": _empty_cands_payload(),
        },
        timeout=timeout,
    )
    assert st_s == 200, f"Solved-board /api/next-hint returned HTTP {st_s}"
    hint_s = json.loads(raw_s.decode("utf-8"))
    _assert_valid_hint_schema(hint_s, expected_stages=1)
    assert hint_s["move_kind"] == "solved", f"Expected solved, got {hint_s['move_kind']}"

    print(
        f"PASS [API] /api/next-hint coaching ({len(strategies_seen)} live moves: {sorted(set(strategies_seen))}), "
        "conflict, no-spoiler mistake, missing candidate, and solved states"
    )


# ---------------------------------------------------------------------------
# Suite C: Headless Chrome Browser E2E Runner
# ---------------------------------------------------------------------------

def run_browser_suite(base_url: str, timeout: float) -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        raise RuntimeError("node executable not found on PATH (required for headless Chrome E2E test)")
    chrome_bin = (
        os.environ.get("CHROME_BIN")
        or shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )
    if not chrome_bin:
        raise RuntimeError("No Chrome/Chromium binary found (install google-chrome or set CHROME_BIN)")

    script_path = Path(__file__).resolve().parent / "test_production_browser.mjs"
    assert script_path.is_file(), f"Browser test script missing: {script_path}"

    cmd = [node_bin, str(script_path), "--url", base_url, "--timeout-ms", str(int(timeout * 1000))]
    env = os.environ.copy()
    env["CHROME_BIN"] = chrome_bin
    proc = subprocess.run(cmd, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"Browser E2E suite failed with exit code {proc.returncode}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Automated production test suite for Sudoku.")
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help=f"Target base URL (default: {DEFAULT_URL})",
    )
    parser.add_argument("--api-only", action="store_true", help="Run only HTTP/API tests")
    parser.add_argument("--browser-only", action="store_true", help="Run only headless Chrome E2E tests")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP/action timeout in seconds (default: 15)")
    args = parser.parse_args()

    if args.api_only and args.browser_only:
        print("Error: --api-only and --browser-only cannot be combined.", file=sys.stderr)
        return 2

    base_url = args.url.rstrip("/")
    t0 = time.perf_counter()
    print(f"=== Sudoku Production Test Suite ===")
    print(f"Target: {base_url}")

    try:
        if not args.browser_only:
            check_html_and_static_assets(base_url, args.timeout)
            check_learn_library_pages(base_url, args.timeout)
            check_security_and_validation_boundaries(base_url, args.timeout)
            games = check_new_game_and_candidates(base_url, args.timeout)
            check_next_hint_coaching_and_gameplay(base_url, games, args.timeout)

        if not args.api_only:
            run_browser_suite(base_url, args.timeout)
    except Exception as exc:
        elapsed = time.perf_counter() - t0
        print(f"\nFAIL ({elapsed:.2f}s): {exc}", file=sys.stderr)
        return 1

    elapsed = time.perf_counter() - t0
    print(f"\nALL PRODUCTION CHECKS PASSED in {elapsed:.2f}s!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
