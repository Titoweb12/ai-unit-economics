"""Compare une variante de l'agent à la mesure de référence et vérifie l'hypothèse écrite à l'avance.

  python -X utf8 src/compare.py lot_A agent_grade300 --hyp grade300
  python -X utf8 src/compare.py agent_base2 agent_effort_low --hyp effort_low
  python -X utf8 src/compare.py lot_A agent_base2            (tableau seul, sans verdict)

Lecture seule. Les hypothèses sont fixées AVANT chaque mesure et ne se modifient pas ensuite.
  grade300    H1 entrée moyenne de grade -30 % au moins ; H2 succès : au plus 4 points perdus ;
              H3 refus à tort : 22 au plus.
  effort_low  H1 sortie moyenne de grade -50 % au moins ; H2 succès : au plus 4 points perdus ;
              H3 refus à tort : 22 au plus ; H4 coût par succès -8 % au moins.
"""
import sqlite3
import sys

from telemetry.store import DB_PATH

SYSTEM = "agent"
H1_MIN_DROP, H2_MAX_LOSS_PTS, H3_MAX_WRONG_REFUSALS = 0.30, 4.0, 22


def hypotheses(name, b, v):
    """Renvoie [(nom, confirmée ?, texte)] pour le jeu d'hypothèses `name`."""
    loss = (b["rate"] - v["rate"]) * 100
    h2 = ("H2", loss <= H2_MAX_LOSS_PTS, f"succès : {loss:.1f} points perdus (seuil : pas plus de {H2_MAX_LOSS_PTS:.0f})")
    h3 = ("H3", v["wrong"] <= H3_MAX_WRONG_REFUSALS, f"refus à tort : {v['wrong']:.0f} (seuil : au plus {H3_MAX_WRONG_REFUSALS})")
    if name == "grade300":
        drop = 1 - v["g_in"] / b["g_in"] if b["g_in"] else 0
        return [("H1", drop >= H1_MIN_DROP, f"entrée de grade : baisse de {drop:.0%} (seuil : au moins {H1_MIN_DROP:.0%})"), h2, h3]
    if name == "effort_low":
        drop = 1 - v["g_out"] / b["g_out"] if b["g_out"] else 0
        cps = (v["cps"] / b["cps"] - 1) if b["cps"] and v["cps"] else 0
        return [("H1", drop >= 0.50, f"sortie de grade : baisse de {drop:.0%} (seuil : au moins 50%)"), h2, h3,
                ("H4", cps <= -0.08, f"coût par succès : {cps:+.1%} (seuil : -8% ou mieux)")]
    sys.exit(f"jeu d'hypothèses inconnu : {name!r} (grade300, effort_low)")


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
    args = sys.argv[1:]
    hyp = None
    if "--hyp" in args:
        i = args.index("--hyp")
        hyp = args[i + 1] if i + 1 < len(args) else None
        args = args[:i] + args[i + 2:]
    if len(args) != 2:
        sys.exit(__doc__)
    base_run, var_run = args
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

    if hyp:
        print(f"\nHypothèses écrites avant la mesure ({hyp})")
        for name, ok, text in hypotheses(hyp, b, v):
            print(f"  {name} {'CONFIRMÉE ' if ok else 'RÉFUTÉE   '} {text}")
    else:
        print("\n(pas de verdict : aucune --hyp donnée)")
    if b["cps"] and v["cps"]:
        print(f"\n  coût par succès : {(v['cps'] / b['cps'] - 1):+.1%} par rapport à la référence")
    if b["n"] != v["n"]:
        print("\n  ATTENTION : le nombre de passages diffère, la comparaison n'est pas équitable.")


if __name__ == "__main__":
    main()
