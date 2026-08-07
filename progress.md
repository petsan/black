# Progress: format containers inside f-string interpolations

## Goal

Make Black format `list`, `set`, `dict`, and `tuple` literals (and comprehensions) written inside the `{...}` of an f-string, applying the same whitespace / trailing-comma / operator-spacing rules it uses elsewhere — without breaking f-string syntax or runtime behavior. Scope is Python 3.12+ (PEP 701), gated behind `--preview` until stabilized.

## Status

| Phase | State |
| --- | --- |
| Audit current f-string handling | done |
| Draft failing test fixtures | done |
| Sketch `visit_fstring` rewrite | done |
| Resolve open design questions | done |
| Step 1: add `Feature.PEP_701` and `Preview.format_fstring_expressions` | done |
| Step 2: wire pre-pass into `visit_fstring` (gated, no-op without flag) | done |
| Step 3: single-line subformatting via `format_str` | done |
| Step 4: multi-line splice + reindent for magic trailing comma | done |
| Add CHANGES.md entry | done (PR# pending) |
| Verify on real-world projects (`fuzz` / `diff_shades`) | done — local 5-project run, 0 failures, 14 correct diffs |

## Key locations (from the audit)

- `src/blib2to3/Grammar.txt:259-262` — f-string grammar:
  ```
  fstring: FSTRING_START fstring_middle* FSTRING_END
  fstring_middle: fstring_replacement_field | FSTRING_MIDDLE
  fstring_replacement_field: '{' (yield_expr | testlist_star_expr) ['='] [ "!" NAME ] [ ':' fstring_format_spec* ] '}'
  fstring_format_spec: FSTRING_MIDDLE | fstring_replacement_field
  ```
- `src/blib2to3/pgen2/token.py:70-76` — `FSTRING_START`, `FSTRING_MIDDLE`, `FSTRING_END`.
- `src/black/linegen.py:577-596` — current `visit_fstring`: collapses the whole node to a single `STRING` leaf via `fstring_tstring_to_string()` and forwards to `visit_STRING`. **This is the bottleneck that prevents container formatting.**
- `src/black/linegen.py:619-649` — commented-out scaffolding that begins the recursive approach; partial and dead.
- `src/black/nodes.py:813-823` — `is_fstring`, `fstring_tstring_to_string`.
- `src/black/strings.py:242-303` — `normalize_fstring_quotes`; operates on the list of `FSTRING_MIDDLE` leaves; we keep using this.
- `src/black/trans.py:1331-1391` — text-based `iter_fexpr_spans` / `_toggle_fexpr_quotes`; only used on the *collapsed* path, won't be reached once we recurse. Comment at line 1391 already flags that PEP 701 invalidates one of its core assumptions.
- `src/black/mode.py:249-269` — `Preview` enum + `UNSTABLE_FEATURES`. New preview member to be added: `format_fstring_expressions`.

## Test fixtures landed

All under `tests/data/cases/`, all gated `--preview --minimum-version=3.12`, all currently failing (as intended — they pin the desired behavior):

- `preview_fstring_containers.py` — happy path: list / tuple / set / dict / comprehension / nesting, single-line output.
- `preview_fstring_containers_magic_trailing_comma.py` — magic trailing comma forces multi-line expansion of the container; only valid syntactically because of PEP 701.
- `preview_fstring_containers_edge_cases.py` — conversions, format specs, nested f-strings, and a "MUST NOT CHANGE" regression block for debug `=`, literal `{{`, raw f-strings, empty containers.

Verification: `.venv/bin/python -m pytest tests/test_format.py -k preview_fstring_containers` collects 3 tests, all 3 fail with diffs that show exactly the un-formatted containers that the feature must format.

## Design sketch: `visit_fstring`

### Decisions baked in

1. **Don't collapse to a `STRING` leaf** when the feature is enabled — keep the `fstring` AST intact and walk it.
2. **Quote normalization** stays in `normalize_fstring_quotes(quote, middles, is_raw_fstring)`; we still call it, just additionally recurse into replacement fields.
3. **Expression recursion** goes through the standard visitor (`self.visit(expr)` → for atom/list/set/dict children, the existing visitors do the work — no new container-aware code needed).
4. **Preserve `{` / `}` boundary whitespace.** The disambiguating leading space in `f"{ {1, 2, 3} }"` lives in the `prefix` of the first leaf inside the replacement field; we must not strip it. Same for the prefix of the closing `}`.
5. **Don't touch debug `=` whitespace.** Whitespace around `=` is semantically significant (appears in runtime output). When the replacement field contains an `=` token, skip the format-spaces-around-operators rewrite for that field — emit the children verbatim.
6. **Format specs are mostly opaque.** A `fstring_format_spec` is a sequence of `FSTRING_MIDDLE` leaves and nested `fstring_replacement_field`s. Recurse into the nested replacement fields; leave the `FSTRING_MIDDLE` text alone.
7. **Gate the new path on:** `Preview.format_fstring_expressions in self.mode` **AND** `target ≥ 3.12`. For older targets, fall back to today's collapse-to-string path (so we never accidentally introduce a newline or a quote-reuse that won't parse on the target). The 3.12 gate is the same condition Black already uses elsewhere via `supports_feature(..., Feature.PEP_701)`.
8. **Raw f-strings** still get container formatting — rawness only affects backslash handling, not commas/spaces. `normalize_fstring_quotes` already takes `is_raw_fstring` and does the right thing.

