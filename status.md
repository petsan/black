# Status: Format expressions inside f-string replacement fields

Single-session implementation report for the `format_fstring_expressions` preview-style feature.

## Outcome

Feature is complete, committed, and locally validated against real-world code.

- **Branch:** `format-fstring-expressions` (created from `9fd9ea2`, current upstream `main`)
- **Commit:** `33c951e` — 11 files, +340 / −7
- **Test suite:** 408 passing, 3 skipped (pre-existing), 0 failing
- **diff_shades (local):** 5 projects, 3 706 files, ~750k lines — 14 diffs (all correct), 0 failures

## Goal

Black previously passed the contents of f-string replacement fields (`{...}`) through as opaque text. Lists, sets, dicts, and other expressions inside `{...}` did not receive Black's normal operator/comma spacing or magic-trailing-comma treatment. The goal of this change is to apply Black's standard expression formatting inside `{...}` without breaking f-string syntax or runtime behavior, gated behind `--preview` until stabilized.

## Approach (high level)

A two-line pre-pass hook inside `visit_fstring` runs **before** the existing collapse-to-`STRING` path. The pre-pass walks every `fstring_replacement_field` in the tree, runs `black.format_str` on each expression's source text with `string_normalization=False`, and splices the formatted text back as a synthetic `Leaf` carrying the original leading whitespace. The existing collapse then picks up the formatted text automatically via `str(node)`.

Key design decisions:

- **Subformatter via `black.format_str` rather than inline `self.visit(expr)`.** Both work; `format_str` is stateless from the outer `LineGenerator`'s perspective and already handles trailing-comma stability via its existing two-pass logic. The inline approach would have entangled `self.current_line` state.
- **`string_normalization=False` in the sub-mode.** Preserves inner string quotes regardless of target, side-stepping the pre-PEP 701 "no quote reuse inside `{...}`" trap. As a side-effect, also dodges a pre-existing upstream bug where `format_str` with `string_normalization=False` corrupts the single-leaf input `'\''`.
- **Two-level gating.** Single-line normalization requires only `Preview.format_fstring_expressions` and is safe on every f-string-supporting Python. Multi-line splice (from a magic trailing comma) additionally requires `Feature.PEP_701` — meaning explicit `--target-version=py312` or newer, since newlines inside `{...}` are only legal under PEP 701.
- **Skip `Leaf`-typed expressions.** A bare leaf (a name, a number, a string literal) has no commas or operators to normalize, and skipping is what dodges the `'\''` bug above.
- **Skip debug `{x=}` fields.** Whitespace around `=` is observable in the runtime output, so we leave those fields verbatim.
- **Re-indent multi-line splice** by `current_line.depth × 4` so the body and closing bracket of an expanded container land at the enclosing scope's indent + 1, matching the convention `pep_701.py` already encodes.

## What changed, per file

