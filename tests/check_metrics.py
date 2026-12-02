"""Vérifie que les vues de métriques redonnent les chiffres des requêtes de référence.

    python -X utf8 tests/check_metrics.py

Les valeurs attendues sont recalculées EN DIRECT par les requêtes « or » de
reference_questions.py (donc valables sur toute base), puis comparées au résultat des vues.
Lecture seule : la base est ouverte en mode ro.
"""
import pathlib
import sqlite3
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import reference_questions as ref  # noqa: E402
from analysis.metrics import create_views  # noqa: E402

con = sqlite3.connect(f"file:{ref.DB}?mode=ro", uri=True)
create_views(con)
GOLD = {q["id"]: q["gold"] for q in ref.Q if q["gold"]}
bad = 0


def close(a, b, tol=1e-6):
    if a is None or b is None:
        return a is b
    return abs(a - b) <= tol * max(1.0, abs(b))


def compare(qid, label, via_view_sql):
    """Compare lignes de la requête or (clé, valeur) à celles du résultat par vue."""
    global bad
    gold = [tuple(r) for r in con.execute(GOLD[qid]).fetchall()]
    view = [tuple(r) for r in con.execute(via_view_sql).fetchall()]
    if not view and all(v in (None, 0, 0.0) for g in gold for v in g):
        print(f"SKIP Q{qid} {label} : aucune donnée de ce type dans cette base")
        return
    ok = len(gold) == len(view) and all(
        g[:-1] == v[:-1] and close(g[-1], v[-1], 1e-4) for g, v in zip(gold, view))
    print(("OK  " if ok else "ÉCHEC ") + f"Q{qid} {label}")
    if not ok:
        bad += 1
        print("   or  :", gold[:4], "\n   vue :", view[:4])


compare(10, "coût par succès par système (lot_A)",
        "SELECT system, ROUND(cost_per_success, 6) FROM v_run_system WHERE run_id='lot_A' ORDER BY system")
compare(15, "taux de succès par système (lot_A)",
        "SELECT system, ROUND(success_rate, 4) FROM v_run_system WHERE run_id='lot_A' ORDER BY system")
compare(16, "refus à tort de l'agent (agent_base2)",
        "SELECT wrongful_refusals FROM v_run_system WHERE run_id='agent_base2' AND system='agent'")
compare(19, "part gaspillée par système (lot_A)",
        "SELECT system, ROUND(wasted_share, 4) FROM v_run_system WHERE run_id='lot_A' ORDER BY system")
compare(8, "coût de production par système (lot_A)",
        "SELECT system, ROUND(prod_cost, 6) FROM v_run_system WHERE run_id='lot_A' ORDER BY system")
compare(28, "coût par succès agent_base2 / agent_effort_low",
        "SELECT run_id, ROUND(cost_per_success, 6) FROM v_run_system WHERE system='agent' "
        "AND run_id IN ('agent_base2','agent_effort_low') ORDER BY run_id")
compare(29, "refus à tort agent_base2 / agent_grade300",
        "SELECT run_id, wrongful_refusals FROM v_run_system WHERE system='agent' "
        "AND run_id IN ('agent_base2','agent_grade300') ORDER BY run_id")
compare(1, "passages par système (lot_A)",
        "SELECT system, passes FROM v_run_system WHERE run_id='lot_A' ORDER BY system")
compare(9, "système le plus cher par passage (lot_A)",
        "SELECT system, ROUND(cost_per_question, 6) FROM v_run_system WHERE run_id='lot_A' ORDER BY cost_per_question DESC LIMIT 1")
compare(23, "part de raisonnement dans grade (agent_base2)",
        "SELECT ROUND(1.0 * thinking_tokens / output_tokens, 4) FROM v_step WHERE run_id='agent_base2' AND system='agent' AND step='grade'")
compare(27, "appels grade par passage (agent_base2)",
        "SELECT ROUND(1.0 * s.calls / r.passes, 4) FROM v_step s JOIN v_run_system r USING (run_id, system) "
        "WHERE s.run_id='agent_base2' AND s.system='agent' AND s.step='grade'")
compare(26, "latence moyenne par étape (agent_base2)",
        "SELECT step, avg_latency_ms FROM v_step WHERE run_id='agent_base2' AND system='agent' ORDER BY step")

# les vues sont temporaires : le fichier n'a pas été modifié
n_views = con.execute("SELECT COUNT(*) FROM main.sqlite_master WHERE type='view'").fetchone()[0]
print(f"OK  vues stockées dans le fichier : {n_views} (v_outcomes seule) ; les 3 vues de métriques sont temporaires"
      if n_views == 1 else f"ÉCHEC  {n_views} vues stockées dans le fichier")
bad += n_views != 1
print("\nTous les contrôles passent." if not bad else f"\n{bad} contrôle(s) en échec.")
sys.exit(1 if bad else 0)