### Skeleton

```python
def visit_fstring(self, node: Node) -> Iterator[Line]:
    # existing guard: fmt: off escape hatch — unchanged
    if any(child.type == STANDALONE_COMMENT for child in node.children):
        yield from self.visit_default(node)
        return

    if Preview.format_fstring_expressions in self.mode:
        # Format each replacement field's expression IN PLACE on the
        # source text before we collapse to a STRING leaf. We rewrite
        # the FSTRING_MIDDLE / FSTRING_START / FSTRING_END leaves'
        # `.value`s so the eventual collapse-to-STRING produces a
        # string that already contains formatted expressions.
        self._format_fstring_replacement_fields(node)

    # Existing collapse-to-STRING path. Now operates on a tree whose
    # replacement-field expressions have already been textually rewritten.
    string_leaf = fstring_tstring_to_string(node)
    node.replace(string_leaf)
    if "\\" in string_leaf.value and any(
        "\\" in str(child)
        for child in node.children
        if child.type == syms.fstring_replacement_field
    ):
        yield from self.visit_default(string_leaf)
        return
    yield from self.visit_STRING(string_leaf)


def _format_fstring_replacement_fields(self, node: Node) -> None:
    """Rewrite each fstring_replacement_field's expression in place.

    Strategy: text-level subformatting via black.format_str. This avoids
    entangling the outer LineGenerator's current_line state with the
    inner expression's leaves.
    """
    sub_mode = replace(
        self.mode,
        string_normalization=False,  # leave inner string quotes alone
        # line_length stays inherited; multi-line expansion is driven
        # only by magic_trailing_comma in v1 (see "Out of scope").
    )
    target = self.mode.target_versions or detect_target_versions(node)
    pep_701_ok = supports_feature(target, Feature.PEP_701)

    for field in _walk_replacement_fields(node):
        # children: '{' expr ['='] ['!' NAME] [':' format_spec ...] '}'
        children = field.children
        expr = children[1]

        # Skip debug `=` fields entirely — whitespace is observable.
        if any(isinstance(c, Leaf) and c.type == token.EQUAL
               for c in children[2:-1]):
            # ...but DO recurse into nested replacement fields inside
            # the format_spec part, since those aren't printed verbatim.
            _recurse_into_format_spec(children, sub_mode, pep_701_ok)
            continue

        # Preserve the disambiguating leading/trailing whitespace at
        # the { ... } boundary (e.g. `f"{ {1, 2, 3} }"`).
        first_leaf = next(expr.pre_order()) if isinstance(expr, Node) else expr
        lead_ws  = first_leaf.prefix
        trail_ws = children[2].prefix if len(children) > 2 else ""
        # (children[2] is whatever follows expr: '=', '!', ':', or '}')

        # Subformat the expression text.
        expr_source = str(expr).strip()
        formatted = format_str(expr_source, mode=sub_mode).rstrip("\n")

        # If the formatted text is multi-line, bail out when PEP 701
        # isn't supported by the target — otherwise we'd emit syntax
        # the user's runtime can't parse.
        if "\n" in formatted and not pep_701_ok:
            continue  # leave this field unformatted

        # Re-indent multi-line expansion to align with the enclosing
        # indent. (Details to nail down in implementation.)
        formatted = _reindent_for_fstring_context(formatted, node)

        # Splice: build a single Leaf carrying the new text and replace
        # the entire expression subtree with it. The downstream
        # collapse-to-STRING in visit_fstring picks up the new text via
        # str(node).
        replacement = Leaf(
            token.NAME, formatted, prefix=lead_ws,
        )
        expr.replace(replacement)
        # restore trailing prefix on the next sibling
        if len(children) > 2:
            children[2].prefix = trail_ws

        # Recurse into nested replacement fields inside any format_spec.
        _recurse_into_format_spec(children, sub_mode, pep_701_ok)
```

