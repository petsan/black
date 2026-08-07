# Diff: `format-fstring-expressions`

- **Branch:** `format-fstring-expressions`
- **Commit:** `33c951e` — *Format expressions inside f-string replacement fields (preview)*
- **Parent:** `9fd9ea2` (current `main` head)
- **Stat:** 11 files changed, 340 insertions(+), 7 deletions(-)

```text
 CHANGES.md                                                              |  5 ++
 docs/the_black_code_style/future_style.md                               |  4 +
 src/black/__init__.py                                                   |  1 +
 src/black/linegen.py                                                    | 80 +++++++++++++++++-
 src/black/mode.py                                                       |  7 +-
 tests/data/cases/preview_fstring_containers.py                          | 80 +++++++++++++++++++
 tests/data/cases/preview_fstring_containers_edge_cases.py               | 90 +++++++++++++++++++++
 tests/data/cases/preview_fstring_containers_magic_trailing_comma.py     | 70 +++++++++++++++++
 tests/data/cases/preview_long_strings.py                                |  2 +-
 tests/data/cases/preview_long_strings__regression.py                    |  4 +-
 tests/data/miscellaneous/string_quotes.py                               |  4 +-
```

## Full diff

```diff
diff --git a/CHANGES.md b/CHANGES.md
index 50838bc..48ec29a 100644
--- a/CHANGES.md
+++ b/CHANGES.md
@@ -28,6 +28,11 @@
   files (#5021)
 - Fix blank lines being removed between a function and a decorated class in `.pyi` stub
   files (#5092)
+- Format expressions written inside f-string replacement fields (e.g. list, set, dict,
+  and tuple literals) using Black's normal spacing and trailing-comma rules. Multi-line
+  expansion (triggered by a magic trailing comma) is only emitted when the target
+  Python supports PEP 701, i.e. `--target-version=py312` or newer
+  (`format_fstring_expressions`)
 
 ### Configuration
 
diff --git a/docs/the_black_code_style/future_style.md b/docs/the_black_code_style/future_style.md
index dde904a..5c2c3ba 100644
--- a/docs/the_black_code_style/future_style.md
+++ b/docs/the_black_code_style/future_style.md
@@ -31,6 +31,10 @@ Currently, the following features are included in the preview style:
 - `pyi_blank_line_before_decorated_class`: In `.pyi` stub files, enforce a blank line
   before a decorated class definition when it follows a function definition.
   ([see below](labels/pyi-blank-line-before-decorated-class))
+- `format_fstring_expressions`: Apply standard Black formatting (commas, operator
+  spacing, magic trailing comma) to list, set, dict, and tuple literals — and to
+  other expressions — written inside f-string replacement fields. Multi-line
+  expansion is only emitted when the target Python supports PEP 701 (3.12+).
 
 (labels/wrap-comprehension-in)=
 
diff --git a/src/black/__init__.py b/src/black/__init__.py
index eb5d6e4..d806455 100644
--- a/src/black/__init__.py
+++ b/src/black/__init__.py
@@ -1281,6 +1281,7 @@ def _format_str_once(
             Feature.PARENTHESIZED_CONTEXT_MANAGERS,
             Feature.UNPARENTHESIZED_EXCEPT_TYPES,
             Feature.T_STRINGS,
+            Feature.PEP_701,
         }
         if supports_feature(versions, feature)
     }
diff --git a/src/black/linegen.py b/src/black/linegen.py
index 72f7366..0aaa882 100644
--- a/src/black/linegen.py
+++ b/src/black/linegen.py
@@ -581,7 +581,8 @@ def visit_fstring(self, node: Node) -> Iterator[Line]:
         if any(child.type == STANDALONE_COMMENT for child in node.children):
             yield from self.visit_default(node)
             return
-        # currently we don't want to format and split f-strings at all.
+        if Preview.format_fstring_expressions in self.mode:
+            self._format_fstring_replacement_fields(node)
         string_leaf = fstring_tstring_to_string(node)
         node.replace(string_leaf)
         if "\\" in string_leaf.value and any(
@@ -595,6 +596,53 @@ def visit_fstring(self, node: Node) -> Iterator[Line]:
             return
         yield from self.visit_STRING(string_leaf)
 
+    def _format_fstring_replacement_fields(self, node: Node) -> None:
+        # Walk every fstring_replacement_field in `node`, run format_str
+        # on each expression's source text with string_normalization
+        # disabled, and splice the formatted text back. The subsequent
+        # fstring_tstring_to_string collapse then picks up the formatted
+        # text via str(node).
+        from black import format_str
+
+        sub_mode = replace(self.mode, string_normalization=False)
+        pep_701_ok = Feature.PEP_701 in self.features
+        indent_depth = self.current_line.depth
+
+        for field in _iter_replacement_fields(node):
+            if field.parent is None:
+                continue
+            children = field.children
+            if len(children) < 3:
+                continue
+            if children[2].type == token.EQUAL:
+                continue
+            expr = children[1]
+            # A single Leaf is already in canonical form (no commas,
+            # operators, or trailing commas to normalize). Skipping
+            # also dodges a pre-existing bug where format_str with
+            # string_normalization=False mangles `'\''` into `'\' '`.
+            if isinstance(expr, Leaf):
+                continue
+            stripped = str(expr).strip()
+            if not stripped:
+                continue
+            try:
+                formatted = format_str(stripped, mode=sub_mode).rstrip("\n")
+            except Exception:
+                continue
+            if formatted == stripped:
+                continue
+            if "\n" in formatted:
+                # Newlines inside `{...}` are only legal under PEP 701.
+                # Without that target guarantee, skip rather than emit
+                # syntax the user's runtime can't parse.
+                if not pep_701_ok:
+                    continue
+                formatted = _reindent_fstring_replacement(formatted, indent_depth)
+            first_leaf = next(iter(expr.leaves()))
+            lead_ws = first_leaf.prefix
+            expr.replace(Leaf(token.NAME, formatted, prefix=lead_ws))
+
     def visit_tstring(self, node: Node) -> Iterator[Line]:
         # If the tstring was converted to a STANDALONE_COMMENT by
         # normalize_fmt_off, skip the conversion and just visit normally.
@@ -690,6 +738,36 @@ def __post_init__(self) -> None:
         self.visit_guard = partial(v, keywords=Ø, parens={"if"})
 
 
+def _iter_replacement_fields(node: LN) -> Iterator[Node]:
+    """Yield every fstring_replacement_field in pre-order under `node`.
+
+    Re-reads node.children at descent time, so splicing a yielded field's
+    expression with a synthetic Leaf during iteration is safe: the
+    iterator descends into the spliced-in subtree (a Leaf, no-op) rather
+    than the detached original.
+    """
+    if isinstance(node, Node):
+        if node.type == syms.fstring_replacement_field:
+            yield node
+        for child in list(node.children):
+            yield from _iter_replacement_fields(child)
+
+
+def _reindent_fstring_replacement(text: str, depth: int) -> str:
+    """Indent every line of `text` after the first by `depth` Black-indents.
+
+    format_str renders at depth 0; when an f-string lives inside a function
+    or any other nested scope, the splice has to be re-aligned so the
+    opening bracket sits on the original f-string's line and the inner
+    body / closing bracket land at the enclosing indent + one level.
+    """
+    if depth == 0 or "\n" not in text:
+        return text
+    indent = "    " * depth
+    head, _, tail = text.partition("\n")
+    return head + "\n" + "\n".join(indent + line for line in tail.split("\n"))
+
+
 # Remove when `simplify_power_operator_hugging` becomes stable.
 def _hugging_power_ops_line_to_string(
     line: Line,
diff --git a/src/black/mode.py b/src/black/mode.py
index 734b69e..ee3c14b 100644
--- a/src/black/mode.py
+++ b/src/black/mode.py
@@ -53,7 +53,7 @@ class Feature(Enum):
     DEBUG_F_STRINGS = 16
     PARENTHESIZED_CONTEXT_MANAGERS = 17
     TYPE_PARAMS = 18
-    # FSTRING_PARSING = 19  # unused
+    PEP_701 = 19
     TYPE_PARAM_DEFAULTS = 20
     UNPARENTHESIZED_EXCEPT_TYPES = 21
     T_STRINGS = 22
@@ -169,6 +169,7 @@ class Feature(Enum):
         Feature.EXCEPT_STAR,
         Feature.VARIADIC_GENERICS,
         Feature.TYPE_PARAMS,
+        Feature.PEP_701,
     },
     TargetVersion.PY313: {
         Feature.F_STRINGS,
@@ -189,6 +190,7 @@ class Feature(Enum):
         Feature.VARIADIC_GENERICS,
         Feature.TYPE_PARAMS,
         Feature.TYPE_PARAM_DEFAULTS,
+        Feature.PEP_701,
     },
     TargetVersion.PY314: {
         Feature.F_STRINGS,
@@ -211,6 +213,7 @@ class Feature(Enum):
         Feature.TYPE_PARAM_DEFAULTS,
         Feature.UNPARENTHESIZED_EXCEPT_TYPES,
         Feature.T_STRINGS,
+        Feature.PEP_701,
     },
     TargetVersion.PY315: {
         Feature.F_STRINGS,
@@ -235,6 +238,7 @@ class Feature(Enum):
         Feature.T_STRINGS,
         Feature.LAZY_IMPORTS,
         Feature.UNPACKING_IN_COMPREHENSIONS,
+        Feature.PEP_701,
     },
 }
 
@@ -259,6 +263,7 @@ class Preview(Enum):
     fix_if_guard_explosion_in_case_statement = auto()
     pyi_overload_group_blank_lines = auto()
     pyi_blank_line_before_decorated_class = auto()
+    format_fstring_expressions = auto()
 
 
 UNSTABLE_FEATURES: set[Preview] = {
diff --git a/tests/data/cases/preview_fstring_containers.py b/tests/data/cases/preview_fstring_containers.py
new file mode 100644
index 0000000..a16f9e9
--- /dev/null
+++ b/tests/data/cases/preview_fstring_containers.py
@@ -0,0 +1,80 @@
+# flags: --preview --minimum-version=3.12
+# Black should format list, tuple, set, and dict literals that appear inside
+# f-string replacement fields, applying the same whitespace and trailing-comma
+# rules it uses anywhere else in the expression grammar.
+
+# --- lists -----------------------------------------------------------------
+f"{[1,2,3]}"
+f"items: {[a , b ,c]}"
+f"len={len([x,y,z])} items={[x,y,z]}"
+
+# --- tuples ----------------------------------------------------------------
+f"{(1,2,3)}"
+f"{(1 ,)}"
+f"point: {(x ,y)}"
+
+# --- sets (note the disambiguating space after '{' that distinguishes a set
+# literal from a literal-brace escape — Black must preserve that space) -----
+f"{ {1,2,3} }"
+f"items: { {a,b ,c} }"
+
+# --- dicts -----------------------------------------------------------------
+f"{ {'a':1,'b':2} }"
+f"cfg: { {'host':host,'port' :port} }"
+
+# --- comprehensions inside the replacement field --------------------------
+f"{[x*2 for x in lst]}"
+f"{ {k:v for k,v in items} }"
+f"{ {x for  x in  data} }"
+
+# --- nested containers ----------------------------------------------------
+f"{ {'outer':[1,2,{'inner':3}]} }"
+f"rows: {[[1,2,3],[4,5,6]]}"
+
+# --- multiple replacement fields on the same f-string ---------------------
+f"got {[a,b]} expected {[c,d]} delta={ {'x':1,'y':2} }"
+
+# --- the disambiguating-space-preserving case from the existing fstring.py
+# fixture must still round-trip unchanged ---------------------------------
+f"space between opening braces: { {a for a in (1, 2, 3)}}"
+
+# output
+
+# Black should format list, tuple, set, and dict literals that appear inside
+# f-string replacement fields, applying the same whitespace and trailing-comma
+# rules it uses anywhere else in the expression grammar.
+
+# --- lists -----------------------------------------------------------------
+f"{[1, 2, 3]}"
+f"items: {[a, b, c]}"
+f"len={len([x, y, z])} items={[x, y, z]}"
+
+# --- tuples ----------------------------------------------------------------
+f"{(1, 2, 3)}"
+f"{(1,)}"
+f"point: {(x, y)}"
+
+# --- sets (note the disambiguating space after '{' that distinguishes a set
+# literal from a literal-brace escape — Black must preserve that space) -----
+f"{ {1, 2, 3} }"
+f"items: { {a, b, c} }"
+
+# --- dicts -----------------------------------------------------------------
+f"{ {'a': 1, 'b': 2} }"
+f"cfg: { {'host': host, 'port': port} }"
+
+# --- comprehensions inside the replacement field --------------------------
+f"{[x * 2 for x in lst]}"
+f"{ {k: v for k, v in items} }"
+f"{ {x for x in data} }"
+
+# --- nested containers ----------------------------------------------------
+f"{ {'outer': [1, 2, {'inner': 3}]} }"
+f"rows: {[[1, 2, 3], [4, 5, 6]]}"
+
+# --- multiple replacement fields on the same f-string ---------------------
+f"got {[a, b]} expected {[c, d]} delta={ {'x': 1, 'y': 2} }"
+
+# --- the disambiguating-space-preserving case from the existing fstring.py
+# fixture must still round-trip unchanged ---------------------------------
+f"space between opening braces: { {a for a in (1, 2, 3)}}"
diff --git a/tests/data/cases/preview_fstring_containers_edge_cases.py b/tests/data/cases/preview_fstring_containers_edge_cases.py
new file mode 100644
index 0000000..a750dda
--- /dev/null
+++ b/tests/data/cases/preview_fstring_containers_edge_cases.py
@@ -0,0 +1,90 @@
+# flags: --preview --minimum-version=3.12
+# Edge cases & regression guards for f-string container formatting.
+#
+# Every block under "MUST NOT CHANGE" is a regression test: existing Black
+# behavior that the new container-formatting feature must leave intact.
+
+# --- conversions: !r, !s, !a should be preserved verbatim ----------------
+f"{[1,2,3]!r}"
+f"{ {'a':1}!s}"
+f"{(x ,y)!a}"
+
+# --- format specs without nested replacement fields are opaque text ------
+f"{[1,2,3]:>20}"
+f"{ {'a':1}:^40}"
+
+# --- format spec WITH a nested replacement field: format the inner
+# replacement field's expression, leave literal format-spec text alone ----
+f"{x:>{ [a,b][i] }}"
+
+# --- nested f-strings with containers in the inner f-string --------------
+f"{f'{[1,2,3]}'}"
+f"outer={ {'k': f'{[a,b,c]}'} }"
+
+# === MUST NOT CHANGE ======================================================
+
+# --- debug =: whitespace around '=' is significant; do not touch ---------
+f"{ [1, 2, 3] = }"
+f"{    [a, b, c]    =    }"
+
+# --- literal braces are not replacement fields ---------------------------
+f"{{[1,2,3]}}"
+f"{{ 'not':'a dict' }}"
+
+# --- raw f-strings: contents are still parsed as expressions, but Black
+# is generally conservative with raw strings; container formatting should
+# still apply because the rawness only affects backslash handling --------
+rf"{[1,2,3]}"
+
+# --- empty containers stay as the user wrote them, modulo standard
+# Black rules (no spaces inside empty brackets) ---------------------------
+f"{[]}"
+f"{()}"
+f"{ {} }"
+f"{ set() }"
+
+# output
+
+# Edge cases & regression guards for f-string container formatting.
+#
+# Every block under "MUST NOT CHANGE" is a regression test: existing Black
+# behavior that the new container-formatting feature must leave intact.
+
+# --- conversions: !r, !s, !a should be preserved verbatim ----------------
+f"{[1, 2, 3]!r}"
+f"{ {'a': 1}!s}"
+f"{(x, y)!a}"
+
+# --- format specs without nested replacement fields are opaque text ------
+f"{[1, 2, 3]:>20}"
+f"{ {'a': 1}:^40}"
+
+# --- format spec WITH a nested replacement field: format the inner
+# replacement field's expression, leave literal format-spec text alone ----
+f"{x:>{ [a, b][i] }}"
+
+# --- nested f-strings with containers in the inner f-string --------------
+f"{f'{[1, 2, 3]}'}"
+f"outer={ {'k': f'{[a, b, c]}'} }"
+
+# === MUST NOT CHANGE ======================================================
+
+# --- debug =: whitespace around '=' is significant; do not touch ---------
+f"{ [1, 2, 3] = }"
+f"{    [a, b, c]    =    }"
+
+# --- literal braces are not replacement fields ---------------------------
+f"{{[1,2,3]}}"
+f"{{ 'not':'a dict' }}"
+
+# --- raw f-strings: contents are still parsed as expressions, but Black
+# is generally conservative with raw strings; container formatting should
+# still apply because the rawness only affects backslash handling --------
+rf"{[1, 2, 3]}"
+
+# --- empty containers stay as the user wrote them, modulo standard
+# Black rules (no spaces inside empty brackets) ---------------------------
+f"{[]}"
+f"{()}"
+f"{ {} }"
+f"{ set() }"
diff --git a/tests/data/cases/preview_fstring_containers_magic_trailing_comma.py b/tests/data/cases/preview_fstring_containers_magic_trailing_comma.py
new file mode 100644
index 0000000..4665487
--- /dev/null
+++ b/tests/data/cases/preview_fstring_containers_magic_trailing_comma.py
@@ -0,0 +1,70 @@
+# flags: --preview --target-version=py312 --minimum-version=3.12
+# A magic trailing comma inside a container literal that itself lives inside
+# an f-string replacement field must force the container to expand to
+# one-item-per-line. This produces a multi-line replacement field, which is
+# only syntactically valid under PEP 701 (Python 3.12+).
+#
+# The exact rendering (where the opening bracket sits, how the closing
+# bracket aligns, how the surrounding f-string text wraps) is the chief
+# implementation decision — see the docstring at the top of visit_fstring
+# for the convention used.
+
+# --- list with magic trailing comma ---------------------------------------
+f"{[1, 2, 3,]}"
+
+# --- dict with magic trailing comma ---------------------------------------
+f"{ {'a': 1, 'b': 2,} }"
+
+# --- set with magic trailing comma ----------------------------------------
+f"{ {1, 2, 3,} }"
+
+# --- tuple with magic trailing comma --------------------------------------
+f"{(1, 2, 3,)}"
+
+# --- nested: outer list with magic trailing comma, inner stays inline -----
+f"{[{'a': 1}, {'b': 2},]}"
+
+# output
+
+# A magic trailing comma inside a container literal that itself lives inside
+# an f-string replacement field must force the container to expand to
+# one-item-per-line. This produces a multi-line replacement field, which is
+# only syntactically valid under PEP 701 (Python 3.12+).
+#
+# The exact rendering (where the opening bracket sits, how the closing
+# bracket aligns, how the surrounding f-string text wraps) is the chief
+# implementation decision — see the docstring at the top of visit_fstring
+# for the convention used.
+
+# --- list with magic trailing comma ---------------------------------------
+f"{[
+    1,
+    2,
+    3,
+]}"
+
+# --- dict with magic trailing comma ---------------------------------------
+f"{ {
+    'a': 1,
+    'b': 2,
+} }"
+
+# --- set with magic trailing comma ----------------------------------------
+f"{ {
+    1,
+    2,
+    3,
+} }"
+
+# --- tuple with magic trailing comma --------------------------------------
+f"{(
+    1,
+    2,
+    3,
+)}"
+
+# --- nested: outer list with magic trailing comma, inner stays inline -----
+f"{[
+    {'a': 1},
+    {'b': 2},
+]}"
diff --git a/tests/data/cases/preview_long_strings.py b/tests/data/cases/preview_long_strings.py
index 177f866..c9fa26f 100644
--- a/tests/data/cases/preview_long_strings.py
+++ b/tests/data/cases/preview_long_strings.py
@@ -903,7 +903,7 @@ def foo():
 )
 
 log.info(
-    f'Skipping: {desc["db_id"]} {foo("bar",x=123)} {"foo" != "bar"} {(x := "abc=")}'
+    f'Skipping: {desc["db_id"]} {foo("bar", x=123)} {"foo" != "bar"} {(x := "abc=")}'
     f' {pos_share=} {desc["status"]} {desc["exposure_max"]}'
 )
 
diff --git a/tests/data/cases/preview_long_strings__regression.py b/tests/data/cases/preview_long_strings__regression.py
index 58fe320..f2d49ec 100644
--- a/tests/data/cases/preview_long_strings__regression.py
+++ b/tests/data/cases/preview_long_strings__regression.py
@@ -1089,7 +1089,7 @@ async def foo(self):
 
 
 temp_msg = (
-    f"{f'{humanize_number(pos)}.': <{pound_len+2}} "
+    f"{f'{humanize_number(pos)}.': <{pound_len + 2}} "
     f"{balance: <{bal_len + 5}} "
     f"<<{author.display_name}>>\n"
 )
@@ -1184,7 +1184,7 @@ async def foo(self):
 
 # It shouldn't matter if the string prefixes are capitalized.
 temp_msg = (
-    f"{F'{humanize_number(pos)}.': <{pound_len+2}} "
+    f"{F'{humanize_number(pos)}.': <{pound_len + 2}} "
     f"{balance: <{bal_len + 5}} "
     f"<<{author.display_name}>>\n"
 )
diff --git a/tests/data/miscellaneous/string_quotes.py b/tests/data/miscellaneous/string_quotes.py
index 6ec088a..86b9133 100644
--- a/tests/data/miscellaneous/string_quotes.py
+++ b/tests/data/miscellaneous/string_quotes.py
@@ -54,7 +54,7 @@
 
 # We must bail out if changing the quotes would introduce backslashes in f-string
 # expressions. xref: https://github.com/psf/black/issues/2348
-f"\"{b}\"{' ' * (long-len(b)+1)}: \"{sts}\",\n"
+f"\"{b}\"{' ' * (long - len(b) + 1)}: \"{sts}\",\n"
 f"\"{a}\"{'hello' * b}\"{c}\""
 
 # output
@@ -110,5 +110,5 @@
 
 # We must bail out if changing the quotes would introduce backslashes in f-string
 # expressions. xref: https://github.com/psf/black/issues/2348
-f"\"{b}\"{' ' * (long-len(b)+1)}: \"{sts}\",\n"
+f"\"{b}\"{' ' * (long - len(b) + 1)}: \"{sts}\",\n"
 f"\"{a}\"{'hello' * b}\"{c}\""
```
