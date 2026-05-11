# flags: --preview --minimum-version=3.12
# Black should format list, tuple, set, and dict literals that appear inside
# f-string replacement fields, applying the same whitespace and trailing-comma
# rules it uses anywhere else in the expression grammar.

# --- lists -----------------------------------------------------------------
f"{[1,2,3]}"
f"items: {[a , b ,c]}"
f"len={len([x,y,z])} items={[x,y,z]}"

# --- tuples ----------------------------------------------------------------
f"{(1,2,3)}"
f"{(1 ,)}"
f"point: {(x ,y)}"

# --- sets (note the disambiguating space after '{' that distinguishes a set
# literal from a literal-brace escape — Black must preserve that space) -----
f"{ {1,2,3} }"
f"items: { {a,b ,c} }"

# --- dicts -----------------------------------------------------------------
f"{ {'a':1,'b':2} }"
f"cfg: { {'host':host,'port' :port} }"

# --- comprehensions inside the replacement field --------------------------
f"{[x*2 for x in lst]}"
f"{ {k:v for k,v in items} }"
f"{ {x for  x in  data} }"

# --- nested containers ----------------------------------------------------
f"{ {'outer':[1,2,{'inner':3}]} }"
f"rows: {[[1,2,3],[4,5,6]]}"

# --- multiple replacement fields on the same f-string ---------------------
f"got {[a,b]} expected {[c,d]} delta={ {'x':1,'y':2} }"

# --- the disambiguating-space-preserving case from the existing fstring.py
# fixture must still round-trip unchanged ---------------------------------
f"space between opening braces: { {a for a in (1, 2, 3)}}"

# output

# Black should format list, tuple, set, and dict literals that appear inside
# f-string replacement fields, applying the same whitespace and trailing-comma
# rules it uses anywhere else in the expression grammar.

# --- lists -----------------------------------------------------------------
f"{[1, 2, 3]}"
f"items: {[a, b, c]}"
f"len={len([x, y, z])} items={[x, y, z]}"

# --- tuples ----------------------------------------------------------------
f"{(1, 2, 3)}"
f"{(1,)}"
f"point: {(x, y)}"

# --- sets (note the disambiguating space after '{' that distinguishes a set
# literal from a literal-brace escape — Black must preserve that space) -----
f"{ {1, 2, 3} }"
f"items: { {a, b, c} }"

# --- dicts -----------------------------------------------------------------
f"{ {'a': 1, 'b': 2} }"
f"cfg: { {'host': host, 'port': port} }"

# --- comprehensions inside the replacement field --------------------------
f"{[x * 2 for x in lst]}"
f"{ {k: v for k, v in items} }"
f"{ {x for x in data} }"

# --- nested containers ----------------------------------------------------
f"{ {'outer': [1, 2, {'inner': 3}]} }"
f"rows: {[[1, 2, 3], [4, 5, 6]]}"

# --- multiple replacement fields on the same f-string ---------------------
f"got {[a, b]} expected {[c, d]} delta={ {'x': 1, 'y': 2} }"

# --- the disambiguating-space-preserving case from the existing fstring.py
# fixture must still round-trip unchanged ---------------------------------
f"space between opening braces: { {a for a in (1, 2, 3)}}"
