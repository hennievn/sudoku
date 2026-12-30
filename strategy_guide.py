"""Local HTML Strategy Learning Library curriculum index and SVG 9x9 board renderer.

Provides:
- `STRATEGIES`: All 39 ordered teacher-style lessons (#1..#39, Basic -> Extreme).
- `STRATEGY_BY_SLUG`: Lookup map for `/learn/{slug}` routes.
- `LEARN_URLS`: Exact mapping from every `hint_engine.py` `strategy_id` to its local `/learn/...` URL.
- `render_diagram_html(diagram)`: Pure-Python HTML + inline `<svg viewBox="0 0 900 900">`
  worked 9x9 board diagram renderer using our colorblind-safe Okabe-Ito visual language.
- `get_lesson_context(slug)`: Full Jinja2 template context for `/learn/{slug}`.
"""

import html
import math
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from strategy_lessons_advanced import ADVANCED_LESSONS
from strategy_lessons_basic_tough import BASIC_AND_TOUGH_LESSONS

ROW_LABELS = ("A", "B", "C", "D", "E", "F", "G", "H", "J")

STRATEGIES: List[Dict[str, Any]] = BASIC_AND_TOUGH_LESSONS + ADVANCED_LESSONS
STRATEGY_BY_SLUG: Dict[str, Dict[str, Any]] = {s["slug"]: s for s in STRATEGIES}

TIER_ORDER = ("Basic", "Tough", "Diabolical", "Extreme")
TIER_META: Dict[str, Dict[str, str]] = {
    "Basic": {
        "slug": "basic",
        "description": "Foundational scanning, single-digit placements, locked intersections, and 2–3 cell subsets.",
    },
    "Tough": {
        "slug": "tough",
        "description": "Classic intermediate patterns: X-Wing, Swordfish, Wings, Uniqueness, Single-Digit Chains, and Simple Colouring.",
    },
    "Diabolical": {
        "slug": "diabolical",
        "description": "Multi-step chains, loops, advanced uniqueness, Finned X-Wing, Jellyfish, 3D Medusa, and WXYZ-Wing.",
    },
    "Extreme": {
        "slug": "extreme",
        "description": "Master-level set theory and inference engines: Finned Swordfish, Sue de Coq, Almost Locked Sets, and Grouped AIC.",
    },
}

CONCEPT_FAMILIES: Tuple[str, ...] = (
    "Singles & Subsets",
    "Intersections",
    "Fish",
    "Single-Digit Chains",
    "Wings & Bent Sets",
    "Uniqueness",
    "Colouring Networks",
    "Almost Locked Sets & AICs",
)

