# Design directions

Phase 3 of the upgrade proposed three directions. **A was chosen and built.** The other two are
kept here for reference. All three share the same tokens (`ui/theme.py`), so switching later
means changing values, not components.

## A. Matchday programme (chosen)
Deep FPL purple header band with a green rule, warm off-white paper and condensed uppercase
section headings (Barlow Condensed), Inter for body text and numbers. Cards for players and a
pitch for the squad. It feels like the printed programme you buy at the ground: confident and
editorial, with high information density.
- Accent green (`#00ff85`) is fill-only, because it fails contrast as text on light backgrounds.
  Text accents use purple.
- Dark mode is its own palette (aubergine surfaces, lifted pink and green), not an automatic flip.

## B. Analyst terminal (not built)
Near-black panels, monospaced numbers, dense tables first and charts second, with a single cyan
accent. Best for power users and spreadsheet lovers. It was rejected because it hides the
"what should I do this week" answer behind data.

## C. Clean broadcast (not built)
White cards on light grey, rounded corners, large photography and generous spacing, like a TV
graphics package. It is friendly on mobile but shows about 40% less on screen, which hurts the
Explorer and Ticker.

## Rules that apply to every direction
- Every text/background pair is at least 4.5:1 (3:1 for large text). The test is
  `tests/test_history_misc.py::test_contrast_meets_wcag_aa`.
- Colour is never the only signal: FDR cells show the number, status is a word, and compare lines
  also differ by dash.
- Change a token in `ui/theme.py`, then run `python scripts/sync_theme.py`.
