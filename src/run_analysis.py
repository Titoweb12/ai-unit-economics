"""Évalue l'agent d'analyse sur les 34 questions de référence (vrais appels à l'API).

    python -X utf8 src/run_analysis.py --variant views --trials 3            # lot analysis_views
    python -X utf8 src/run_analysis.py --variant raw --trials 3              # lot analysis_raw
    python -X utf8 src/run_analysis.py --ids 1,2,9 --trials 1 --run-id essai_a   # petit essai
    python -X utf8 src/run_analysis.py --report analysis_views               # relit un lot
    python -X utf8 src/run_analysis.py --compare analysis_views analysis_raw # hypothèses H1, H2

Lit data/telemetry.db en lecture seule. Écrit les appels et les verdicts dans data/analysis.db.
Un lot déjà commencé reprend où il s'était arrêté. Coût : environ 0,07 $ pour 34 questions × 3 essais.
Règles de notation et hypothèses : voir src/analysis/evaluate.py (fixées avant la première évaluation).
"""
import argparse
import os
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from analysis import evaluate as E  # noqa: E402
from analysis.ask import ANALYSIS_DB, TELEMETRY_DB, load_key  # noqa: E402
from analysis.agent import allowed_tables  # noqa: E402
from analysis.guard import ReadOnlyDB  # noqa: E402
from telemetry import variants  # noqa: E402
from telemetry.pricing import load_prices  # noqa: E402
from telemetry.store import connect  # noqa: E402
from telemetry.wrap import install, set_context, tag_step  # noqa: E402

REFERENCE = ROOT / "tests" / "reference_answers.json"
HELDOUT = ROOT / "tests" / "heldout_answers.json"


def stale_reference(reference, module="reference_questions"):
    """Recalcule la référence en direct : liste les questions dont la réponse figée a changé."""
    import importlib
    import sqlite3
    ref = importlib.import_module(module)
    con = sqlite3.connect(f"file:{TELEMETRY_DB}?mode=ro", uri=True)
    stale = []
    for q in ref.Q:
        if q["gold"] is None:
            continue
        live = ref.run_gold(con, q["gold"])
        if live["rows"] != reference[q["id"]]["expected"]["rows"]:
            stale.append(q["id"])
    return stale


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["views", "raw"], default="views")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--run-id")
    ap.add_argument("--ids", help="numéros de questions, séparés par des virgules (défaut : toutes)")
    ap.add_argument("--set", choices=["reference", "heldout"], default="reference",
                    help="jeu de questions : les 34 de référence ou les 10 de contrôle (heldout)")
    ap.add_argument("--effort", choices=["low", "medium", "high"])
    ap.add_argument("--report", metavar="RUN")
    ap.add_argument("--failures", metavar="RUN", help="affiche, pour chaque question ratée, la référence et ce que l'agent a obtenu")
    ap.add_argument("--qid", type=int, help="avec --failures : une seule question")
    ap.add_argument("--compare", nargs=2, metavar=("VUES", "BRUTES"))
    args = ap.parse_args()

    conn = connect(ANALYSIS_DB)
    E.ensure_tables(conn)
    if args.report:
        E.print_summary(E.summarize(conn, args.report))
        return
    if args.compare:
        E.compare(conn, *args.compare)
        return
    if args.failures:
        variant = (conn.execute("SELECT variant FROM verdicts WHERE run_id=? LIMIT 1", (args.failures,)).fetchone() or ["views"])[0]
        db = ReadOnlyDB(TELEMETRY_DB, allowed_tables(variant))
        E.explain_failures(conn, E.load_reference(HELDOUT if args.set == "heldout" else REFERENCE), db, args.failures, args.qid)
        db.close()
        return

    heldout = args.set == "heldout"
    reference = E.load_reference(HELDOUT if heldout else REFERENCE)
    stale = stale_reference(reference, "heldout_questions" if heldout else "reference_questions")
    if stale:
        mod = "heldout_questions" if heldout else "reference_questions"
        sys.exit(f"Corrigé périmé pour les questions {stale} : la base a changé depuis l'écriture du fichier de "
                 f"réponses. Relance : python -X utf8 tests/{mod}.py --write")
    ids = {int(i) for i in args.ids.split(",")} if args.ids else None
    run_id = args.run_id or f"analysis_{args.variant}"

    load_key()
    import anthropic
    if args.effort:
        variants.set_effort(["sql", "answer"], args.effort)
    holder = types.SimpleNamespace(claude=anthropic.Anthropic())
    install(holder, conn, load_prices())
    db = ReadOnlyDB(TELEMETRY_DB, allowed_tables(args.variant))
    E.run_evaluation(holder.claude, db, conn, reference, run_id, args.variant, args.trials, ids,
                     tag_step=tag_step, set_context=set_context)
    db.close()
    print()
    E.print_summary(E.summarize(conn, run_id))


if __name__ == "__main__":
    main()