# Maps every hint_engine.py strategy_id to its local teacher lesson (and sub-variant anchor where applicable)
LEARN_URLS: Dict[str, str] = {
    "full_house": "/learn/full-house",
    "hidden_single": "/learn/hidden-single",
    "naked_single": "/learn/naked-single",
    "naked_pair": "/learn/naked-pair",
    "locked_pair": "/learn/naked-pair#locked-pair",
    "pointing_pair": "/learn/pointing-pair",
    "pointing_triple": "/learn/pointing-pair#pointing-triple",
    "box_line_reduction": "/learn/box-line-reduction",
    "hidden_pair": "/learn/hidden-pair",
    "naked_triple": "/learn/naked-triple",
    "locked_triple": "/learn/naked-triple#locked-triple",
    "hidden_triple": "/learn/hidden-triple",
    "bug_plus_one": "/learn/bug-plus-one",
    "x_wing": "/learn/x-wing",
    "unique_rectangle_1": "/learn/unique-rectangles",
    "unique_rectangle_2": "/learn/unique-rectangles#type-2",
    "unique_rectangle_4": "/learn/unique-rectangles#type-4",
    "avoidable_rectangle_1": "/learn/avoidable-rectangles",
    "avoidable_rectangle_2": "/learn/avoidable-rectangles#type-2",
    "skyscraper": "/learn/skyscraper",
    "two_string_kite": "/learn/two-string-kite",
    "turbot_fish": "/learn/turbot-fish",
    "chute_remote_pairs": "/learn/chute-remote-pairs",
    "remote_pairs": "/learn/remote-pairs",
    "y_wing": "/learn/y-wing",
    "xyz_wing": "/learn/xyz-wing",
    "w_wing": "/learn/w-wing",
    "empty_rectangle": "/learn/empty-rectangle",
    "simple_colouring_trap": "/learn/simple-colouring",
    "simple_colouring_wrap": "/learn/simple-colouring#color-wrap",
    "naked_quad": "/learn/quads",
    "hidden_quad": "/learn/quads#hidden-quad",
    "swordfish": "/learn/swordfish",
    "unique_rectangle_3": "/learn/unique-rectangles-advanced",
    "unique_rectangle_5": "/learn/unique-rectangles-advanced#type-5",
    "unique_rectangle_6": "/learn/unique-rectangles-advanced#type-6",
    "hidden_unique_rectangle": "/learn/hidden-unique-rectangles",
    "jellyfish": "/learn/jellyfish",
    "finned_x_wing": "/learn/finned-x-wing",
    "sashimi_x_wing": "/learn/finned-x-wing#sashimi",
    "x_cycle_continuous": "/learn/x-cycles",
    "x_cycle_strong": "/learn/x-cycles#rule-2",
    "x_cycle_weak": "/learn/x-cycles#rule-3",
    "xy_chain": "/learn/xy-chain",
    "medusa_3d": "/learn/3d-medusa",
    "wxyz_wing": "/learn/wxyz-wing",
    "finned_swordfish": "/learn/finned-swordfish",
    "sashimi_swordfish": "/learn/finned-swordfish#sashimi",
    "sue_de_coq": "/learn/sue-de-coq",
    "als_xz": "/learn/als-xz",
    "als_xy_wing": "/learn/als-xy-wing",
    "aic": "/learn/aic",
    "grouped_aic": "/learn/grouped-aic",
    "extreme_fallback": "/learn#beyond-aic",
}


def _trimmed_segment(
    c1: Tuple[int, int],
    c2: Tuple[int, int],
    trim_start: float = 28.0,
    trim_end: float = 28.0,
) -> Tuple[float, float, float, float]:
    """Converts two (row, col) cells to trimmed SVG coordinates in a 900x900 viewBox."""
    x1, y1 = c1[1] * 100.0 + 50.0, c1[0] * 100.0 + 50.0
    x2, y2 = c2[1] * 100.0 + 50.0, c2[0] * 100.0 + 50.0
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    if dist <= trim_start + trim_end + 8.0:
        return x1, y1, x2, y2
    ux, uy = dx / dist, dy / dist
    return (
        x1 + ux * trim_start,
        y1 + uy * trim_start,
        x2 - ux * trim_end,
        y2 - uy * trim_end,
    )


