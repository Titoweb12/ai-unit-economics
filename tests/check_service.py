"""Teste les protections de la page web (analysis/service.py) avec de FAUX clients : aucun appel à l'API.

    python -X utf8 tests/check_service.py
"""
import os
import pathlib
import sys
import tempfile
import threading
import time
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from analysis import service as S  # noqa: E402
from telemetry.store import connect, log_call  # noqa: E402

bad = 0


def check(ok, label, detail=""):
    global bad
    print(("OK  " if ok else "ÉCHEC ") + label + (f" : {detail}" if (detail and not ok) else ""))
    bad += not ok


def text(t):
    return types.SimpleNamespace(type="text", text=t)


def tool(name, **inp):
    return types.SimpleNamespace(type="tool_use", id="t", name=name, input=inp)


def msg(*b, tin=1000, tout=200):
    return types.SimpleNamespace(content=list(b), stop_reason="end_turn",
                                 usage=types.SimpleNamespace(input_tokens=tin, output_tokens=tout))


class Fake:
    """Faux client : `script(kwargs, n)` rend la réponse du n-ième appel."""
    def __init__(self, script, delay=0.0):
        self.calls = 0
        self.script, self.delay = script, delay
        self.messages = types.SimpleNamespace(create=self.create)

    def create(self, **kw):
        self.calls += 1
        time.sleep(self.delay)
        return self.script(kw, self.calls)


def refuse_script(kw, n):
    return msg(tool("refuse", reason="Out of scope."))


def sql_script(kw, n):
    return msg(tool("run_sql", query="SELECT COUNT(*) AS n FROM v_pass")) if n == 1 else msg(text("There are some passes."))


def forbidden():
    raise AssertionError("l'API n'aurait pas dû être appelée")


def fresh():
    return pathlib.Path(tempfile.mkdtemp()) / "analysis.db"


# ---- 1. blocages sans appel à l'API
db = fresh()
r = S.ask_web("   ", 0, forbidden, db)
check(r.status == "empty" and not r.used_api, "question vide refusée sans appel")
r = S.ask_web("x" * (S.MAX_CHARS + 1), 0, forbidden, db)
check(r.status == "too_long" and str(S.MAX_CHARS) in r.text, "question trop longue refusée sans appel")
r = S.ask_web("How many?", S.SESSION_LIMIT, forbidden, db)
check(r.status == "session_limit", "limite par session atteinte : refusée sans appel")

# ---- 2. plafond de dollars (déjà dépensé aujourd'hui)
conn = connect(db)
log_call(conn, run_id=S.RUN_ID, system="analysis", question_id="old", trial=1, step="sql", provider="anthropic",
         model="m", input_tokens=1, output_tokens=1, cost_usd=S.DAILY_USD + 0.01)
conn.close()
r = S.ask_web("How many passes?", 0, forbidden, db)
check(r.status == "budget" and r.spent_today >= S.DAILY_USD, "plafond en dollars atteint : refusée sans appel")

# ---- 3. une dépense d'un autre lot ou d'un autre jour ne compte pas
db2 = fresh()
conn = connect(db2)
log_call(conn, run_id="evaluation", system="analysis", question_id="x", trial=1, step="sql", provider="anthropic",
         model="m", input_tokens=1, output_tokens=1, cost_usd=5.0)
log_call(conn, ts="2020-01-01T00:00:00+00:00", run_id=S.RUN_ID, system="analysis", question_id="y", trial=1, step="sql",
         provider="anthropic", model="m", input_tokens=1, output_tokens=1, cost_usd=5.0)
spent, n = S.usage_today(conn)
conn.close()
check(spent == 0 and n == 0, "seules les questions du site, d'aujourd'hui, comptent", f"{spent}, {n}")

# ---- 4. parcours normal : refus et réponse avec requête
fake = Fake(refuse_script)
r = S.ask_web("What will I save at 10,000 questions per month?", 0, lambda: fake, db2)
check(r.status == "refused" and r.text == "Out of scope." and fake.calls == 1, "refus de l'agent rendu comme un refus")
fake = Fake(sql_script)
r = S.ask_web("How many passes are there?", 0, lambda: fake, db2)
check(r.status == "ok" and len(r.queries) == 1 and r.queries[0]["ok"] and fake.calls == 2, "réponse avec une requête SQL lue en base")
check(r.cost > 0 and r.spent_today >= r.cost and r.questions_today == 2, "coût de la réponse et dépense du jour comptés",
      f"{r.cost}, {r.spent_today}, {r.questions_today}")

# ---- 5. plafond en nombre de questions
old = S.DAILY_QUESTIONS
S.DAILY_QUESTIONS = 2
r = S.ask_web("One more?", 0, forbidden, db2)
S.DAILY_QUESTIONS = old
check(r.status == "budget", "plafond en nombre de questions atteint")

# ---- 6. une erreur d'API ne révèle aucun détail
db3 = fresh()


def boom(kw, n):
    raise RuntimeError("secret sk-ant-api03-XXXX")


r = S.ask_web("How many?", 0, lambda: Fake(boom), db3)
check(r.status == "error" and "sk-ant" not in r.text and "RuntimeError" not in r.text, "erreur d'API : message neutre, sans clé ni détail")


def broken_factory():
    raise RuntimeError("no key")


r = S.ask_web("How many?", 0, broken_factory, db3)
check(r.status == "error", "client impossible à créer : erreur neutre, pas d'exception")

# ---- 7. questions en parallèle : une à la fois, contextes non mélangés
db4 = fresh()
replies = []


def worker(i):
    replies.append(S.ask_web(f"Question number {i}?", 0, lambda: Fake(refuse_script, delay=0.05), db4))


threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
t0 = time.time()
[t.start() for t in threads]
[t.join() for t in threads]
conn = connect(db4)
per_q = conn.execute("SELECT question_id, COUNT(*) FROM calls WHERE run_id=? GROUP BY question_id", (S.RUN_ID,)).fetchall()
conn.close()
check(len(per_q) == 4 and all(c == 1 for _, c in per_q) and all(r.status == "refused" for r in replies),
      "4 questions simultanées : 4 identifiants distincts, un appel chacun", str(per_q))
check(time.time() - t0 >= 0.2, "les questions sont traitées l'une après l'autre")

print("\nTous les contrôles passent." if not bad else f"\n{bad} contrôle(s) en échec.")
sys.exit(1 if bad else 0)