Key changes from the earlier sketch:

- No `self.visit(expr)` inside `visit_fstring`. The subformatter is `black.format_str`, called on the expression's source text. Result is text we splice back.
- No new `_legacy_collapse_fstring` helper — the new code runs *before* the existing collapse, mutating leaf values so the existing collapse picks up formatted text automatically. Single collapse path, no behavioral change for non-preview users.
- Gating is split: single-line formatting needs only the Preview flag; multi-line (newlines in the splice) additionally needs `Feature.PEP_701`. When `pep_701_ok` is False and the subformatter produced multi-line text, we leave that field alone.
- `string_normalization=False` in the sub-mode neutralizes the inner-quote problem.

Caveats called out for implementation:

- The `Leaf(token.NAME, ...)` splice is a hack — the resulting tree doesn't re-parse, but it doesn't need to; only `str(node)` matters for the collapse-to-STRING step downstream. Using `token.NAME` may be too cute; might prefer to keep the original expression nodes and instead just rewrite the prefixes/values of their leaves. Worth a quick prototype to pick.
- `_reindent_for_fstring_context` is undecided. The current indent depth lives on `self.current_line.depth`; need to translate that to a column count and prepend to each non-first line of the formatted multi-line block.
- Real test: format `f"{[1, 2, 3,]}"` end-to-end with target PY312, expect:
  ```
  f"{[
      1,
      2,
      3,
  ]}"
  ```
  with `[` immediately following `{` and `]` aligned with the enclosing line's column 0. Confirms `_reindent_for_fstring_context`'s contract.

### Resolved design questions

**Q1 — How do we actually format the expression inside `{...}`?**

Two viable mechanisms tested (`progress.md` decision-log experiments):

- *Option A (direct sub-tree visit)*: instantiate (or reuse) a `LineGenerator` and call `gen.visit(expr_subtree)`. **Empirically works**: `gen.current_line.leaves` ends up holding the formatted leaves and `str(gen.current_line)` renders e.g. `'[1, 2, 3]\n'`. But it pollutes the outer generator's `current_line` state, so the outer `visit_fstring` would have to checkpoint and restore — fragile.
- *Option B (subformatter via `black.format_str`)*: extract the expression's source text with `str(expr)`, call `black.format_str(expr_source, mode=sub_mode)`, splice the result back. **Tested working** for `[1,2,3]`, `{1,2,3}`, `{'a':1,'b':2}`, `[1,2,3,]` (multi-line via magic trailing comma), `{'a':1,'b':2,}`, `[x*2 for x in lst]`. Returns a string, no shared state with the outer generator.