def render_diagram_html(diagram: Dict[str, Any], slug: str = "board") -> str:
    """Renders a responsive 9x9 Sudoku worked graphic with A-J / 1-9 coordinates and SVG link overlays."""
    givens: Dict[Tuple[int, int], int] = diagram.get("givens", {})
    placed: Dict[Tuple[int, int], int] = diagram.get("placed", {})
    cands: Dict[Tuple[int, int], Sequence[int]] = diagram.get("cands", {})
    pattern_set: Set[Tuple[int, int]] = set(diagram.get("pattern_cells", ()))
    pivot_set: Set[Tuple[int, int]] = set(diagram.get("pivot_cells", ()))
    target_set: Set[Tuple[int, int]] = set(diagram.get("target_cells", ()))
    secondary_set: Set[Tuple[int, int]] = set(diagram.get("secondary_cells", ()))
    keep_map: Dict[Tuple[int, int], Set[int]] = {
        cell: set(ds) for cell, ds in diagram.get("keep_candidates", {}).items()
    }
    elim_map: Dict[Tuple[int, int], Set[int]] = {
        cell: set(ds) for cell, ds in diagram.get("eliminate_candidates", {}).items()
    }
    highlight_houses = diagram.get("highlight_houses", ())
    strong_links = diagram.get("strong_links", ())
    weak_links = diagram.get("weak_links", ())
    sightlines = diagram.get("sightlines", ())
    caption = str(diagram.get("caption", ""))

    # 1. Column & Row Coordinate Headers
    col_labels_html = "".join(
        f'<div class="diag-coord diag-col-coord">{c + 1}</div>' for c in range(9)
    )
    row_labels_html = "".join(
        f'<div class="diag-coord diag-row-coord">{lbl}</div>' for lbl in ROW_LABELS
    )

    # 2. 81 Cells
    cells_html_parts: List[str] = []
    for r in range(9):
        for c in range(9):
            coord = (r, c)
            classes = ["diag-cell"]
            if c in (2, 5):
                classes.append("box-right")
            if r in (2, 5):
                classes.append("box-bottom")
            if coord in secondary_set:
                classes.append("hint-secondary")
            if coord in pattern_set:
                classes.append("hint-pattern")
            if coord in pivot_set:
                classes.append("hint-pivot")
            if coord in target_set:
                classes.append("hint-target")

            inner = ""
            if coord in givens:
                classes.append("is-given")
                inner = f'<span class="diag-digit">{givens[coord]}</span>'
            elif coord in placed:
                classes.append("is-placed")
                inner = f'<span class="diag-digit">{placed[coord]}</span>'
            elif coord in cands:
                cell_cands = set(cands[coord])
                keep_ds = keep_map.get(coord, set())
                elim_ds = elim_map.get(coord, set())
                marks_parts: List[str] = []
                for d in range(1, 10):
                    if d in cell_cands:
                        m_cls = ["diag-mark"]
                        if d in elim_ds:
                            m_cls.append("hint-eliminate")
                        elif d in keep_ds:
                            m_cls.append("hint-keep")
                        marks_parts.append(f'<span class="{" ".join(m_cls)}">{d}</span>')
                    else:
                        marks_parts.append('<span class="diag-mark"></span>')
                inner = f'<div class="diag-pencil-grid">{"".join(marks_parts)}</div>'

            cells_html_parts.append(
                f'<div class="{" ".join(classes)}" data-r="{r}" data-c="{c}">{inner}</div>'
            )

    # 3. Inline SVG Overlay (House bands + Strong Links + Weak Links + Sightline Arrows)
    safe_id = "".join(ch if ch.isalnum() else "-" for ch in slug)
    marker_id = f"arrow-{safe_id}"
    svg_parts: List[str] = [
        f'<svg class="learn-svg-overlay" viewBox="0 0 900 900" aria-hidden="true">',
        "<defs>",
        f'<marker id="{marker_id}" viewBox="0 0 12 12" refX="10" refY="6" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '<path d="M 1 1.5 L 10.5 6 L 1 10.5 z" class="svg-sightline-head" />',
        "</marker>",
        "</defs>",
    ]

    for h_kind, h_idx in highlight_houses:
        if h_kind == "row":
            svg_parts.append(
                f'<rect x="4" y="{h_idx * 100 + 4}" width="892" height="92" rx="8" class="svg-house-band" />'
            )
        elif h_kind == "col":
            svg_parts.append(
                f'<rect x="{h_idx * 100 + 4}" y="4" width="92" height="892" rx="8" class="svg-house-band" />'
            )
        elif h_kind == "box":
            br, bc = (h_idx // 3) * 300, (h_idx % 3) * 300
            svg_parts.append(
                f'<rect x="{bc + 4}" y="{br + 4}" width="292" height="292" rx="10" class="svg-house-band" />'
            )

    for c1, c2 in strong_links:
        x1, y1, x2, y2 = _trimmed_segment(c1, c2, 28.0, 28.0)
        svg_parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="svg-link-halo" />'
        )
        svg_parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="svg-strong-link" />'
        )

    for c1, c2 in weak_links:
        x1, y1, x2, y2 = _trimmed_segment(c1, c2, 28.0, 28.0)
        svg_parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="svg-link-halo" />'
        )
        svg_parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="svg-weak-link" />'
        )

    for c1, c2 in sightlines:
        x1, y1, x2, y2 = _trimmed_segment(c1, c2, 30.0, 32.0)
        svg_parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'class="svg-sightline" marker-end="url(#{marker_id})" />'
        )

    svg_parts.append("</svg>")

    # 4. Compact Active Symbol Legend (only shows symbols used in this diagram)
    legend_items: List[str] = []
    if pattern_set:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch swatch-pattern"></span>Pattern cell</span>'
        )
    if pivot_set:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch swatch-pivot"></span>Pivot / roof / fin</span>'
        )
    if target_set:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch swatch-target"></span>Action target</span>'
        )
    if secondary_set:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch swatch-secondary"></span>Supporting peer</span>'
        )
    if keep_map:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch swatch-keep">5</span>Key candidate</span>'
        )
    if elim_map:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch swatch-elim">5</span>Eliminate</span>'
        )
    if strong_links:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch-line swatch-strong"></span>Strong link (=)</span>'
        )
    if weak_links:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch-line swatch-weak"></span>Weak link (—)</span>'
        )
    if sightlines:
        legend_items.append(
            '<span class="diag-legend-item"><span class="swatch-line swatch-sight"></span>Sightline</span>'
        )

    legend_html = (
        f'<div class="diag-legend" aria-label="Diagram legend">{"".join(legend_items)}</div>'
        if legend_items
        else ""
    )
    caption_html = f'<figcaption class="diag-caption">{html.escape(caption)}</figcaption>' if caption else ""

    return (
        '<figure class="learn-diagram-figure">'
        '<div class="learn-board-frame">'
        '<div class="diag-corner" aria-hidden="true"></div>'
        f'<div class="diag-col-bar" aria-hidden="true">{col_labels_html}</div>'
        f'<div class="diag-row-bar" aria-hidden="true">{row_labels_html}</div>'
        '<div class="learn-board-grid" role="img" '
        f'aria-label="{html.escape(caption or "Worked Sudoku strategy diagram")}">'
        f'{"".join(cells_html_parts)}'
        f'{"".join(svg_parts)}'
        "</div>"
        "</div>"
        f"{legend_html}"
        f"{caption_html}"
        "</figure>"
    )


