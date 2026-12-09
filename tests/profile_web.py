"""Chronomètre chaque phase d'une question de la page web (UN vrai appel à l'API, environ 0,001 $).

    python -X utf8 tests/profile_web.py
    python -X utf8 tests/profile_web.py "Which system has the lowest cost per success in lot_A?"

Sert à voir où passe le temps quand la page est lente : imports, client, base, requête SQL, appels à l'API.
"""
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

T0 = time.perf_counter()


def lap(label, t):
    now = time.perf_counter()
    print(f"{now - t:7.2f} s  {label}")
    return now


QUESTION = sys.argv[1] if len(sys.argv) > 1 else "Which system has the lowest cost per success in lot_A?"

t = time.perf_counter()
from analysis import service as S  # noqa: E402
t = lap("import du service (agent, garde-fou, mesure)", t)

if not os.environ.get("ANTHROPIC_API_KEY"):
    from dotenv import load_dotenv
    for env in (ROOT / ".env", ROOT.parent / "Aws-Agentic-Rag" / ".env"):
        if env.exists():
            load_dotenv(env)
            break

import anthropic  # noqa: E402
t = lap("import de anthropic", t)
client = anthropic.Anthropic()
t = lap("création du client Anthropic", t)

from analysis.guard import ReadOnlyDB  # noqa: E402
from analysis import agent as A  # noqa: E402
db = ReadOnlyDB(S.TELEMETRY_DB, A.allowed_tables("views"))
t = lap("ouverture de la base + création des vues", t)
for sql in ("SELECT * FROM v_run_system", "SELECT * FROM v_pass", "SELECT * FROM v_step"):
    db.query(sql)
    t = lap(f"requête : {sql}", t)
db.close()

print("\n--- question complète par ask_web (comme la page), deux fois de suite ---")
for i in (1, 2):
    t = time.perf_counter()
    r = S.ask_web(QUESTION, 0)
    t = lap(f"ask_web essai {i} ({r.status}, {r.cost:.5f} $)", t)

conn = S.connect(S.ANALYSIS_DB)
print("\nappels de l'API enregistrés pour les 2 dernières questions (étape, latence en ms) :")
for row in conn.execute("SELECT step, latency_ms FROM calls WHERE run_id=? ORDER BY id DESC LIMIT 6", (S.RUN_ID,)):
    print("  ", row)
print(f"\ntotal du script : {time.perf_counter() - T0:.1f} s")
