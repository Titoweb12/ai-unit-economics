"""Teste les règles de notation et l'évaluateur avec de FAUX clients : aucun appel à l'API, aucun coût.

    python -X utf8 tests/check_evaluate.py
"""
import contextlib
import io
import os
import pathlib
import sqlite3
import sys
import tempfile
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
from analysis import agent as A  # noqa: E402
from analysis import evaluate as E  # noqa: E402
from analysis.guard import ReadOnlyDB  # noqa: E402
from telemetry.store import connect  # noqa: E402
import reference_questions as ref  # noqa: E402

bad = 0


def check(ok, label, detail=""):
    global bad
    print(("OK  " if ok else "ÉCHEC ") + label + (f" : {detail}" if (detail and not ok) else ""))
    bad += not ok


# ---- 1. règles de comparaison
check(E.match([[0.5, "a"]], [["a", 0.5]]), "ordre des colonnes ignoré")
check(E.match([[0.5]], [["lot_A", 240, 0.5]]), "colonnes en plus acceptées")
check(E.match([[0.5]], [[0.504]]) and not E.match([[0.5]], [[0.52]]), "tolérance de 1 %")
check(E.match([[1], [2]], [[2], [1]]), "ordre des lignes libre")
check(not E.match([[1]], [[1], [2]]), "ligne en trop refusée (mode normal)")
check(not E.match([[1], [2]], [[1]]), "ligne manquante refusée")
check(E.match([["a", None]], [["a", None]]) and not E.match([["a", None]], [["a", 0]]), "NULL n'est pas zéro")
check(E.match([[3]], [[3], [9]], top=True) and not E.match([[3]], [[9], [3]], top=True), "mode « premiers » : l'ordre compte, lignes en plus permises")
check(not E.match([[1, 1]], [[1]]), "deux valeurs attendues ne se contentent pas d'une seule")
check(E.match([["x", "x"]], [["x", "x"]]) and not E.match([["x", "x"]], [["x", "y"]]), "texte comparé exactement")

# ---- 2. indicateur secondaire
check(E.text_check("Le coût est de 0,000922 $ pour l'agent.", [["agent", 0.000922]]) is True, "nombre à virgule décimale")
check(E.text_check("Le taux de succès est de 76 %.", [[0.7583]]) is True, "pourcentage pour une proportion")
check(E.text_check("Il y a 3 480 appels.", [[3480]]) is True and E.text_check("Il y a 3,480 calls.", [[3480]]) is True, "séparateurs de milliers")
check(E.text_check("Environ 0,92 $ pour 1 000 succès.", [[0.00092]]) is True, "coût pour 1 000")
check(E.text_check("Le coût est de 5 $.", [[0.00092]]) is False, "nombre faux détecté")
check(E.text_check("Rien.", [["a"]]) is None, "aucun nombre à chercher")

# ---- 3. pipeline complet avec un faux client « oracle » (donne la bonne requête)
DB = pathlib.Path(os.environ.get("AUE_DB", ROOT / "data" / "telemetry.db"))
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
reference = {}
for q in ref.Q:
    item = {k: q[k] for k in ("id", "category", "question")}
    item["expected"] = "REFUS" if q["gold"] is None else ref.run_gold(con, q["gold"])
    reference[q["id"]] = item
by_question = {it["question"]: it for it in reference.values()}


def blocks_text(t):
    return types.SimpleNamespace(type="text", text=t)


def tool(name, **inp):
    return types.SimpleNamespace(type="tool_use", id="t", name=name, input=inp)


def msg(*b):
    return types.SimpleNamespace(content=list(b), stop_reason="tool_use" if b[0].type == "tool_use" else "end_turn")


class Oracle:
    def __init__(self, mode="oracle"):
        self.mode = mode
        self.messages = types.SimpleNamespace(create=self.create)

    def create(self, **kw):
        question = kw["messages"][0]["content"]
        item = by_question[question]
        first = len(kw["messages"]) == 1
        if self.mode == "refuse_all":
            return msg(tool("refuse", reason="non"))
        if item["expected"] == "REFUS":
            return msg(tool("refuse", reason="Hors périmètre."))
        if self.mode == "wrong":
            return msg(tool("run_sql", query="SELECT 1")) if first else msg(blocks_text("Réponse : 42."))
        gold_sql = next(q["gold"] for q in ref.Q if q["id"] == item["id"])
        if first:
            return msg(tool("run_sql", query=gold_sql))
        rows = item["expected"]["rows"]
        return msg(blocks_text(" ; ".join(", ".join(str(v) for v in r) for r in rows) or "Rien."))


def evaluate(mode, variant="views", trials=2):
    tmp = pathlib.Path(tempfile.mkdtemp()) / "analysis.db"
    conn = connect(tmp)
    db = ReadOnlyDB(DB, A.allowed_tables(variant))
    run = f"t_{mode}_{variant}"
    E.run_evaluation(Oracle(mode), db, conn, reference, run, variant, trials, progress=lambda *_: None)
    db.close()
    return conn, run


conn, run = evaluate("oracle")
s = E.summarize(conn, run)
check(s["passes"] == 34 * 2 and s["correct"] == s["passes"], "oracle : 34 questions × 2 essais, tout juste", f"{s['correct']}/{s['passes']}")
check(s["text_checked"] > 0 and s["text_ok"] == s["text_checked"], "oracle : chiffres des phrases conformes", f"{s['text_ok']}/{s['text_checked']}")
check(s["no_query"] == 0 and s["failed_queries"] == 0 and s["errors"] == 0, "oracle : aucune requête refusée ni erreur")
n_before = conn.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0]
db = ReadOnlyDB(DB)
E.run_evaluation(Oracle(), db, conn, reference, run, "views", 2, progress=lambda *_: None)
db.close()
check(conn.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0] == n_before, "reprise : un lot terminé n'est pas refait")
check(conn.execute("SELECT COUNT(*) FROM answers").fetchone()[0] == n_before, "réponses et requêtes finales enregistrées")

conn2, run2 = evaluate("wrong")
s2 = E.summarize(conn2, run2)
lucky = sum(1 for it in reference.values() if it["expected"] != "REFUS" and it["expected"]["rows"] == [[1]])
check(s2["correct"] == 2 * (4 + lucky) and s2["no_query"] == 0,
      f"mauvaise requête : seuls les refus et les réponses égales à 1 sont justes ({lucky} question(s) dont la référence vaut 1)", s2["correct"])
conn3, run3 = evaluate("refuse_all", trials=1)
s3 = E.summarize(conn3, run3)
check(s3["correct"] == 4, "refus systématique : seulement les 4 questions à refuser sont justes", s3["correct"])

# ---- 4. variante « tables brutes » : toutes les requêtes de référence passent le garde-fou restreint
conn4, run4 = evaluate("oracle", "raw", trials=1)
s4 = E.summarize(conn4, run4)
check(s4["correct"] == s4["passes"] and s4["failed_queries"] == 0, "variante brute : les 30 requêtes de référence n'utilisent que calls/outcomes/v_outcomes",
      f"{s4['correct']}/{s4['passes']}, refusées {s4['failed_queries']}")
check("v_run_system" not in A.build_system_prompt("raw") and "v_run_system" in A.build_system_prompt("views"), "le prompt « brut » ne mentionne pas les vues de métriques")

# ---- 5. affichage
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    E.print_summary(s)
    E.print_summary(s3)
check("bonnes réponses" in buf.getvalue(), "affichage de la synthèse")

print("\nTous les contrôles passent." if not bad else f"\n{bad} contrôle(s) en échec.")
sys.exit(1 if bad else 0)
