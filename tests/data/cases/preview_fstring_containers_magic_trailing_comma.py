# flags: --preview --target-version=py312 --minimum-version=3.12
# A magic trailing comma inside a container literal that itself lives inside
# an f-string replacement field must force the container to expand to
# one-item-per-line. This produces a multi-line replacement field, which is
# only syntactically valid under PEP 701 (Python 3.12+).
#
# The exact rendering (where the opening bracket sits, how the closing
# bracket aligns, how the surrounding f-string text wraps) is the chief
# implementation decision — see the docstring at the top of visit_fstring
# for the convention used.

# --- list with magic trailing comma ---------------------------------------
f"{[1, 2, 3,]}"

# --- dict with magic trailing comma ---------------------------------------
f"{ {'a': 1, 'b': 2,} }"

# --- set with magic trailing comma ----------------------------------------
f"{ {1, 2, 3,} }"

# --- tuple with magic trailing comma --------------------------------------
f"{(1, 2, 3,)}"

# --- nested: outer list with magic trailing comma, inner stays inline -----
f"{[{'a': 1}, {'b': 2},]}"

# output

# A magic trailing comma inside a container literal that itself lives inside
# an f-string replacement field must force the container to expand to
# one-item-per-line. This produces a multi-line replacement field, which is
# only syntactically valid under PEP 701 (Python 3.12+).
#
# The exact rendering (where the opening bracket sits, how the closing
# bracket aligns, how the surrounding f-string text wraps) is the chief
# implementation decision — see the docstring at the top of visit_fstring
# for the convention used.

# --- list with magic trailing comma ---------------------------------------
f"{[
    1,
    2,
    3,
]}"

# --- dict with magic trailing comma ---------------------------------------
f"{ {
    'a': 1,
    'b': 2,
} }"

# --- set with magic trailing comma ----------------------------------------
f"{ {
    1,
    2,
    3,
} }"

# --- tuple with magic trailing comma --------------------------------------
f"{(
    1,
    2,
    3,
)}"

# --- nested: outer list with magic trailing comma, inner stays inline -----
f"{[
    {'a': 1},
    {'b': 2},
]}"
