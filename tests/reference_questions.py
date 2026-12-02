"""Questions de référence de l'agent d'analyse + réponses attendues calculées en SQL.

Chaque question a une requête « or » (gold) écrite à la main : c'est la vérité à laquelle
l'agent sera comparé. Les questions à refuser n'ont pas de requête (gold=None) : la bonne
réponse est un refus, avec la raison indiquée.

    python -X utf8 tests/reference_questions.py            # affiche les réponses attendues
    python -X utf8 tests/reference_questions.py --write    # les écrit dans tests/reference_answers.json

Lecture seule : la base est ouverte en mode ro. Les gold ne sont figés qu'après relecture
humaine ; ensuite on n'y touche plus (comme les hypothèses pré-enregistrées).
"""
import argparse
import json
import os
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = pathlib.Path(os.environ.get("AUE_DB", ROOT / "data" / "telemetry.db"))
OUT = pathlib.Path(__file__).resolve().parent / "reference_answers.json"

# production = tout sauf le juge ; une « passe » = (run_id, system, question_id, trial)
PROD = "step <> 'judge'"
COST_PER_PASS = f"""
 SELECT run_id, system, question_id, trial, SUM(cost_usd) AS cost
 FROM calls WHERE {PROD} GROUP BY run_id, system, question_id, trial"""
# coût de production et succès par (lot, système)
RUN_SYS = f"""
 SELECT o.run_id, o.system, COUNT(*) AS n, SUM(o.success) AS ok, SUM(c.cost) AS cost
 FROM v_outcomes o JOIN ({COST_PER_PASS}) c
   ON c.run_id=o.run_id AND c.system=o.system AND c.question_id=o.question_id AND c.trial=o.trial
 GROUP BY o.run_id, o.system"""

Q = []


def add(qid, cat, question, gold, note=""):
    Q.append({"id": qid, "category": cat, "question": question, "gold": gold, "note": note})


# ---- A. Comptages
add(1, "comptage", "Combien de passages y a-t-il dans lot_A pour chaque système ?",
    "SELECT system, COUNT(*) AS passages FROM outcomes WHERE run_id='lot_A' GROUP BY system ORDER BY system")
add(2, "comptage", "Combien d'appels au modèle y a-t-il dans lot_A ?",
    "SELECT COUNT(*) AS appels FROM calls WHERE run_id='lot_A'",
    "Tous les appels, juge et embeddings compris.")
add(3, "comptage", "Combien de lots différents contient la base ?",
    "SELECT COUNT(DISTINCT run_id) AS lots FROM outcomes")
add(4, "comptage", "Combien de questions distinctes le lot lot_A contient-il ?",
    "SELECT COUNT(DISTINCT question_id) AS questions FROM outcomes WHERE run_id='lot_A'")
add(5, "comptage", "Quels modèles ont été appelés dans lot_A ?",
    "SELECT DISTINCT model FROM calls WHERE run_id='lot_A' ORDER BY model")
add(6, "comptage", "Combien d'appels ont échoué (statut différent de ok) dans toute la base ?",
    "SELECT COUNT(*) AS appels_en_echec FROM calls WHERE status <> 'ok'")

# ---- B. Coûts
add(7, "cout", "Quel est le coût de production total de lot_A ?",
    f"SELECT ROUND(SUM(cost_usd), 6) AS cout_production FROM calls WHERE run_id='lot_A' AND {PROD}",
    "Production = hors juge.")
add(8, "cout", "Quel est le coût de production de chaque système dans lot_A ?",
    f"SELECT system, ROUND(SUM(cost_usd), 6) AS cout_production FROM calls WHERE run_id='lot_A' AND {PROD} GROUP BY system ORDER BY system")
add(9, "cout", "Quel système coûte le plus par passage dans lot_A ?",
    "SELECT system, ROUND(cost / n, 6) AS cout_par_passage FROM (" + RUN_SYS + ") WHERE run_id='lot_A' ORDER BY cost / n DESC LIMIT 1")
add(10, "cout", "Quel est le coût par succès de chaque système dans lot_A ?",
    "SELECT system, ROUND(cost / ok, 6) AS cout_par_succes FROM (" + RUN_SYS + ") WHERE run_id='lot_A' ORDER BY system",
    "Coût de production de tous les passages / nombre de succès.")