def get_index_context() -> Dict[str, Any]:
    """Builds Jinja2 context for the `/learn` Strategy Library Hub."""
    tiers_grouped = []
    for tier in TIER_ORDER:
        items = [s for s in STRATEGIES if s["tier"] == tier]
        tiers_grouped.append({
            "name": tier,
            "slug": TIER_META[tier]["slug"],
            "description": TIER_META[tier]["description"],
            "lessons": items,
        })
    return {
        "total_strategies": len(STRATEGIES),
        "tiers_grouped": tiers_grouped,
        "concept_families": CONCEPT_FAMILIES,
    }


def get_lesson_context(slug: str) -> Optional[Dict[str, Any]]:
    """Builds full Jinja2 context for `/learn/{slug}`, or None if unknown."""
    lesson = STRATEGY_BY_SLUG.get(slug)
    if lesson is None:
        return None
    idx = lesson["number"] - 1
    prev_lesson = STRATEGIES[idx - 1] if idx > 0 else None
    next_lesson = STRATEGIES[idx + 1] if idx + 1 < len(STRATEGIES) else None

    related_resolved = []
    for rel in lesson.get("related", ()):
        target = STRATEGY_BY_SLUG.get(rel["slug"])
        if target is not None:
            related_resolved.append({
                "slug": target["slug"],
                "title": target["title"],
                "tier": target["tier"],
                "number": target["number"],
                "relation": rel["relation"],
                "why": rel["why"],
            })

    return {
        "lesson": lesson,
        "diagram_html": render_diagram_html(lesson["diagram"], slug=lesson["slug"]),
        "prev_lesson": prev_lesson,
        "next_lesson": next_lesson,
        "related_lessons": related_resolved,
        "total_strategies": len(STRATEGIES),
    }