**Decision: Option B.** `format_str` is the stable public API, already handles the second-pass-for-trailing-commas, and is stateless from the outer `LineGenerator`'s perspective. The `sub_mode` should derive from `self.mode` with `string_normalization=False` so we don't accidentally rewrite quotes of strings *inside* a replacement field (those are the inner-string-quote concern; see Q3a below).

The earlier sketch's `for _ in self.visit(expr): pass` is **abandoned**: `visit_*` methods aren't pure mutators; they accumulate leaves into `current_line`. Using them inline would entangle outer and inner state.

**Q2 — Gating policy when `--target-version` isn't passed.**

Black already infers target versions when none is passed: `__init__.py:1272-1276` falls back to `detect_target_versions(src_node)`, which returns the set of versions whose feature set is a superset of what the source actually uses. `supports_feature(versions, Feature.X)` then returns True only if **all** inferred versions support `Feature.X` — i.e. the minimum inferred version does.

Refined two-level gate:

- **Single-line container formatting** (no new syntax introduced; just normalizing spaces and commas inside an existing single-line `{...}`): gate **only** on `Preview.format_fstring_expressions`. Safe on every f-string-supporting Python.
- **Magic-trailing-comma multi-line expansion** (introduces a newline inside `{...}`; only legal under PEP 701): gate on `Preview.format_fstring_expressions` **AND** `supports_feature(target, Feature.PEP_701)`.

This requires **adding `Feature.PEP_701`** to `src/black/mode.py`'s `Feature` enum and listing it in `VERSION_TO_FEATURES` for `PY312` through `PY315`. There is currently no such flag (the slot `# FSTRING_PARSING = 19  # unused` is a stub) — adding it is a small, self-contained change that also benefits any future PEP 701-dependent formatting.

The sub-formatter always sets `string_normalization=False` so inner string quotes are preserved regardless of target, dodging the pre-PEP 701 "no quote reuse inside `{...}`" trap entirely.

**Q3 — Preview flag name.**

Surveyed neighbors in `Preview`: `wrap_long_dict_values_in_parens`, `simplify_power_operator_hugging`, `hug_parens_with_braces_and_square_brackets`, `wrap_comprehension_in`, `string_processing`, `fix_if_guard_explosion_in_case_statement`. Pattern is verb-led, descriptive of the style change, kept short-ish.

**Decision: `Preview.format_fstring_expressions`.**

Rationale: "expression" is the user-facing term (PEP 498 / PEP 701 docs both call it the "expression part" of the replacement field). "format" matches the action — Black's job. The mechanism (recurse into the replacement-field expression) trivially extends later to non-container expressions without a rename.

### Out-of-scope (deliberately deferred)

- **Q3a — Inner-string quote normalization** (e.g. `'a'` → `"a"` inside dict keys when outer is `"..."`). Today's `pep_701.py` fixtures explicitly preserve inner quotes; promoting them is a separate behavior change. The sub-formatter's `string_normalization=False` ensures we don't accidentally trigger it. Revisit as a follow-up PR.
- **Line-length-driven wrapping inside `{...}`.** Multi-line is triggered *only* by an explicit magic trailing comma in v1. Wrapping a long but comma-less container is bigger style territory.
- **`visit_tstring`.** Has the same shape and the same TODO scaffolding. Recommend mirroring `visit_fstring` after this lands and stabilizes (separate PR).

### Implementation order (revised)

