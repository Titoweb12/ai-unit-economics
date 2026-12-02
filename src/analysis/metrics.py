"""Couche de métriques : trois vues aux définitions fixes, lues par l'agent d'analyse.

Les vues sont créées en TEMP : elles vivent dans la connexion, pas dans le fichier.
telemetry.db reste donc strictement inchangée (et peut être ouverte en lecture seule).

    v_pass        une ligne par passage : succès, coût de production, coût du juge
    v_run_system  par lot et système : coût par question, coût par succès, gaspillage, refus
    v_step        par lot, système et étape : appels, tokens, coût, latence

Définitions (les mêmes que dans le README) :
    production = tout appel sauf l'étape `judge` ; le juge est compté à part.
    coût par question = coût de production de tous les passages / nombre de passages
    coût par succès   = coût de production de tous les passages / nombre de succès
    dépense gaspillée = coût de production des passages en échec / coût de production total
    taux de refus     = passages refusés sans erreur / passages
    refus à tort      = refus sur une question qui avait une réponse
"""

VIEWS = {
    "v_pass": """
CREATE TEMP VIEW v_pass AS
SELECT o.run_id, o.system, o.question_id, o.trial, o.qtype, o.lang,
       o.expect_answer, o.refused, o.unsupported, o.error, o.success,
       COALESCE(c.prod_cost, 0)  AS prod_cost,
       COALESCE(c.judge_cost, 0) AS judge_cost
FROM v_outcomes o
LEFT JOIN (
  SELECT run_id, system, question_id, trial,
         SUM(CASE WHEN step <> 'judge' THEN cost_usd END) AS prod_cost,
         SUM(CASE WHEN step =  'judge' THEN cost_usd END) AS judge_cost
  FROM calls GROUP BY run_id, system, question_id, trial
) c ON c.run_id = o.run_id AND c.system = o.system
   AND c.question_id = o.question_id AND c.trial = o.trial
""",
    "v_run_system": """
CREATE TEMP VIEW v_run_system AS
SELECT run_id, system,
       COUNT(*)                                            AS passes,
       SUM(success)                                        AS successes,
       ROUND(1.0 * SUM(success) / COUNT(*), 4)             AS success_rate,
       SUM(prod_cost)                                      AS prod_cost,
       SUM(prod_cost) / COUNT(*)                           AS cost_per_question,
       CASE WHEN SUM(success) > 0 THEN SUM(prod_cost) / SUM(success) END AS cost_per_success,
       CASE WHEN SUM(prod_cost) > 0
            THEN SUM(CASE WHEN success = 0 THEN prod_cost END) / SUM(prod_cost) END AS wasted_share,
       SUM(judge_cost)                                     AS judge_cost,
       SUM(refused = 1 AND error IS NULL)                  AS refusals,
       ROUND(1.0 * SUM(refused = 1 AND error IS NULL) / COUNT(*), 4) AS refusal_rate,
       SUM(expect_answer = 1 AND refused = 1 AND error IS NULL) AS wrongful_refusals,
       SUM(expect_answer = 0 AND refused = 1 AND error IS NULL) AS correct_refusals,
       SUM(error IS NOT NULL)                              AS errors
FROM v_pass
GROUP BY run_id, system
""",
    "v_step": """
CREATE TEMP VIEW v_step AS
SELECT run_id, system, step,
       COUNT(*)                          AS calls,
       SUM(input_tokens)                 AS input_tokens,
       SUM(COALESCE(output_tokens, 0))   AS output_tokens,
       SUM(thinking_tokens)              AS thinking_tokens,
       SUM(thinking_tokens IS NOT NULL)  AS calls_with_known_thinking,
       SUM(cost_usd)                     AS cost,
       ROUND(AVG(latency_ms), 1)         AS avg_latency_ms
FROM calls
GROUP BY run_id, system, step
""",
}

DESCRIPTIONS = {
    "v_pass": "one row per run of a system on a question (a 'pass'): success, production cost, judge cost",
    "v_run_system": "per batch (run_id) and system: passes, successes, success_rate, cost_per_question, cost_per_success, wasted_share, refusal_rate, wrongful_refusals, correct_refusals, errors",
    "v_step": "per batch, system and step: calls, input/output/thinking tokens, cost, avg_latency_ms (thinking_tokens is NULL when never recorded)",
}


def create_views(conn):
    """Crée les trois vues temporaires sur une connexion (lecture seule acceptée)."""
    for name in ("v_pass", "v_run_system", "v_step"):
        conn.execute(f"DROP VIEW IF EXISTS temp.{name}")
        conn.execute(VIEWS[name])
    return list(VIEWS)