| File | What changed | Lines |
| --- | --- | --- |
| `src/black/mode.py` | Replace stub `# FSTRING_PARSING = 19  # unused` with `Feature.PEP_701 = 19`. Add `Feature.PEP_701` to PY312, PY313, PY314, PY315 feature sets. Add `Preview.format_fstring_expressions` to the `Preview` enum. | +6 / −1 |
| `src/black/__init__.py` | Add `Feature.PEP_701` to the curated `line_generation_features` set in `_format_str_once`, so the flag reaches `LineGenerator.features`. | +1 |
| `src/black/linegen.py` | Insert the pre-pass hook in `visit_fstring`. Implement `_format_fstring_replacement_fields` (the per-field subformat + splice). Add module-level helpers `_iter_replacement_fields` (pre-order walker that's safe under live mutation) and `_reindent_fstring_replacement` (depth-aware reindent). | +79 / −1 |
| `docs/the_black_code_style/future_style.md` | New bullet under the preview-features label documenting the new flag (required by `tests/test_docs.py::test_feature_lists_are_up_to_date`). | +4 |
| `CHANGES.md` | New bullet under `## Unreleased` → `### Preview style`. PR number `(#NNNN)` intentionally omitted; standard convention is to backfill when the PR is opened. | +5 |
| `tests/data/cases/preview_fstring_containers.py` | **New fixture.** Happy path: list / tuple / set / dict / comprehension / nested containers, single-line output. Includes the disambiguating-space round-trip case from existing `fstring.py`. | +80 (new) |
| `tests/data/cases/preview_fstring_containers_edge_cases.py` | **New fixture.** Conversions (`!r/!s/!a`), format specs, nested f-strings, and a "MUST NOT CHANGE" regression block covering debug `=`, literal `{{`, raw f-strings, empty containers. | +90 (new) |
| `tests/data/cases/preview_fstring_containers_magic_trailing_comma.py` | **New fixture.** Multi-line expansion via magic trailing comma. Flag line includes `--target-version=py312` so PEP 701 is in features on both passes of the framework's two-pass autodetect-vs-explicit check. | +70 (new) |
| `tests/data/cases/preview_long_strings.py` | One pre-existing expected-output line updated: `foo("bar",x=123)` → `foo("bar", x=123)` inside an f-string. Legitimate consequence of the new feature; surrounding test intent (long-string wrapping) unaffected. | +1 / −1 |
| `tests/data/cases/preview_long_strings__regression.py` | Two pre-existing expected-output lines updated: `{pound_len+2}` → `{pound_len + 2}` inside f-strings. Same shape as above. | +2 / −2 |
| `tests/data/miscellaneous/string_quotes.py` | One pre-existing case updated in both input and expected (the test asserts source round-trips under `string_normalization=False`, so both halves had to change in lockstep): `(long-len(b)+1)` → `(long - len(b) + 1)`. Surrounding test intent (quote-bailout) preserved. | +2 / −2 |

## Verification

### Unit / fixture tests

```text
.venv/bin/python -m pytest tests/ --ignore=tests/test_blackd.py -q
408 passed, 3 skipped, 4 subtests passed in 78.05s
```

The 3 skips are pre-existing (not introduced by this change). `tests/test_blackd.py` is excluded because the `aiohttp` extra isn't installed in the local venv; it doesn't exercise any of the changed code paths.

### diff_shades (local, 5 projects)

Method: separate venv with editable install from a git worktree at clean `main` (the baseline), and the working tree (this branch). Both runs forced preview style and explicit `--target-version=py312` to ensure PEP_701 gating was exercisable.

| Project | Files | Diffs vs baseline | Failures |
| --- | --- | --- | --- |
| attrs | 24 | 0 | 0 |
| flake8-bugbear | 45 | 0 | 0 |
| hypothesis | 676 | **14 across 4 files** | 0 |
| pytest | 58 | 0 | 0 |
| django | 2 903 | 0 | 0 |
| **Total** | **3 706** | **14** | **0** |

All 14 hypothesis diffs are the feature working as designed — Black's operator spacing applied inside f-string interpolations. Representative examples:

```diff
- f"{math.fsum(times)/self.total_draw_time:>7.0%}"
+ f"{math.fsum(times) / self.total_draw_time:>7.0%}"

- f"{repr_len//1000} kB"
+ f"{repr_len // 1000} kB"

- f"{INVALID_THRESHOLD_BASE+1} of {INVALID_THRESHOLD_BASE+1}"
+ f"{INVALID_THRESHOLD_BASE + 1} of {INVALID_THRESHOLD_BASE + 1}"

- f"integers(0, {2**32-1})"
+ f"integers(0, {2**32 - 1})"
```

Zero AST-safety failures, zero crashes, zero unintended changes outside f-string interpolations.

Notable incidental observation: no multi-line splice (magic trailing comma) was triggered in the entire 3 706-file sample. Real-world code doesn't yet put `,` before `]` inside `{...}` because today's Black can't format it that way — there'd be no point. The new feature unlocks that style.

## What's left

### Required if shipping upstream

- **Backfill the PR number** in `CHANGES.md`. The current entry deliberately omits `(#NNNN)`; this is the standard convention for in-progress preview-style work.

### Out of scope, deliberately deferred

- **Inner-string quote normalization** (e.g. `'a'` → `"a"` inside dict keys when the outer f-string uses `"..."`). Sub-formatter sets `string_normalization=False`, so inner quotes are preserved. Promoting them is a separate behavior change; the existing `pep_701.py` fixtures explicitly preserve inner quotes, so this should be a follow-up PR.
- **Line-length-driven wrapping inside `{...}`.** Multi-line expansion is triggered *only* by an explicit magic trailing comma. Wrapping long but comma-less containers across lines inside an f-string is a much bigger style change.
- **`visit_tstring`** has identical structure and the same dead-code scaffolding as `visit_fstring`. Worth mirroring once this lands and stabilizes (separate PR).

### Latent upstream bugs encountered but not fixed here

- **`format_str("'\\''", mode=Mode(string_normalization=False))` returns `"'\\' '"`.** AST-equivalent (Python concatenates the resulting two adjacent literals back to `'`), but textually corrupted. We work around it by skipping `Leaf`-typed expressions in the pre-pass. The underlying bug is in Black's `string_normalization=False` path, independent of our feature.
- **`get_features_used` does not detect PEP 701-only syntax** (multi-line `{...}`, quote reuse inside `{...}`). As a result, `detect_target_versions(src)` for a file that uses PEP 701 syntax may still include pre-3.12 targets, making `supports_feature(target, Feature.PEP_701)` return False. We work around it in the test fixture by passing `--target-version=py312` explicitly. A broader fix would let users get the multi-line path with autodetect.

### Workspace housekeeping

- `progress.md` (session working notes) is still untracked. Up to you whether to keep, delete, or commit separately.
- `/tmp/ds-results/*.json` (6 small files) and `/tmp/_smoke.py` are left over from the diff_shades run.
- The git worktree at `/tmp/black-baseline` and the project clones in `/tmp/ds-work` were cleaned up at the end of the run.

## Files of record

- **`status.md`** (this file) — feature report.
- **`diff.md`** — full diff of the commit.
- **`progress.md`** — session working notes; not part of the deliverable.