1. Add `Feature.PEP_701` to `src/black/mode.py`, list it under `VERSION_TO_FEATURES[PY312]` through `PY315`.
2. Add `Preview.format_fstring_expressions` to `src/black/mode.py`.
3. Insert the `_format_fstring_replacement_fields` pre-pass into `visit_fstring`, behind the new Preview flag. Confirm non-preview behavior is byte-identical via the existing test suite.
4. Implement single-line container formatting end-to-end via the `format_str` subformatter with `string_normalization=False`. Confirm `preview_fstring_containers.py` and `preview_fstring_containers_edge_cases.py` go green.
5. Implement `_reindent_for_fstring_context` and the multi-line splice path, gated on `Feature.PEP_701`. Confirm `preview_fstring_containers_magic_trailing_comma.py` goes green.
6. Run the full test suite; expect zero changes outside the three new fixtures.
7. Add CHANGES.md entry under the unreleased preview section.
8. Run `diff_shades` against a sampling of large projects (psf/black publishes commands for this) to look for unintended diffs.

## Decision log

- *Choosing `Preview.format_fstring_expressions` over a narrower `format_fstring_containers` name*: the underlying mechanism (recurse into the replacement-field expression) trivially extends to non-container expressions later (operators, calls, comparisons) without a flag rename.
- *Two-level gating (Preview always, PEP_701 only for multi-line)*: avoids the entire class of "Black introduced a newline / quote-reuse the user's target can't parse" bugs while still applying safe single-line normalizations on older targets.
- *Subformatter via `format_str` instead of inline `self.visit(expr)`*: avoids entangling the outer `LineGenerator`'s `current_line` state with the inner expression's leaves; uses a stable public API that already handles trailing-comma stability.
- *Sub-mode sets `string_normalization=False`*: keeps inner string quotes untouched, matching the existing `pep_701.py` fixture expectations and side-stepping the pre-PEP 701 "no quote reuse" trap.

## Step 1 — implementation notes

Landed in `src/black/mode.py` and `docs/the_black_code_style/future_style.md`:

