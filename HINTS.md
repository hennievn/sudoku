# Sudoku Hint Engine & Strategy Reference

The built-in **Next Move Hint** coach (`Hint` button or keyboard `M`) analyzes your live board and pencil marks using a pure-Python logical solver (`hint_engine.py`) covering **39 human strategy families** aligned with [SudokuWiki.org](https://www.sudokuwiki.org/), HoDoKu, and Sudoku.Coach.

---

## How the 3-Step Socratic Coach Works

The coach **never plays a move for you**. Instead, it reveals each logical deduction in three progressive stages so you can stop as soon as you spot the move yourself:

1. **Step 1 of 3 — What & Where:** Names the strategy, highlights the region or cells forming the pattern, and offers a **Learn Method ↗** button (alongside the persistent **Learn ↗** link in the card header) that opens our built-in teacher-style lesson page (`/learn/{slug}`) in a new tab while automatically pausing your game timer.
2. **Step 2 of 3 — Why the Logic Holds:** Explains the exact digits, strong/weak links, or locked subsets forcing the deduction.
3. **Step 3 of 3 — Exact Placement or Elimination:** Identifies the target cell(s) and the exact digit(s) to place or cross out. Once you make the move on the board, the hint card automatically acknowledges completion and clears.

> **Interactive Strategy Learning Library (`/learn`):** Every one of the 39 strategy families below has a dedicated local HTML lesson (`/learn/{slug}`) with a *What to Look For on the Board* checklist, a worked 9×9 diagram with Okabe-Ito highlights and SVG strong/weak/sightline overlays, plain-English mathematical intuition, teacher tips, and cross-linked related methods. You can also browse the full library from the **Help & Strategy (`I`)** dialog.

---

## Colorblind-Accessible Board Highlight Legend

Every visual cue on the board uses an **Okabe-Ito colorblind-safe palette** paired with a **distinct non-color border or shape**, so every role stays unmistakable under Protanopia, Deuteranopia, Tritanopia, and grayscale vision in both Light and Dark modes:

| Board Role | Color (Light / Dark) | Non-Color Shape Cue | Meaning |
| :--- | :--- | :--- | :--- |
| **Pattern Cells** | Cobalt Blue / Sky Blue | **Solid** inner frame | Core cells of the pattern (subset, fish base, floor, or chain body) |
| **Pivot / Hinge Cells** | Dark Amber / Gold | **Dashed** inner frame | Hinges, roofs, fins, alternating color sets, or chain endpoints |
| **Action Target Cells** | Reddish-Purple / Magenta | **Double-ring** bullseye frame | Cell(s) where you place a digit, eliminate a candidate, or clear an error |
| **Supporting Context** | Neutral Slate | **Dotted** inner frame | Filled peer blockers, house context, or third-box chute segments |
| **Keep Candidate Pill** | Cobalt Blue (`#fff` text) | **Solid rounded square** | Candidate digit(s) driving or forced by the deduction |
| **Eliminate Candidate Pill** | Vermilion (`#fff` text) | **Capsule + 2px strikethrough** | Candidate digit(s) proven impossible and ready to cross out |

---

## Pre-Flight Sanity Checks (`Check` Tier)

Before searching for logical moves, the engine verifies the integrity of your board without spoiling the solution:

* **Modified Clue (`clue_mismatch`):** Guards against any altered starting clue relative to the original puzzle.
* **Rule Conflict (`rule_conflict`):** Detects duplicate digits in a Row, Column, or 3×3 Box and points out the clashing entries.
* **Mistake Check / Dead End (`wrong_entry`):** Checks your placed Pen digits against the puzzle’s unique solution (or flags cells with zero legal digits remaining) and guides you to clear the erroneous entry without telling you the answer.
* **Candidate Check (`missing_candidate`):** Detects when manual pencil-mark eliminations have accidentally removed a cell’s true solution digit and lets you restore notes on that cell cleanly.

---

## All 39 Human Strategy Families (In Execution Order)

Strategies are evaluated strictly from easiest to hardest so the coach always recommends the simplest valid move available.

### Tier 1 — Basic Strategies (9 Families)

1. **Last Digit (Full House)** (`full_house`) — [SudokuWiki](https://www.sudokuwiki.org/Getting_Started)  
   A Row, Column, or Box has 8 filled cells; the single remaining empty cell takes the one missing digit 1–9.
2. **Hidden Single** (`hidden_single`) — [SudokuWiki](https://www.sudokuwiki.org/Getting_Started)  
   Within a Box, Row, or Column, a missing digit can legally fit into only one empty cell (classic scanning and cross-hatching).
3. **Naked Single** (`naked_single`) — [SudokuWiki](https://www.sudokuwiki.org/Naked_Candidates)  
   A single empty cell sees 8 other digits across its Row, Column, and Box (or candidate eliminations), leaving only one legal digit.
4. **Naked Pair & Locked Pair** (`naked_pair`, `locked_pair`) — [SudokuWiki](https://www.sudokuwiki.org/Naked_Candidates)  
   Two cells in a house contain only the same two candidates `{a, b}`, eliminating `a` and `b` from all other cells in that house. When both cells share a Box *and* a Row/Column (**Locked Pair**), both houses are cleared at once.
5. **Pointing Pair & Pointing Triple** (`pointing_pair`, `pointing_triple`) — [SudokuWiki](https://www.sudokuwiki.org/Intersection_Removal)  
   Inside a 3×3 Box, all remaining spots for digit `d` lie along a single Row or Column, eliminating `d` from the rest of that line outside the Box.
6. **Box/Line Reduction (Claiming)** (`box_line_reduction`) — [SudokuWiki](https://www.sudokuwiki.org/Intersection_Removal)  
   Along a Row or Column, all remaining spots for digit `d` fall inside a single 3×3 Box, eliminating `d` from the rest of that Box.
7. **Hidden Pair** (`hidden_pair`) — [SudokuWiki](https://www.sudokuwiki.org/Hidden_Candidates)  
   Two digits appear in only the same two cells of a house, allowing all *other* candidates to be stripped from those two cells.
8. **Naked Triple & Locked Triple** (`naked_triple`, `locked_triple`) — [SudokuWiki](https://www.sudokuwiki.org/Naked_Candidates)  
   Three cells in a house hold a combined union of only three digits `{a, b, c}` (even if each cell has only 2 or 3 of them), eliminating `{a, b, c}` elsewhere in the house (and in both intersecting houses when all three share a Box and a line as a **Locked Triple**).
9. **Hidden Triple** (`hidden_triple`) — [SudokuWiki](https://www.sudokuwiki.org/Hidden_Candidates)  
   Three digits are restricted to the same three cells of a house, stripping all other candidates from those three cells.

---

### Tier 2 — Tough Strategies (16 Families)

10. **BUG+1 (Bi-Value Universal Grave + 1)** (`bug_plus_one`) — [SudokuWiki](https://www.sudokuwiki.org/BUG)  
    Every unsolved cell on a uniquely solvable board has 2 candidates except one tri-value cell. Placing the single candidate that appears 3 times in its Row, Column, and Box avoids a deadly multi-solution bivalue grave.
11. **X-Wing** (`x_wing`) — [SudokuWiki](https://www.sudokuwiki.org/X_Wing_Strategy)  
    In two parallel Rows (or Columns), digit `d` appears only in the same two Columns (or Rows), locking `d` to those corners and eliminating it elsewhere along the two cover lines.
12. **Unique Rectangles (Types 1, 2 & 4)** (`unique_rectangle_1`, `unique_rectangle_2`, `unique_rectangle_4`) — [SudokuWiki](https://www.sudokuwiki.org/Unique_Rectangles)  
    Prevents a 4-cell rectangle spanning two Rows, two Columns, and two Boxes from collapsing into a swappable two-solution `{a, b}` deadly pattern:
    * *Type 1:* 3 bi-value floor cells `{a, b}` → eliminate `{a, b}` from the 4th roof cell.
    * *Type 2:* 2 floor cells `{a, b}` + 2 roof cells `{a, b, x}` → eliminate extra candidate `x` from common peers of both roof cells.
    * *Type 4:* 2 floor cells `{a, b}` + a strong link on `a` across the two roof cells → eliminate `b` from the roof cells.
13. **Avoidable Rectangles (Types 1 & 2)** (`avoidable_rectangle_1`, `avoidable_rectangle_2`) — [SudokuWiki](https://www.sudokuwiki.org/Avoidable_Rectangles)  
    Applies uniqueness logic when 2 or 3 corners of a 2-box rectangle have already been *solved by the player* (none of the 4 corners may be an initial given clue):
    * *Type 1:* 3 solved corners (`a, b, a`) → eliminate `b` from the 4th unsolved corner.
    * *Type 2:* 2 adjacent solved corners (`a, b`) + 2 opposite bi-value corners `{b, x}` and `{a, x}` → eliminate `x` from their common peers.
14. **Skyscraper** (`skyscraper`) — [SudokuWiki](https://www.sudokuwiki.org/Skyscraper)  
    Two parallel conjugate pairs on digit `d` share one base line; at least one of the two unaligned roof cells must be `d`, eliminating `d` from cells seeing both roofs.
15. **2-String Kite** (`two_string_kite`) — [SudokuWiki](https://www.sudokuwiki.org/2_String_Kite)  
    A Row strong link and a Column strong link on digit `d` meet inside one 3×3 Box; at least one of the two outer endpoints must be `d`, eliminating `d` from their common peer.
16. **Turbot Fish (Crane)** (`turbot_fish`) — [SudokuWiki](https://www.sudokuwiki.org/X_Cycles)  
    Completes the 4-cell single-digit strong-weak-strong family by joining a diagonal Box strong link on digit `d` via a line weak link to a perpendicular Row or Column strong link, eliminating `d` from peers seeing both outer endpoints.
17. **Chute Remote Pairs** (`chute_remote_pairs`) — [SudokuWiki](https://www.sudokuwiki.org/Chute_Remote_Pairs)  
    Two non-seeing identical bi-value cells `{a, b}` share a 3-box horizontal band or vertical stack. If digit `a` cannot appear in the 3-cell unused segment of the third box, `a` in that box forces at least one endpoint to be `b`, eliminating `b` from cells seeing both endpoints.
18. **Remote Pairs** (`remote_pairs`) — [SudokuWiki](https://www.sudokuwiki.org/Remote_Pairs)  
    An even-length chain (4, 6, or 8 cells) of identical bi-value pairs `{a, b}` connected by peer visibility. Opposite-parity endpoints guarantee one holds `a` and the other holds `b`, eliminating *both* `a` and `b` from any cell seeing both endpoints.
19. **Y-Wing (XY-Wing)** (`y_wing`) — [SudokuWiki](https://www.sudokuwiki.org/Y_Wing_Strategy)  
    A bi-value hinge `{x, y}` sees two bi-value pincers `{x, z}` and `{y, z}`. Either value of the hinge forces one pincer to `z`, eliminating `z` from cells seeing both pincers.
20. **XYZ-Wing** (`xyz_wing`) — [SudokuWiki](https://www.sudokuwiki.org/XYZ_Wing)  
    A tri-value hinge `{x, y, z}` sees two bi-value pincers `{x, z}` and `{y, z}`. One of the three cells must be `z`, eliminating `z` from cells seeing all three.
21. **W-Wing** (`w_wing`) — [SudokuWiki](https://www.sudokuwiki.org/W_Wing)  
    Two non-seeing identical bi-value cells `{a, b}` each see opposite ends of a strong link on `a`. At least one `{a, b}` cell must take `b`, eliminating `b` from their common peers.
22. **Empty Rectangle** (`empty_rectangle`) — [SudokuWiki](https://www.sudokuwiki.org/Empty_Rectangles)  
    All candidates for digit `d` inside a Box lie on one Row and one Column (forming an L/T shape), paired with a perpendicular conjugate pair outside the Box to eliminate `d` at the opposing intersection.
23. **Simple Colouring (Rules 2 & 4)** (`simple_colouring_trap`, `simple_colouring_wrap`) — [SudokuWiki](https://www.sudokuwiki.org/Simple_Colouring)  
    Alternates two colors across connected conjugate pairs of a single digit `d`:
    * *Rule 2 (Twice in a Unit):* Two same-colored cells see each other → eliminate that entire color.
    * *Rule 4 (Two Colors Elsewhere):* An uncolored cell sees both colors → eliminate `d` from that cell.
24. **Naked Quad & Hidden Quad** (`naked_quad`, `hidden_quad`) — [SudokuWiki](https://www.sudokuwiki.org/Naked_Candidates) / [Hidden Candidates](https://www.sudokuwiki.org/Hidden_Candidates)  
    Four cells in a house restricted to four digits (Naked Quad) or four digits restricted to four cells (Hidden Quad), locking those digits and clearing candidates accordingly.
25. **Swordfish** (`swordfish`) — [SudokuWiki](https://www.sudokuwiki.org/Sword_Fish_Strategy)  
    Irreducible 3×3 fish: in three Rows (or Columns), digit `d` is confined to the same three Columns (or Rows), eliminating `d` elsewhere along those three cover lines.

---

### Tier 3 — Diabolical Strategies (8 Families)

26. **Unique Rectangles (Types 3, 5 & 6)** (`unique_rectangle_3`, `unique_rectangle_5`, `unique_rectangle_6`) — [SudokuWiki](https://www.sudokuwiki.org/Unique_Rectangles)  
    * *Type 3:* Extra candidates in the two roof cells act as a virtual cell forming a Naked Pair/Triple/Quad with peers in a shared house.
    * *Type 5:* Two diagonal (or three) roof cells share a single extra candidate `x`, eliminating `x` from cells seeing all roof cells.
    * *Type 6:* Diagonal floor/roof layout with X-Wing strong links on one UR digit across both rows and both columns, eliminating that digit from both roof cells.
27. **Hidden Unique Rectangles (Types 1 & 2)** (`hidden_unique_rectangle`) — [SudokuWiki](https://www.sudokuwiki.org/Hidden_Unique_Rectangles)  
    Detects deadly rectangles obscured by cluttered extra candidates (only 1 or 2 bi-value corners) using strong links along the opposite corner’s Row and/or Column to force an elimination.
28. **Jellyfish** (`jellyfish`) — [SudokuWiki](https://www.sudokuwiki.org/Jelly_Fish_Strategy)  
    Irreducible 4×4 fish: digit `d` across four base Rows (or Columns) lies inside only four cover Columns (or Rows), eliminating `d` elsewhere in those four cover lines.
29. **Finned & Sashimi X-Wing** (`finned_x_wing`, `sashimi_x_wing`) — [SudokuWiki](https://www.sudokuwiki.org/Finned_X_Wing)  
    An X-Wing with 1–2 extra "fin" candidates confined to a single Box on one base line (or a **Sashimi** variant where the base fish corner inside the fin box is absent). Eliminates `d` from cover-line cells inside the fin’s Box that see every fin.
30. **X-Cycles (Rules 1, 2 & 3)** (`x_cycle_continuous`, `x_cycle_strong`, `x_cycle_weak`) — [SudokuWiki](https://www.sudokuwiki.org/X_Cycles)  
    Alternating strong/weak loops and chains on a single digit `d`:
    * *Rule 1 (Continuous Loop):* Even alternating loop turns every weak link strong, eliminating `d` along all weak-link houses.
    * *Rule 2 (Strong Discontinuity):* Odd loop where two strong links meet at a cell → places `d` directly in that cell.
    * *Rule 3 (Weak Discontinuity / X-Chain):* Strong-to-strong alternating chain eliminates `d` from cells seeing both endpoints.
31. **XY-Chain** (`xy_chain`) — [SudokuWiki](https://www.sudokuwiki.org/XY_Chains)  
    A chain of 4 to 8 bi-value cells linked by shared candidates whose endpoints share candidate `x`. At least one endpoint must be `x`, eliminating `x` from cells seeing both ends.
32. **3D Medusa (Rules 1–6)** (`medusa_3d`) — [SudokuWiki](https://www.sudokuwiki.org/3D_Medusa)  
    Multi-digit two-coloring network linking candidates across both bi-value cells and bi-local houses, checking all 6 SudokuWiki contradiction and trap rules (*Twice in a Cell*, *Twice in a Unit*, *Two Colors in a Cell*, *Two Colors Elsewhere*, *Unit + Cell*, and *Emptied Cell*).
33. **WXYZ-Wing** (`wxyz_wing`) — [SudokuWiki](https://www.sudokuwiki.org/WXYZ_Wing)  
    A 4-cell bent quad holding 4 total candidates `{w, x, y, z}` across multiple houses where 3 digits are mutually peer-restricted and `z` is the non-restricted digit. At least one `z`-holder in the wing must take `z`, eliminating `z` from external cells seeing all `z`-holders.

---

### Tier 4 — Extreme Strategies (6 Families)

34. **Finned & Sashimi Swordfish** (`finned_swordfish`, `sashimi_swordfish`) — [SudokuWiki](https://www.sudokuwiki.org/Finned_Swordfish)  
    3×3 extension of Finned/Sashimi Fish: two clean base lines plus one finned base line whose fin(s) sit inside a single Box intersecting a cover line, eliminating `d` from cover-line cells inside that Box outside the three base lines.
35. **Sue de Coq** (`sue_de_coq`) — [SudokuWiki](https://www.sudokuwiki.org/Sue_de_Coq)  
    *Two-Sector Disjoint Subsets*: a 2- or 3-cell Box/Line intersection containing extra candidates paired with disjoint candidate subsets in the rest of the Line and the rest of the Box so total digits equal total cells — simultaneously locking and clearing both houses.
36. **ALS-XZ (Singly & Doubly Linked)** (`als_xz`) — [SudokuWiki](https://www.sudokuwiki.org/Almost_Locked_Sets)  
    Pairs two disjoint Almost Locked Sets (*N* cells in a house holding *N+1* candidates) sharing a **Restricted Common Candidate (RCC)** `x`:
    * *Singly Linked:* Eliminates any other shared candidate `z` from external cells seeing all `z`-holders in both sets.
    * *Doubly Linked (2 RCCs):* Locks both ALSs simultaneously, eliminating non-RCC digits from peers of each ALS as well as RCC digits seeing both sets.
37. **ALS-XY-Wing** (`als_xy_wing`) — [SudokuWiki](https://www.sudokuwiki.org/Almost_Locked_Sets)  
    Three disjoint ALSs where hinge ALS `C` links to pincer ALS `A` via RCC `x` and pincer ALS `B` via RCC `y` (`x ≠ y`). Because `C` can lose at most one candidate, either `A` or `B` locks onto shared candidate `z`, eliminating `z` from external cells seeing all `z`-holders in `A ∪ B`.
38. **Alternating Inference Chains (AIC Types 1 & 2)** (`aic`) — [SudokuWiki](https://www.sudokuwiki.org/Alternating_Inference_Chains)  
    Multi-digit alternating strong (`=`) and weak (`—`) inference chains starting and ending on strong links so at least one endpoint literal must be true:
    * *Type 1 (same digit):* Eliminates `d` from cells seeing both endpoints.
    * *Type 2 (different digits on seeing cells):* Eliminates each endpoint’s digit from the opposite endpoint cell (or trims extra candidates when both endpoints lie in the same cell).
39. **Grouped AIC (Grouped X-Cycles)** (`grouped_aic`) — [SudokuWiki](https://www.sudokuwiki.org/Grouped_X_Cycles)  
    Extends AIC with 2- and 3-cell Box/Line mini-line group nodes, unlocking grouped strong links when a house’s candidates split cleanly between a single cell/group and a Box-Line intersection.

---

## Beyond Grouped AIC: SudokuWiki Extreme Bridge

When a handcrafted or ultra-extreme puzzle requires multi-branch trial-and-error networks or rare overlay patterns beyond Grouped AIC — such as **Forcing Chains / Forcing Nets**, **Bowman's Bingo**, **Exocet / Double Exocet**, **Death Blossom**, **Pattern Overlay (POM)**, or **Franken/Mutant/Kraken Fish** — the coach highlights the tightest unsolved starting cell and provides a one-click **Open in SudokuWiki ↗** link pre-loaded with your exact live board and pencil marks (`?bd=S9B...`).
