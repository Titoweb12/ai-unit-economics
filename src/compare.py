"""Compare une variante de l'agent à la mesure de référence et vérifie l'hypothèse écrite à l'avance.

  python -X utf8 src/compare.py lot_A agent_grade300

Lecture seule. Hypothèse (fixée AVANT la mesure) :
  H1  l'entrée moyenne de `grade` baisse d'au moins 30 %
  H2  le taux de succès ne perd pas plus de 4 points
  H3  les refus à tort ne dépassent pas 22 passages
"""
import sqlite3
import sys

from telemetry.store import DB_PATH

SYSTEM = "agent"
H1_MIN_DROP, H2_MAX_LOSS_PTS, H3_MAX_WRONG_REFUSALS = 0.30, 4.0, 22


def metrics(con, run):
    n, ok, wrong = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(success),0), "
        "COALESCE(SUM(success = 0 AND expect_answer = 1 AND refused = 1 AND error IS NULL),0) "
        "FROM v_outcomes WHERE run_id=? AND system=?", (run, SYSTEM)).fetchone()
    if not n:
        sys.exit(f"Aucun passage pour run_id={run!r}, système {SYSTEM!r}.")
    prod, judge = con.execute(
        "SELECT COALESCE(SUM(CASE WHEN step!='judge' THEN cost_usd END),0), "
        "COALESCE(SUM(CASE WHEN step='judge' THEN cost_usd END),0) "
        "FROM calls WHERE run_id=? AND system=?", (run, SYSTEM)).fetchone()
    has_think = "thinking_tokens" in {r[1] for r in con.execute("PRAGMA table_info(calls)")}
    g_out, g_think = con.execute(
        f"SELECT AVG(output_tokens), {'AVG(thinking_tokens)' if has_think else 'NULL'} "
        "FROM calls WHERE run_id=? AND system=? AND step='grade' AND status='ok'", (run, SYSTEM)).fetchone()
    g_calls, g_in, g_cost = con.execute(
        "SELECT COUNT(*), AVG(input_tokens), COALESCE(SUM(cost_usd),0) "
        "FROM calls WHERE run_id=? AND system=? AND step='grade' AND status='ok'", (run, SYSTEM)).fetchone()
    trials = con.execute(
        "SELECT trial, AVG(success) FROM v_outcomes WHERE run_id=? AND system=? GROUP BY trial ORDER BY trial",
        (run, SYSTEM)).fetchall()
    return dict(n=n, ok=ok, rate=ok / n, wrong=wrong, prod=prod, judge=judge,
                cps=prod / ok if ok else None, g_calls=g_calls, g_in=g_in or 0, g_cost=g_cost,
                g_per_pass=g_calls / n, g_out=g_out or 0, g_think=g_think, trials=trials)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    base_run, var_run = sys.argv[1], sys.argv[2]
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    b, v = metrics(con, base_run), metrics(con, var_run)

    def row(label, key, fmt):
        d = v[key] - b[key] if isinstance(b[key], (int, float)) else 0
        print(f"  {label:<34} {fmt.format(b[key]):>12} {fmt.format(v[key]):>12} {fmt.format(d) if d >= 0 else '-' + fmt.format(-d):>12}")

    print(f"Système : {SYSTEM}   (référence : {base_run} | variante : {var_run})\n")
    print(f"  {'':<34} {'référence':>12} {'variante':>12} {'écart':>12}")
    row("passages", "n", "{:.0f}")
    row("succès", "ok", "{:.0f}")
    row("taux de succès", "rate", "{:.1%}")
    row("refus à tort", "wrong", "{:.0f}")
    row("coût de production ($)", "prod", "{:.4f}")
    row("coût par succès ($)", "cps", "{:.6f}")
    row("coût du juge ($)", "judge", "{:.4f}")
    row("appels grade", "g_calls", "{:.0f}")
    row("appels grade par passage", "g_per_pass", "{:.2f}")
    row("tokens d'entrée moyens de grade", "g_in", "{:.0f}")
    row("tokens de sortie moyens de grade", "g_out", "{:.0f}")
    if b["g_think"] is not None and v["g_think"] is not None:
        row("dont raisonnement (moyenne)", "g_think", "{:.0f}")
    else:
        print("  (raisonnement non enregistré pour l'un des deux lots)")
    row("coût de grade ($)", "g_cost", "{:.4f}")
    print("\n  taux de succès par essai : référence " + " / ".join(f"{r:.1%}" for _, r in b["trials"])
          + " | variante " + " / ".join(f"{r:.1%}" for _, r in v["trials"]))

    drop = 1 - v["g_in"] / b["g_in"] if b["g_in"] else 0
    loss = (b["rate"] - v["rate"]) * 100
    print("\nHypothèse écrite avant la mesure")
    for name, ok, text in (
        ("H1", drop >= H1_MIN_DROP, f"entrée de grade : baisse de {drop:.0%} (seuil : au moins {H1_MIN_DROP:.0%})"),
        ("H2", loss <= H2_MAX_LOSS_PTS, f"succès : {loss:.1f} points perdus (seuil : pas plus de {H2_MAX_LOSS_PTS:.0f})"),
        ("H3", v["wrong"] <= H3_MAX_WRONG_REFUSALS, f"refus à tort : {v['wrong']:.0f} (seuil : au plus {H3_MAX_WRONG_REFUSALS})"),
    ):
        print(f"  {name} {'CONFIRMÉE ' if ok else 'RÉFUTÉE   '} {text}")
    if b["cps"] and v["cps"]:
        print(f"\n  coût par succès : {(v['cps'] / b['cps'] - 1):+.1%} par rapport à la référence")
    if b["n"] != v["n"]:
        print("\n  ATTENTION : le nombre de passages diffère, la comparaison n'est pas équitable.")


if __name__ == "__main__":
    main()