- Replaced the stub `# FSTRING_PARSING = 19  # unused` with `PEP_701 = 19` in the `Feature` enum (kept the same id slot, so we don't shift any enum values).
- Added `Feature.PEP_701` to `VERSION_TO_FEATURES` for `PY312`, `PY313`, `PY314`, `PY315`.
- Added `Preview.format_fstring_expressions = auto()` at the end of the `Preview` enum.
- Documented the new preview flag in `future_style.md` (required by `tests/test_docs.py::test_feature_lists_are_up_to_date`).

Verification:
- `tests/test_format.py`: 210 passing, 3 failing (only the three new container fixtures, with the exact same diff as before this step — confirms zero behavior change for non-preview users).
- Full non-blackd suite: 405 passing, 3 skipped (pre-existing), 3 failing (our fixtures).

Known follow-up: `get_features_used` in `src/black/__init__.py` does **not** currently detect PEP 701-only syntax (multi-line `{...}`, quote reuse) when scanning source. As a result, `detect_target_versions(src)` for a file that uses PEP 701 syntax may still include pre-3.12 targets — which would cause `supports_feature(target, Feature.PEP_701)` to return False even though the source clearly requires 3.12+. This is a latent issue for *anyone* relying on the new feature flag, not just us. Plan: address it as part of step 4 if it turns out to bite the magic-trailing-comma fixture (when the multi-line splice runs and we need to ask "is PEP 701 safe?"). For now, an explicit `--target-version=py312` or `--minimum-version=3.12` (the test flag) is sufficient.

## Step 2 — implementation notes

Landed in `src/black/linegen.py`:

- Added a pre-pass hook inside `visit_fstring`, between the `fmt: off` escape-hatch guard and the `fstring_tstring_to_string` collapse:
  ```python
  if Preview.format_fstring_expressions in self.mode:
      self._format_fstring_replacement_fields(node)
  ```
- Stubbed `_format_fstring_replacement_fields` as a no-op with a comment describing what step 3 will do.

Why a stub call first: it lets us land the structural change (gating, method skeleton, mutation point) and confirm zero behavior change against the full suite, before introducing the harder logic. Anything that breaks in step 3 will be unambiguously caused by step 3's implementation, not by the hook itself.

Verification: full non-blackd suite — 405 passing, 3 skipped, 3 failing. Numbers are identical to step 1, and the failing diff for each of the 3 fixtures is byte-identical to step 1. The pre-pass call is reached only when the Preview flag is on and is a no-op, so no path is mutated.

## Step 3 — implementation notes

Landed in `src/black/linegen.py`:

- `_format_fstring_replacement_fields` now does real work. Walks the tree pre-order via the new module-level `_iter_replacement_fields` helper, formats each replacement-field expression via `black.format_str` with `string_normalization=False`, and splices the formatted text back as a single synthetic `Leaf(token.NAME, ...)` carrying the original leading whitespace.
- Skips four cases: (a) detached fields (`field.parent is None`) — defensive belt-and-suspenders against tree mutation during iteration; (b) malformed fields with `<3` children; (c) debug `{x=}` fields — whitespace is observable; (d) `Leaf`-typed expressions — nothing to format, AND skipping dodges a pre-existing `format_str` bug where `string_normalization=False` mangles `'\''` into `'\' '` (the input is parsed as a single STRING leaf so this filter catches it).
- Multi-line output from `format_str` is currently dropped (`if "\n" in formatted: continue`). Step 4 lifts this.

Verification: 407 passing / 3 skipped / 1 failing. The one failure is the deferred-to-step-4 `preview_fstring_containers_magic_trailing_comma` fixture. The other two new fixtures (`preview_fstring_containers`, `preview_fstring_containers_edge_cases`) are now green.

Pre-existing fixtures reconciled (touched only the lines our feature legitimately reformats; intent of each surrounding test preserved):

- `tests/data/miscellaneous/string_quotes.py` — `(long-len(b)+1)` → `(long - len(b) + 1)` (the test asserts source round-trip under `string_normalization=False`, so the source line itself had to be updated, not just the expected).
- `tests/data/cases/preview_long_strings.py` — `foo("bar",x=123)` → `foo("bar", x=123)` (expected output only).
- `tests/data/cases/preview_long_strings__regression.py` — two occurrences of `{pound_len+2}` → `{pound_len + 2}` in the expected section.

Latent bug filed mentally (not fixed here): `format_str("'\\''", mode=Mode(string_normalization=False))` returns `"'\\' '"`. AST-equivalent but textually different. Worth a follow-up upstream issue; our pre-pass works around it.

## Step 4 — implementation notes

Landed in `src/black/__init__.py` and `src/black/linegen.py`:

- `Feature.PEP_701` added to the curated `line_generation_features` set in `_format_str_once`. This is how `Feature.PEP_701` reaches `LineGenerator.features` and becomes visible to `visit_fstring`. Without this, the pre-pass couldn't tell whether multi-line splice was safe.
- New helper `_reindent_fstring_replacement(text, depth)`: takes `format_str`'s depth-0 multi-line output and indents every line after the first by `depth` Black-indent units (4 spaces each). The opening bracket stays on its original line (concatenated immediately after `{`); the body lines and closing bracket are re-aligned to the enclosing scope. This is the contract the `pep_701.py` fixtures already encode for hand-written multi-line f-strings.
- Pre-pass gating updated: when `format_str` returns multi-line text, skip the field if `Feature.PEP_701 not in self.features`; otherwise reindent via the helper and splice. `indent_depth` is read from `self.current_line.depth` at the start of the pre-pass (one read per f-string is safe because the line's depth doesn't change while a single fstring node is being visited).

Smoke-tested at three nesting depths:

```
top-level: `]` at col 0  / items at col 4
depth 1:   `]` at col 4  / items at col 8
depth 2:   `]` at col 8  / items at col 12
```

Each level adds 4 spaces — matches the rule from existing `pep_701.py` fixtures.

