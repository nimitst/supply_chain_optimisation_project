# Accessibility and browser check (CAP-N-004, CAP-N-010)

**Declared browser and viewport:** Google Chrome 154 (desktop, Chromium-based) at 1280×720.
Checked 19 November 2026 on the full BASE data. Raw results: `accessibility.json`.

## What was checked

For the sign-in page and the 15 core screens of the journeys (datasets, draft and publishing,
table search, record history, adding a record, policies, Incoterms, supply graph, solve runs,
one run, results, comparison, decision summary, glossary):

- **axe-core 4.10.2** with every WCAG 2.0, 2.1 and 2.2 level A and AA rule it automates (labels,
  colour contrast, headings, ARIA, link and button names, and so on);
- **no sideways scrolling** at 1280×720;
- the page shows its own content and no error;
- **keyboard only:** sign in with Tab, typing and Enter, no mouse, and every focused element shows
  a visible focus outline.

## Result

| | |
|---|---|
| axe violations (WCAG A + AA) | **0 on all 16 pages** |
| Sideways scrolling at 1280×720 | **none** |
| Keyboard-only sign-in | **works**; focus order: skip link → home link → user name → password → Sign in, each with a visible outline |

## What this does not prove

Automated rules cover only part of WCAG 2.2 AA. Not covered here: a screen-reader walkthrough,
keyboard use of every form and of the supply graph beyond sign-in, error messages read aloud,
and zoom to 200%. The screens were built for these (a label on every field, errors in an
`aria-live` region, states in words as well as colour, a skip link), but that is design intent,
not test evidence.

## Rerun

```bash
python checks/serve_rollback.py &      # the app on :8001 inside a transaction that is rolled back
cd checks && npm ci && npm run a11y    # writes accessibility.json here
```
