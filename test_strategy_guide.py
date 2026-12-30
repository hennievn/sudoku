"""Automated curriculum, diagram math, cross-link, and Jinja2 rendering tests
for the local Sudoku Strategy Learning Library (`/learn` & `/learn/{slug}`).

Runs with standard Python 3 (+ jinja2 for live template rendering):
    python3 test_strategy_guide.py
"""

import html
from pathlib import Path
import re
from typing import Dict, Set, Tuple

import jinja2

import hint_engine as he
import strategy_guide as sg

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"


def _box_index(r: int, c: int) -> int:
    return (r // 3) * 3 + (c // 3)


def _check_coord(coord: object, ctx: str) -> Tuple[int, int]:
    assert isinstance(coord, tuple) and len(coord) == 2, f"{ctx}: invalid coord {coord!r}"
    r, c = coord
    assert isinstance(r, int) and isinstance(c, int), f"{ctx}: non-int coord {coord!r}"
    assert 0 <= r < 9 and 0 <= c < 9, f"{ctx}: out-of-range coord {coord!r}"
    return r, c


def _check_digit(d: object, ctx: str) -> int:
    assert isinstance(d, int) and not isinstance(d, bool) and 1 <= d <= 9, f"{ctx}: invalid digit {d!r}"
    return d


def test_curriculum_structure_and_prose() -> None:
    assert len(sg.STRATEGIES) == 39, f"Expected 39 strategies, got {len(sg.STRATEGIES)}"
    assert len(sg.STRATEGY_BY_SLUG) == 39, "Duplicate strategy slugs detected"

    expected_tier_counts = {"Basic": 9, "Tough": 16, "Diabolical": 8, "Extreme": 6}
    seen_tier_counts = {k: 0 for k in expected_tier_counts}
    slug_re = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

    for idx, lesson in enumerate(sg.STRATEGIES, start=1):
        slug = lesson["slug"]
        assert lesson["number"] == idx, f"{slug}: expected number {idx}, got {lesson['number']}"
        assert slug_re.match(slug), f"Invalid URL slug: {slug!r}"
        assert lesson["tier"] in expected_tier_counts, f"{slug}: invalid tier {lesson['tier']!r}"
        seen_tier_counts[lesson["tier"]] += 1
        assert lesson["family"] in sg.CONCEPT_FAMILIES, f"{slug}: unknown family {lesson['family']!r}"

        assert isinstance(lesson["title"], str) and len(lesson["title"]) >= 4, f"{slug}: short title"
        assert isinstance(lesson["effect"], str) and len(lesson["effect"]) >= 4, f"{slug}: short effect"
        assert isinstance(lesson["prerequisites"], str) and len(lesson["prerequisites"]) >= 4, f"{slug}: short prereqs"
        assert isinstance(lesson["tagline"], str) and len(lesson["tagline"]) >= 25, f"{slug}: short tagline"

        assert len(lesson["what_to_look_for"]) >= 3, f"{slug}: need >= 3 what_to_look_for items"
        assert len(lesson["why_it_works"]) >= 2, f"{slug}: need >= 2 why_it_works paragraphs"
        assert len(lesson["tips"]) >= 2, f"{slug}: need >= 2 tips"
        assert len(lesson["related"]) >= 3, f"{slug}: need >= 3 related links"

        for field in ("what_to_look_for", "why_it_works", "tips"):
            for item in lesson[field]:
                assert isinstance(item, str) and len(item.strip()) >= 20, f"{slug}.{field}: entry too brief"

        seen_rel_slugs: Set[str] = set()
        for rel in lesson["related"]:
            r_slug = rel["slug"]
            assert r_slug != slug, f"{slug}: related link points to self"
            assert r_slug in sg.STRATEGY_BY_SLUG, f"{slug}: broken related slug {r_slug!r}"
            assert r_slug not in seen_rel_slugs, f"{slug}: duplicate related slug {r_slug!r}"
            seen_rel_slugs.add(r_slug)
            assert isinstance(rel["relation"], str) and len(rel["relation"].strip()) >= 3
            assert isinstance(rel["why"], str) and len(rel["why"].strip()) >= 20

        seen_anchors: Set[str] = set()
        for var in lesson.get("variants", ()):
            anchor = var["anchor"]
            assert slug_re.match(anchor), f"{slug}: invalid variant anchor {anchor!r}"
            assert anchor not in seen_anchors, f"{slug}: duplicate variant anchor {anchor!r}"
            seen_anchors.add(anchor)
            assert len(var["title"].strip()) >= 4 and len(var["body"].strip()) >= 20

    assert seen_tier_counts == expected_tier_counts, f"Tier count mismatch: {seen_tier_counts}"
    print("PASS test_curriculum_structure_and_prose (39 lessons, 9/16/8/6 tiers)")


def test_learn_urls_match_hint_engine() -> None:
    missing = set(he.WIKI_URLS.keys()) - set(sg.LEARN_URLS.keys())
    assert not missing, f"hint_engine strategy_ids missing from LEARN_URLS: {sorted(missing)}"

    extra = set(sg.LEARN_URLS.keys()) - set(he.WIKI_URLS.keys())
    assert not extra, f"Unexpected extra keys in LEARN_URLS: {sorted(extra)}"

    for sid, url in sg.LEARN_URLS.items():
        assert url.startswith("/learn"), f"{sid}: bad learn_url {url!r}"
        if url == "/learn#beyond-aic":
            assert sid == "extreme_fallback"
            continue
        assert url.startswith("/learn/"), f"{sid}: expected /learn/<slug>, got {url!r}"
        path_part, _, anchor = url[len("/learn/"):].partition("#")
        assert path_part in sg.STRATEGY_BY_SLUG, f"{sid}: learn_url target slug missing: {path_part!r}"
        if anchor:
            lesson = sg.STRATEGY_BY_SLUG[path_part]
            valid_anchors = {v["anchor"] for v in lesson.get("variants", ())}
            assert anchor in valid_anchors, (
                f"{sid}: anchor #{anchor} not found in /learn/{path_part} variants ({valid_anchors})"
            )

    print(f"PASS test_learn_urls_match_hint_engine ({len(sg.LEARN_URLS)}/54 IDs & anchors verified)")


def test_worked_diagrams_mathematically_valid() -> None:
    for lesson in sg.STRATEGIES:
        slug = lesson["slug"]
        diag = lesson["diagram"]
        assert isinstance(diag.get("caption"), str) and len(diag["caption"].strip()) >= 20, (
            f"{slug}: diagram caption too short"
        )

        givens: Dict[Tuple[int, int], int] = diag.get("givens", {})
        placed: Dict[Tuple[int, int], int] = diag.get("placed", {})
        cands = diag.get("cands", {})

        for coord, d in givens.items():
            _check_coord(coord, f"{slug}.givens")
            _check_digit(d, f"{slug}.givens[{coord}]")
        for coord, d in placed.items():
            _check_coord(coord, f"{slug}.placed")
            _check_digit(d, f"{slug}.placed[{coord}]")

        overlap = set(givens.keys()) & set(placed.keys())
        assert not overlap, f"{slug}: cells in both givens and placed: {overlap}"

        filled: Dict[Tuple[int, int], int] = {**givens, **placed}

        # Check zero Sudoku peer conflicts among all filled cells (givens U placed)
        row_seen = [set() for _ in range(9)]
        col_seen = [set() for _ in range(9)]
        box_seen = [set() for _ in range(9)]
        for (r, c), d in filled.items():
            b = _box_index(r, c)
            assert d not in row_seen[r], f"{slug}: duplicate {d} in row {r} at {(r, c)}"
            assert d not in col_seen[c], f"{slug}: duplicate {d} in col {c} at {(r, c)}"
            assert d not in box_seen[b], f"{slug}: duplicate {d} in box {b} at {(r, c)}"
            row_seen[r].add(d)
            col_seen[c].add(d)
            box_seen[b].add(d)

        # Validate candidates do not sit on filled cells or clash with filled peers
        cands_sets: Dict[Tuple[int, int], Set[int]] = {}
        for coord, ds in cands.items():
            r, c = _check_coord(coord, f"{slug}.cands")
            assert coord not in filled, f"{slug}: cands listed for already-filled cell {coord}"
            b = _box_index(r, c)
            dset: Set[int] = set()
            for d in ds:
                _check_digit(d, f"{slug}.cands[{coord}]")
                assert d not in row_seen[r], f"{slug}: candidate {d} at {coord} conflicts with filled row {r}"
                assert d not in col_seen[c], f"{slug}: candidate {d} at {coord} conflicts with filled col {c}"
                assert d not in box_seen[b], f"{slug}: candidate {d} at {coord} conflicts with filled box {b}"
                dset.add(d)
            assert len(dset) >= 1, f"{slug}: empty candidate list at {coord}"
            cands_sets[coord] = dset

        for role in ("pattern_cells", "pivot_cells", "target_cells", "secondary_cells"):
            for coord in diag.get(role, ()):
                _check_coord(coord, f"{slug}.{role}")

        for map_name in ("keep_candidates", "eliminate_candidates"):
            for coord, ds in diag.get(map_name, {}).items():
                _check_coord(coord, f"{slug}.{map_name}")
                assert coord in cands_sets, f"{slug}.{map_name}: cell {coord} missing from cands"
                for d in ds:
                    _check_digit(d, f"{slug}.{map_name}[{coord}]")
                    assert d in cands_sets[coord], (
                        f"{slug}.{map_name}: digit {d} not in cands[{coord}]={sorted(cands_sets[coord])}"
                    )

        for link_field in ("strong_links", "weak_links", "sightlines"):
            for pair in diag.get(link_field, ()):
                assert len(pair) == 2, f"{slug}.{link_field}: bad pair {pair!r}"
                c1 = _check_coord(pair[0], f"{slug}.{link_field}[0]")
                c2 = _check_coord(pair[1], f"{slug}.{link_field}[1]")
                assert c1 != c2, f"{slug}.{link_field}: self-loop on {c1}"

        for h_kind, h_idx in diag.get("highlight_houses", ()):
            assert h_kind in ("row", "col", "box"), f"{slug}: invalid house kind {h_kind!r}"
            assert isinstance(h_idx, int) and 0 <= h_idx < 9, f"{slug}: invalid house idx {h_idx!r}"

        # Verify HTML + SVG renderer output
        frag = sg.render_diagram_html(diag, slug=slug)
        assert frag.count('class="diag-cell') == 81, f"{slug}: diagram did not render 81 cells"
        assert 'viewBox="0 0 900 900"' in frag, f"{slug}: missing 900x900 SVG overlay"

    print("PASS test_worked_diagrams_mathematically_valid (all 39 9x9 boards + SVG overlays verified)")


def test_jinja2_templates_render_all_pages() -> None:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=True,
    )

    # 1. Hub page (/learn)
    idx_tpl = env.get_template("learn_index.html")
    idx_html = idx_tpl.render(**sg.get_index_context(), asset_version="testver123")
    assert "Learn Every Sudoku Strategy" in idx_html
    assert 'id="beyond-aic"' in idx_html
    assert "/static/learn.css?v=testver123" in idx_html
    assert "{{" not in idx_html and "{%" not in idx_html
    for lesson in sg.STRATEGIES:
        assert f'href="/learn/{lesson["slug"]}"' in idx_html, (
            f"learn_index.html missing card link for {lesson['slug']}"
        )

    # 2. All 39 individual strategy pages (/learn/{slug})
    lesson_tpl = env.get_template("learn_strategy.html")
    for lesson in sg.STRATEGIES:
        slug = lesson["slug"]
        ctx = sg.get_lesson_context(slug)
        assert ctx is not None, f"get_lesson_context({slug!r}) returned None"
        page_html = lesson_tpl.render(**ctx, asset_version="testver123")
        assert html.escape(lesson["title"]) in page_html, f"{slug}: title missing in rendered HTML"
        assert "learn-svg-overlay" in page_html, f"{slug}: SVG overlay missing in rendered HTML"
        assert "What to Look For on the Board" in page_html
        assert "Related Methods" in page_html
        assert "{{" not in page_html and "{%" not in page_html
        for rel in lesson["related"]:
            assert f'href="/learn/{rel["slug"]}"' in page_html, (
                f"{slug}: rendered page missing related link to {rel['slug']}"
            )
        for var in lesson.get("variants", ()):
            assert f'id="{var["anchor"]}"' in page_html, (
                f"{slug}: rendered page missing variant anchor id={var['anchor']!r}"
            )

    # 3. Unknown slug returns None (maps to HTTP 404 in FastAPI)
    assert sg.get_lesson_context("does-not-exist") is None
    assert sg.get_lesson_context("") is None

    print("PASS test_jinja2_templates_render_all_pages (/learn + all 39 /learn/{slug} pages rendered cleanly)")


def main() -> int:
    test_curriculum_structure_and_prose()
    test_learn_urls_match_hint_engine()
    test_worked_diagrams_mathematically_valid()
    test_jinja2_templates_render_all_pages()
    print("\nALL STRATEGY LEARNING LIBRARY TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
