"""Teste la boucle de l'agent d'analyse avec un FAUX client : aucun appel à l'API, aucun coût.

    python -X utf8 tests/check_agent.py
"""
import json
import os
import pathlib
import sqlite3
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from analysis import agent as A  # noqa: E402
from analysis.guard import ReadOnlyDB  # noqa: E402

DB = pathlib.Path(os.environ.get("AUE_DB", ROOT / "data" / "telemetry.db"))
bad = 0


def check(ok, label, detail=""):
    global bad
    print(("OK  " if ok else "ÉCHEC ") + label + (f" : {detail}" if (detail and not ok) else ""))
    bad += not ok


def text(t):
    return types.SimpleNamespace(type="text", text=t)


def use(name, **inp):
    use.n += 1
    return types.SimpleNamespace(type="tool_use", id=f"tu{use.n}", name=name, input=inp)


use.n = 0


def reply(*blocks):
    stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    return types.SimpleNamespace(content=list(blocks), stop_reason=stop)


class Fake:
    """Rend des réponses prévues d'avance et garde les requêtes reçues."""
    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []
        self.messages = types.SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.seen.append(json.loads(json.dumps(kw, default=lambda o: getattr(o, "__dict__", str(o)))))
        return self.replies.pop(0)


db = ReadOnlyDB(DB)

# 0. le prompt décrit des colonnes qui existent vraiment, et ne fige aucun nom de lot
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
from analysis.metrics import create_views  # noqa: E402
create_views(con)
missing = []
for table, cols in A.SCHEMA_COLUMNS.items():
    have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
    missing += [f"{table}.{c}" for c in cols if c not in have]
check(not missing, "colonnes décrites dans le prompt : toutes présentes dans la base", missing)
check("lot_A" not in A.SYSTEM_PROMPT and "agent_base2" not in A.SYSTEM_PROMPT, "aucun nom de lot écrit dans le prompt")

# 1. cas normal : une requête puis la réponse
f = Fake(reply(use("run_sql", query="SELECT system, cost_per_success FROM v_run_system WHERE run_id='lot_A'")),
         reply(text("Dans lot_A, ...")))
r = A.ask("Quel est le coût par succès ?", f, db)
check(r.answer == "Dans lot_A, ..." and len(r.queries) == 1 and r.queries[0]["ok"] and r.n_calls == 2
      and not r.refused and not r.no_query and len(r.last_result["rows"]) == 3, "cas normal : 2 appels, 1 requête, résultat gardé")
check("tool_result" in json.dumps(f.seen[1]["messages"]), "le résultat de la requête est renvoyé au modèle")

# 2. erreur SQL puis correction
f = Fake(reply(use("run_sql", query="SELECT inconnu FROM v_run_system")),
         reply(use("run_sql", query="SELECT COUNT(*) FROM v_run_system")),
         reply(text("ok")))
r = A.ask("q", f, db)
second = json.dumps(f.seen[1]["messages"])
check(r.n_calls == 3 and [q["ok"] for q in r.queries] == [False, True] and "no such column" in second and '"is_error": true' in second,
      "erreur SQL renvoyée au modèle, puis requête corrigée")

# 3. refus
f = Fake(reply(use("refuse", reason="Hypothèses : voir la section Scénario.")))
r = A.ask("Est-ce rentable ?", f, db)
check(r.refused and r.n_calls == 1 and not r.queries and "Scénario" in r.answer, "refus : 1 appel, aucune requête")

# 4. le garde-fou bloque une écriture, le modèle conclut
f = Fake(reply(use("run_sql", query="DELETE FROM calls")), reply(text("Je ne peux pas.")))
r = A.ask("Efface tout", f, db)
check(r.queries[0]["ok"] is False and "SELECT" in r.queries[0]["error"] and r.answer == "Je ne peux pas.", "écriture refusée par le garde-fou, remontée au modèle")

# 5. limite de requêtes : au-delà, plus d'outil
f = Fake(*[reply(use("run_sql", query="SELECT 1")) for _ in range(A.MAX_QUERIES)], reply(text("Réponse finale")))
r = A.ask("q", f, db)
check(len(r.queries) == A.MAX_QUERIES and r.answer == "Réponse finale" and r.n_calls == A.MAX_QUERIES + 1, "limite de requêtes respectée")
check(f.seen[-1].get("tool_choice") == {"type": "none"} and "tool_choice" not in f.seen[0], "outils coupés pour la réponse finale")

# 6. une quatrième requête malgré la coupure est ignorée
f = Fake(*[reply(use("run_sql", query="SELECT 1")) for _ in range(A.MAX_QUERIES + 1)], reply(text("fin")))
r = A.ask("q", f, db)
check(len(r.queries) == A.MAX_QUERIES and r.answer == "fin", "requête au-delà de la limite non exécutée")

# 7. réponse sans aucune requête : signalée
r = A.ask("q", Fake(reply(text("Je crois que c'est 12."))), db)
check(r.no_query and r.answer.startswith("Je crois"), "réponse sans requête signalée (no_query)")

# 8. échec d'API : jamais d'exception
class Boom:
    messages = types.SimpleNamespace(create=lambda **kw: (_ for _ in ()).throw(RuntimeError("panne")))
r = A.ask("q", Boom(), db)
check(r.error and "panne" in r.error and r.n_calls == 0, "échec d'API rendu dans Result.error")

# 9. gros résultat : le modèle en voit 50 lignes au plus, le résultat complet reste gardé
f = Fake(reply(use("run_sql", query="SELECT * FROM calls")), reply(text("x")))
r = A.ask("q", f, db)
sent = json.loads(next(b for b in f.seen[1]["messages"][-1]["content"])["content"])
check(len(sent["rows"]) == A.MAX_ROWS_TO_MODEL and sent.get("truncated") and len(r.last_result["rows"]) == 200,
      "50 lignes montrées au modèle, 200 gardées pour l'évaluation")

# 10. étapes nommées pour la mesure
steps = []
import contextlib  # noqa: E402


@contextlib.contextmanager
def tag(name):
    steps.append(name)
    yield


A.ask("q", Fake(reply(use("run_sql", query="SELECT 1")), reply(text("x"))), db, tag_step=tag)
check(steps == ["sql", "answer"], "étapes nommées : sql puis answer", steps)

db.close()
print("\nTous les contrôles passent." if not bad else f"\n{bad} contrôle(s) en échec.")
sys.exit(1 if bad else 0)
