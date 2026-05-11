# flags: --preview --minimum-version=3.12
# Edge cases & regression guards for f-string container formatting.
#
# Every block under "MUST NOT CHANGE" is a regression test: existing Black
# behavior that the new container-formatting feature must leave intact.

# --- conversions: !r, !s, !a should be preserved verbatim ----------------
f"{[1,2,3]!r}"
f"{ {'a':1}!s}"
f"{(x ,y)!a}"

# --- format specs without nested replacement fields are opaque text ------
f"{[1,2,3]:>20}"
f"{ {'a':1}:^40}"

# --- format spec WITH a nested replacement field: format the inner
# replacement field's expression, leave literal format-spec text alone ----
f"{x:>{ [a,b][i] }}"

# --- nested f-strings with containers in the inner f-string --------------
f"{f'{[1,2,3]}'}"
f"outer={ {'k': f'{[a,b,c]}'} }"

# === MUST NOT CHANGE ======================================================

# --- debug =: whitespace around '=' is significant; do not touch ---------
f"{ [1, 2, 3] = }"
f"{    [a, b, c]    =    }"

# --- literal braces are not replacement fields ---------------------------
f"{{[1,2,3]}}"
f"{{ 'not':'a dict' }}"

# --- raw f-strings: contents are still parsed as expressions, but Black
# is generally conservative with raw strings; container formatting should
# still apply because the rawness only affects backslash handling --------
rf"{[1,2,3]}"

# --- empty containers stay as the user wrote them, modulo standard
# Black rules (no spaces inside empty brackets) ---------------------------
f"{[]}"
f"{()}"
f"{ {} }"
f"{ set() }"

# output

# Edge cases & regression guards for f-string container formatting.
#
# Every block under "MUST NOT CHANGE" is a regression test: existing Black
# behavior that the new container-formatting feature must leave intact.

# --- conversions: !r, !s, !a should be preserved verbatim ----------------
f"{[1, 2, 3]!r}"
f"{ {'a': 1}!s}"
f"{(x, y)!a}"

# --- format specs without nested replacement fields are opaque text ------
f"{[1, 2, 3]:>20}"
f"{ {'a': 1}:^40}"

# --- format spec WITH a nested replacement field: format the inner
# replacement field's expression, leave literal format-spec text alone ----
f"{x:>{ [a, b][i] }}"

# --- nested f-strings with containers in the inner f-string --------------
f"{f'{[1, 2, 3]}'}"
f"outer={ {'k': f'{[a, b, c]}'} }"

# === MUST NOT CHANGE ======================================================

# --- debug =: whitespace around '=' is significant; do not touch ---------
f"{ [1, 2, 3] = }"
f"{    [a, b, c]    =    }"

# --- literal braces are not replacement fields ---------------------------
f"{{[1,2,3]}}"
f"{{ 'not':'a dict' }}"

# --- raw f-strings: contents are still parsed as expressions, but Black
# is generally conservative with raw strings; container formatting should
# still apply because the rawness only affects backslash handling --------
rf"{[1, 2, 3]}"

# --- empty containers stay as the user wrote them, modulo standard
# Black rules (no spaces inside empty brackets) ---------------------------
f"{[]}"
f"{()}"
f"{ {} }"
f"{ set() }"
