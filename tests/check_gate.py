"""Tests du code d'accès.  python -X utf8 tests/check_gate.py"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))
from analysis import gate as G  # noqa: E402

n = 0
def check(cond, msg):
    global n
    n += 1
    assert cond, msg

# configuration
check(G.configured_code({}) == "", "sans rien : vide")
check(G.configured_code({"AGENT_ACCESS_CODE": "  abc "}) == "abc", "env, espaces retirés")
check(G.configured_code({}, {"AGENT_ACCESS_CODE": "xyz"}) == "xyz", "secrets en repli")
check(G.configured_code({"AGENT_ACCESS_CODE": "env"}, {"AGENT_ACCESS_CODE": "sec"}) == "env", "env prioritaire")
check(G.configured_code({}, object()) == "", "secrets inutilisables : vide, sans exception")

# validité
check(G.is_valid("abc", "abc"), "bon code")
check(G.is_valid(" abc ", "abc"), "espaces autour tolérés")
check(not G.is_valid("abd", "abc"), "mauvais code")
check(not G.is_valid("", "abc"), "saisie vide")
check(not G.is_valid("", ""), "rien configuré, rien saisi : fermé")
check(not G.is_valid("x", ""), "rien configuré : fermé")
check(not G.is_valid("é", "abc"), "caractères non ASCII sans exception")

# essais
pauses = []
ok, t, msg = G.attempt("bad", "abc", 0, sleep=pauses.append)
check((ok, t) == (False, 1) and pauses == [G.DELAY_S] and msg, "code faux : essai compté, pause")
ok, t, msg = G.attempt("abc", "abc", 2, sleep=pauses.append)
check((ok, t, msg) == (True, 2, "") and len(pauses) == 1, "bon code : pas de pause")
ok, t, msg = G.attempt("abc", "abc", G.MAX_TRIES, sleep=pauses.append)
check(not ok and "Too many" in msg, "bloqué après trop d'essais, même avec le bon code")

print(f"OK : {n} vérifications")
