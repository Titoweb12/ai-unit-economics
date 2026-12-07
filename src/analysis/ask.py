"""Pose UNE question à l'agent d'analyse (vrai appel à l'API, mesuré dans data/analysis.db).

    python -X utf8 src/analysis/ask.py "Quel système coûte le plus par succès ?"
    python -X utf8 src/analysis/ask.py "..." --show              # affiche aussi les requêtes SQL
    python -X utf8 src/analysis/ask.py "..." --effort low        # effort de raisonnement réduit

Lit data/telemetry.db en lecture seule. Écrit seulement dans data/analysis.db (les appels de
l'agent d'analyse), jamais dans telemetry.db. Clé : variable ANTHROPIC_API_KEY, ou fichier .env
(à la racine de ce projet, sinon dans ../Aws-Agentic-Rag).
"""
import argparse
import os
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "src"))

from analysis import agent as A  # noqa: E402
from analysis.guard import ReadOnlyDB  # noqa: E402
from telemetry import variants  # noqa: E402
from telemetry.pricing import load_prices  # noqa: E402
from telemetry.store import connect  # noqa: E402
from telemetry.wrap import install, set_context, tag_step  # noqa: E402

TELEMETRY_DB = pathlib.Path(os.environ.get("AUE_DB", ROOT / "data" / "telemetry.db"))
ANALYSIS_DB = ROOT / "data" / "analysis.db"


def load_key():
    if os.environ.get("ANTHROPIC_API_KEY"):
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        sys.exit("ANTHROPIC_API_KEY absente et python-dotenv non installé : définis la variable d'environnement.")
    for env in (ROOT / ".env", ROOT.parent / "Aws-Agentic-Rag" / ".env"):
        if env.exists():
            load_dotenv(env)
            break
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Clé ANTHROPIC_API_KEY introuvable (ni variable d'environnement, ni .env).")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--run-id", default="ask", help="nom du lot dans analysis.db (défaut : ask)")
    ap.add_argument("--effort", choices=["low", "medium", "high"])
    ap.add_argument("--show", action="store_true", help="affiche les requêtes SQL et leurs résultats")
    args = ap.parse_args()

    load_key()
    import anthropic

    if args.effort:
        variants.set_effort(["sql", "answer"], args.effort)
    conn = connect(ANALYSIS_DB)                       # journal séparé de telemetry.db
    holder = types.SimpleNamespace(claude=anthropic.Anthropic())
    install(holder, conn, load_prices())              # enveloppe : chaque appel est enregistré
    set_context(run_id=args.run_id, system="analysis", question_id="adhoc", trial=1)

    db = ReadOnlyDB(TELEMETRY_DB)
    res = A.ask(args.question, holder.claude, db, tag_step=tag_step)
    db.close()

    if args.show:
        for i, q in enumerate(res.queries, 1):
            print(f"--- requête {i} ({'ok' if q['ok'] else 'refusée/erreur'})\n{q['sql']}")
            print(f"    {q['error'] if not q['ok'] else str(q['result']['rows'][:5])}")
    print(("REFUS : " if res.refused else "") + (res.answer or res.error or "(pas de réponse)"))
    if res.no_query:
        print("ATTENTION : réponse donnée sans aucune requête.")
    row = conn.execute("SELECT COUNT(*), SUM(input_tokens), SUM(output_tokens), SUM(cost_usd) FROM calls "
                       "WHERE run_id=? AND ts >= datetime('now','-1 minute')", (args.run_id,)).fetchone()
    print(f"\n{res.n_calls} appels, {res.n_calls and (row[1] or 0)} tokens d'entrée, {row[2] or 0} de sortie, "
          f"{(row[3] or 0):.6f} $ (enregistré dans data/analysis.db)")


if __name__ == "__main__":
    main()