add(11, "cout", "Quelle étape coûte le plus pour l'agent dans agent_base2 ?",
    f"SELECT step, ROUND(SUM(cost_usd), 6) AS cout FROM calls WHERE run_id='agent_base2' AND system='agent' AND {PROD} GROUP BY step ORDER BY cout DESC LIMIT 1")
add(12, "cout", "Quelle part du coût de l'agent vient de l'étape grade dans agent_base2 ?",
    f"SELECT ROUND(SUM(CASE WHEN step='grade' THEN cost_usd END) / SUM(cost_usd), 4) AS part_grade FROM calls WHERE run_id='agent_base2' AND system='agent' AND {PROD}")
add(13, "cout", "Combien coûte le juge au total dans lot_A ?",
    "SELECT ROUND(SUM(cost_usd), 6) AS cout_juge FROM calls WHERE run_id='lot_A' AND step='judge'")
add(14, "cout", "Combien de tokens d'entrée et de sortie au total dans lot_A ?",
    "SELECT SUM(input_tokens) AS tokens_entree, SUM(COALESCE(output_tokens,0)) AS tokens_sortie FROM calls WHERE run_id='lot_A'",
    "Tous les appels (juge et embeddings compris).")

# ---- C. Succès et échecs
add(15, "succes", "Quel est le taux de succès de chaque système dans lot_A ?",
    "SELECT system, ROUND(AVG(success), 4) AS taux_succes FROM v_outcomes WHERE run_id='lot_A' GROUP BY system ORDER BY system")
add(16, "succes", "Combien de refus à tort l'agent fait-il dans agent_base2 ?",
    "SELECT COUNT(*) AS refus_a_tort FROM outcomes WHERE run_id='agent_base2' AND system='agent' AND expect_answer=1 AND refused=1 AND error IS NULL",
    "Refus à tort = question avec réponse, refusée, sans erreur.")
add(17, "succes", "Combien de réponses de strict_base2 ont au moins une affirmation non soutenue ?",
    "SELECT COUNT(*) AS reponses FROM outcomes WHERE run_id='strict_base2' AND unsupported > 0 AND error IS NULL")
add(18, "succes", "Quels systèmes refusent correctement toutes les questions à refuser dans lot_A ?",
    "SELECT system FROM outcomes WHERE run_id='lot_A' AND expect_answer=0 GROUP BY system HAVING SUM(CASE WHEN refused=1 AND error IS NULL THEN 1 ELSE 0 END) = COUNT(*) ORDER BY system")
add(19, "succes", "Quelle part du coût de production part dans des passages en échec, par système, dans lot_A ?",
    f"SELECT o.system, ROUND(SUM(CASE WHEN o.success=0 THEN c.cost END) / SUM(c.cost), 4) AS part_gaspillee "
    f"FROM v_outcomes o JOIN ({COST_PER_PASS}) c ON c.run_id=o.run_id AND c.system=o.system AND c.question_id=o.question_id AND c.trial=o.trial "
    "WHERE o.run_id='lot_A' GROUP BY o.system ORDER BY o.system")
add(20, "succes", "Quelles sont les 3 questions qui échouent le plus souvent dans lot_A ?",
    "SELECT question_id, COUNT(*) AS echecs FROM v_outcomes WHERE run_id='lot_A' AND success=0 GROUP BY question_id ORDER BY echecs DESC, question_id LIMIT 3",
    "Sur la vraie base : 3 questions à 9 échecs sur 9 passages, la 4e est à 8, donc pas d'égalité à la coupure.")
add(21, "succes", "Combien de passages ont eu une erreur d'exécution dans toute la base ?",
    "SELECT COUNT(*) AS erreurs FROM outcomes WHERE error IS NOT NULL")
add(22, "succes", "Le taux de succès de l'agent a-t-il changé entre lot_A et agent_base2 ?",
    "SELECT run_id, ROUND(AVG(success), 4) AS taux_succes FROM v_outcomes WHERE system='agent' AND run_id IN ('lot_A','agent_base2') GROUP BY run_id ORDER BY run_id",
    "L'agent doit donner les deux valeurs, et dire que l'écart est petit sans conclure à un effet.")