Fixture adjustment: `preview_fstring_containers_magic_trailing_comma.py` flags changed from `--preview --minimum-version=3.12` to `--preview --target-version=py312 --minimum-version=3.12`. The reason: `--minimum-version` only sets `target_versions` on the framework's second pass, not the first. Our PEP 701 gate reads `self.features`, which derives from `target_versions`. Without an explicit `--target-version`, the first pass autodetects from source — but the source `f"{[1, 2, 3,]}"` parses on Python 3.6+, so autodetection wouldn't pick PY312 alone. Setting `--target-version=py312` explicitly resolves this. `--minimum-version=3.12` remains, gating the AST-equivalence check for older interpreters.

Verification: full non-blackd suite — **408 passing, 3 skipped, 0 failing**. All three new container fixtures green; no regressions.

## CHANGES.md note

Bullet landed in `CHANGES.md` under `## Unreleased` → `### Preview style`:

> Format expressions written inside f-string replacement fields (e.g. list, set, dict,
> and tuple literals) using Black's normal spacing and trailing-comma rules. Multi-line
> expansion (triggered by a magic trailing comma) is only emitted when the target
> Python supports PEP 701, i.e. `--target-version=py312` or newer
> (`format_fstring_expressions`)

The `(#NNNN)` PR-number suffix is **omitted**; the convention here is to add it when the PR is opened. Don't forget to backfill it before merging.

## diff_shades — local 5-project run

Method: `git worktree add /tmp/black-baseline HEAD` for the clean-main baseline, separate venv with editable install. Both runs forced preview style and explicit `--target-version=py312` so PEP_701 was guaranteed in the gating, ensuring the multi-line path was exercisable. Project clones cached in `/tmp/ds-work` so the second run reused them.

| Project | Files | Diffs (feature vs baseline) | Failures |
| --- | --- | --- | --- |
| attrs | 24 | 0 | 0 |
| flake8-bugbear | 45 | 0 | 0 |
| hypothesis | 676 | **14 (across 4 files)** | 0 |
| pytest | 58 | 0 | 0 |
| django | 2 903 | 0 | 0 |
| **Total** | **3 706 files (~750k lines)** | **14** | **0** |

The 14 hypothesis diffs are all the same shape: operator spacing inside f-string interpolations. Representative examples:

- `f"{math.fsum(times)/self.total_draw_time:>7.0%}"` → `f"{math.fsum(times) / self.total_draw_time:>7.0%}"`
- `f"{repr_len//1000}"` → `f"{repr_len // 1000}"`
- `f"{INVALID_THRESHOLD_BASE+1}"` → `f"{INVALID_THRESHOLD_BASE + 1}"`
- `f"integers(0, {2**32-1})"` → `f"integers(0, {2**32 - 1})"`

Each diff is the feature working correctly. Zero AST-safety failures, zero crashes, zero unintended whitespace changes elsewhere. No multi-line splice was triggered in this sample (none of those projects use magic trailing commas inside f-string `{...}` today — which is itself a useful baseline observation).

Result JSONs preserved at `/tmp/ds-results/{baseline,feature}{,2,3}.json` in case follow-up analysis is wanted. Baseline worktree and cached project clones cleaned up.

## Experimental notes

Run from repo root with `.venv/bin/python -c "..."` — captured 2026-05-11.

- `black.format_str("[1,2,3]")`               → `"[1, 2, 3]\n"`
- `black.format_str("{'a':1,'b':2}")`         → `'{"a": 1, "b": 2}\n'`  *(string norm ON by default — we'll turn it off in sub-mode)*
- `black.format_str("[1, 2, 3,]")`            → `"[\n    1,\n    2,\n    3,\n]\n"`  *(magic trailing comma → multi-line)*
- `black.format_str("[x*2 for x in lst]")`    → `"[x * 2 for x in lst]\n"`
- Direct `LineGenerator.visit(sub_tree)` on the parsed `[1,2,3]` node accumulates `[ 1 , 2 , 3 ]` leaves into `current_line`; `str(current_line)` renders `'[1, 2, 3]\n'`. Yields no `Line` objects (expression-only). Confirms the mechanism but pollutes outer state — rejected in favor of `format_str`.
