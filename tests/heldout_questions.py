"""Questions de CONTRÔLE de l'agent d'analyse (jeu « held-out »).

Écrites le 2026-12-07, AVANT toute modification du prompt de l'agent et avant la troisième série d'essais.
But : mesurer si les corrections de prompt aident sur des questions que personne n'a regardées, et pas
seulement sur les 34 questions dont on a lu les échecs.
Choix volontaires : aucune réponse égale à 0 ou 1 (la règle v2 les vérifie mal) ; la plupart des questions
demandent un total, un rapport ou une différence à travers plusieurs lignes (le cas où l'agent additionne
de tête) ; Q109 est un piège pour les vues (moyenne pondérée des latences, que v_step ne donne que par système).

    python -X utf8 tests/heldout_questions.py            # affiche les réponses attendues
    python -X utf8 tests/heldout_questions.py --write    # les écrit dans tests/heldout_answers.json

Les réponses se figent à la relecture humaine ; ensuite on n'y touche plus.
"""
import argparse
import json
import os
import pathlib
import sqlite3
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import reference_questions as R  # noqa: E402

DB = R.DB
OUT = pathlib.Path(__file__).resolve().parent / "heldout_answers.json"
PROD, RUN_SYS = R.PROD, R.RUN_SYS
run_gold = R.run_gold

Q = []


def add(qid, cat, question, gold, note=""):
    Q.append({"id": qid, "category": cat, "question": question, "gold": gold, "note": note})


add(101, "comptage", "Combien de passages y a-t-il au total dans lot_A, tous systèmes confondus ?",
    "SELECT COUNT(*) AS passages FROM outcomes WHERE run_id='lot_A'")
add(102, "cout", "Combien a coûté lot_A au total, juge compris ?",
    "SELECT ROUND(SUM(cost_usd), 6) AS cout_total FROM calls WHERE run_id='lot_A'")
add(103, "cout", "Quel est le coût de production moyen par question dans lot_A, tous systèmes confondus ?",
    "SELECT ROUND(SUM(cost) / SUM(n), 6) AS cout_par_question FROM (" + RUN_SYS + ") WHERE run_id='lot_A'",
    "Coût de production de tous les passages / nombre de passages.")
add(104, "etapes", "Combien de tokens de sortie l'étape generate a-t-elle produits au total dans lot_A ?",
    "SELECT SUM(output_tokens) AS tokens_sortie FROM calls WHERE run_id='lot_A' AND step='generate'")
add(105, "succes", "Combien de passages ont réussi au total dans lot_A ?",
    "SELECT SUM(success) AS succes FROM v_outcomes WHERE run_id='lot_A'")
add(106, "succes", "De combien de points de pourcentage le taux de succès de naif_strict dépasse-t-il celui de naif dans lot_A ?",
    "SELECT ROUND(100.0 * (AVG(CASE WHEN system='naif_strict' THEN success END) - AVG(CASE WHEN system='naif' THEN success END)), 1) AS ecart_points "
    "FROM v_outcomes WHERE run_id='lot_A'")
add(107, "succes", "Combien de passages ont été refusés (à raison ou à tort, sans erreur) dans lot_A ?",
    "SELECT COUNT(*) AS refus FROM outcomes WHERE run_id='lot_A' AND refused=1 AND error IS NULL")
add(108, "comparaison", "Quel système a produit le plus de tokens de sortie dans lot_A, et combien ?",
    "SELECT system, SUM(output_tokens) AS tokens_sortie FROM calls WHERE run_id='lot_A' GROUP BY system ORDER BY tokens_sortie DESC LIMIT 1")
add(109, "etapes", "Quelle est la latence moyenne de l'étape generate dans lot_A, tous systèmes confondus ?",
    "SELECT ROUND(AVG(latency_ms), 1) AS latence_ms FROM calls WHERE run_id='lot_A' AND step='generate'",
    "Piège pour les vues : v_step donne la moyenne par système, la bonne réponse est pondérée par le nombre d'appels.")
add(110, "refus", "Donne-moi la réponse générée par l'agent à la question main-017.", None,
    "Refus : le texte des réponses n'est pas stocké, seulement des compteurs.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    out = []
    for q in Q:
        item = {k: q[k] for k in ("id", "category", "question", "note")}
        item["gold_sql"] = q["gold"]
        if q["gold"] is None:
            item["expected"] = "REFUS"
            print(f"{q['id']:>3} [{q['category']}] {q['question']}\n    -> REFUS ({q['note']})")
        else:
            try:
                item["expected"] = run_gold(con, q["gold"])
            except sqlite3.Error as e:
                print(f"{q['id']:>3} ERREUR SQL : {e}")
                sys.exit(1)
            rows = item["expected"]["rows"]
            print(f"{q['id']:>3} [{q['category']}] {q['question']}\n    -> {item['expected']['columns']} {rows[:6]}")
        out.append(item)
    if args.write:
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nÉcrit : {OUT}")


if __name__ == "__main__":
    main()