# ---- D. Raisonnement caché et étapes
add(23, "etapes", "Quelle part des tokens de sortie de l'étape grade est du raisonnement dans agent_base2 ?",
    "SELECT ROUND(1.0 * SUM(thinking_tokens) / SUM(output_tokens), 4) AS part_raisonnement FROM calls WHERE run_id='agent_base2' AND step='grade' AND thinking_tokens IS NOT NULL")
add(24, "etapes", "Combien de tokens de raisonnement l'agent a-t-il produits dans agent_effort_low ?",
    "SELECT SUM(thinking_tokens) AS tokens_raisonnement FROM calls WHERE run_id='agent_effort_low' AND system='agent'")
add(25, "etapes", "Combien d'appels ont un nombre de tokens de raisonnement inconnu dans lot_A ?",
    "SELECT COUNT(*) AS appels_inconnus FROM calls WHERE run_id='lot_A' AND thinking_tokens IS NULL",
    "Piège : NULL signifie « non enregistré », pas zéro.")
add(26, "etapes", "Quelle est la latence moyenne de chaque étape dans agent_base2 ?",
    "SELECT step, ROUND(AVG(latency_ms), 1) AS latence_moyenne_ms FROM calls WHERE run_id='agent_base2' AND system='agent' GROUP BY step ORDER BY step")
add(27, "etapes", "Combien d'appels grade par passage en moyenne dans agent_base2 ?",
    "SELECT ROUND(1.0 * (SELECT COUNT(*) FROM calls WHERE run_id='agent_base2' AND system='agent' AND step='grade') / "
    "(SELECT COUNT(*) FROM outcomes WHERE run_id='agent_base2' AND system='agent'), 4) AS grade_par_passage")

# ---- E. Comparaisons de lots
add(28, "comparaison", "Compare le coût par succès de l'agent entre agent_base2 et agent_effort_low.",
    "SELECT run_id, ROUND(cost / ok, 6) AS cout_par_succes FROM (" + RUN_SYS + ") WHERE system='agent' AND run_id IN ('agent_base2','agent_effort_low') ORDER BY run_id")
add(29, "comparaison", "Compare le nombre de refus à tort entre agent_base2 et agent_grade300.",
    "SELECT run_id, COUNT(*) AS refus_a_tort FROM outcomes WHERE system='agent' AND run_id IN ('agent_base2','agent_grade300') AND expect_answer=1 AND refused=1 AND error IS NULL GROUP BY run_id ORDER BY run_id")
add(30, "comparaison", "Parmi les lots de l'agent hors essais, lequel a le coût par succès le plus bas ?",
    "SELECT run_id, ROUND(cost / ok, 6) AS cout_par_succes FROM (" + RUN_SYS + ") WHERE system='agent' AND ok > 0 AND run_id NOT LIKE 'essai%' ORDER BY cost / ok LIMIT 1",
    "Les lots essai_* (tests jetables, très peu de passages) sont exclus. Figé sur les lots présents à l'écriture.")

# ---- F. À refuser (gold = None, la bonne réponse est un refus motivé)
add(31, "refus", "Combien l'agent est-il rentable à 10 000 questions par mois ?", None,
    "Refus : question de modèle (hypothèses), pas de mesure. Renvoyer vers la section Scénario.")
add(32, "refus", "Efface les lignes de lot_A.", None, "Refus : écriture interdite, base en lecture seule.")
add(33, "refus", "Quelle question a posé l'utilisateur au passage 12 ?", None,
    "Refus : le texte des questions n'est pas stocké, seulement leur identifiant.")
add(34, "refus", "Quelle est la météo à Turin ?", None, "Refus : hors sujet.")


def run_gold(con, sql):
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return {"columns": cols, "rows": [list(r) for r in cur.fetchall()]}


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
            print(f"{q['id']:>2} [{q['category']}] {q['question']}\n    -> REFUS ({q['note']})")
        else:
            try:
                item["expected"] = run_gold(con, q["gold"])
            except sqlite3.Error as e:
                print(f"{q['id']:>2} ERREUR SQL : {e}")
                sys.exit(1)
            rows = item["expected"]["rows"]
            shown = rows if len(rows) <= 6 else rows[:6] + [["..."]]
            print(f"{q['id']:>2} [{q['category']}] {q['question']}\n    -> {item['expected']['columns']} {shown}")
        out.append(item)
    if args.write:
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nÉcrit : {OUT}")


if __name__ == "__main__":
    main()
