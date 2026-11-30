"""Couche MODÉLISÉE : valeur par question, gain mensuel, seuils de rentabilité.

Séparation stricte :
  - le Profile contient des chiffres MESURÉS (lus dans telemetry.db) ;
  - les Assumptions contiennent des HYPOTHÈSES réglables, jamais mesurées.
Tout est en dollars, comme les mesures. Aucune valeur ici n'est une donnée.

Usage :  python -X utf8 src/model.py            (lots de référence regroupés : BASELINE_RUNS)
         python -X utf8 src/model.py lot_A      (un seul lot pour tous les systèmes)
"""
import sqlite3
import sys
from dataclasses import dataclass, field, replace

SYSTEMS = ("naif", "naif_strict", "agent")

# Lots de RÉFÉRENCE regroupés pour chaque système (les variantes testées, comme la
# troncature ou l'effort bas, en sont exclues : elles changent le système).
BASELINE_RUNS = {
    "naif": ["lot_A"],
    "naif_strict": ["lot_A", "strict_base2"],
    "agent": ["lot_A", "agent_base2"],
}


# ---------------------------------------------------------------- mesuré
@dataclass(frozen=True)
class Profile:
    """Ce qui a été mesuré pour un système sur un lot. Les parts somment à 1."""
    system: str
    n: int
    p_answer: float    # part des passages : question à réponse, bien répondue (= source de valeur)
    p_refusal: float   # part des passages : refus correct (utile mais sans gain de temps)
    w: float           # part des passages : réponse fausse LIVRÉE (infidèle, mauvais passage, réponse à tort)
    r: float           # part des passages : aucune réponse utile (refus à tort ou erreur d'exécution)
    c: float           # coût de production moyen par passage ($, tokens et embeddings)
    j: float           # coût moyen du juge par passage ($)


def measured_profile(conn, run_ids, system):
    """Construit le Profile d'un système à partir de v_outcomes et calls (lecture seule).

    `run_ids` : un lot (texte) ou plusieurs lots, regroupés (leurs passages s'additionnent).
    """
    run_ids = [run_ids] if isinstance(run_ids, str) else list(run_ids)
    marks = ",".join("?" for _ in run_ids)
    run_id = "+".join(run_ids)
    row = conn.execute(
        f"""
        SELECT COUNT(*),
               COALESCE(SUM(success = 1 AND expect_answer = 1), 0),
               COALESCE(SUM(success = 1 AND expect_answer = 0), 0),
               COALESCE(SUM(success = 0 AND error IS NULL AND refused = 0), 0),
               COALESCE(SUM(success = 0 AND (error IS NOT NULL OR refused = 1)), 0)
        FROM v_outcomes WHERE run_id IN ({marks}) AND system = ?
        """, (*run_ids, system)).fetchone()
    n, answered, refusal_ok, wrong, no_answer = row
    if not n:
        raise ValueError(f"aucun passage pour run_id={run_id!r}, système {system!r}")
    if answered + refusal_ok + wrong + no_answer != n:  # les 4 cas doivent partitionner les passages
        raise ValueError("les catégories de passages ne couvrent pas tous les passages")
    prod, judge, missing = conn.execute(
        f"""
        SELECT COALESCE(SUM(CASE WHEN step != 'judge' THEN cost_usd END), 0),
               COALESCE(SUM(CASE WHEN step = 'judge' THEN cost_usd END), 0),
               COALESCE(SUM(cost_usd IS NULL AND status = 'ok'), 0)
        FROM calls WHERE run_id IN ({marks}) AND system = ?
        """, (*run_ids, system)).fetchone()
    if missing:  # jamais de faux zéro : un prix manquant fausserait tout le modèle
        raise ValueError(f"{missing} appel(s) sans coût dans {run_id!r}/{system!r}")
    return Profile(system, n, answered / n, refusal_ok / n, wrong / n, no_answer / n, prod / n, judge / n)


def load_profiles(conn, runs_by_system=None, pooled=True):
    """Profils pour chaque système. Les lots absents de la base sont ignorés.

    Renvoie (profils regroupés par système, lots utilisés par système).
    """
    runs_by_system = runs_by_system or BASELINE_RUNS
    present = {r[0] for r in conn.execute("SELECT DISTINCT run_id FROM outcomes")}
    profiles, used = {}, {}
    for system in SYSTEMS:
        runs = [r for r in runs_by_system.get(system, []) if r in present]
        if runs:
            profiles[system] = measured_profile(conn, runs, system)
            used[system] = runs
    return profiles, used


# ------------------------------------------------------------ hypothèses
@dataclass(frozen=True)
class Assumptions:
    """Hypothèses ILLUSTRATIVES, à régler. Elles ne viennent d'aucune mesure."""
    volume: float = 10_000          # questions par mois
    minutes_saved: float = 5.0      # minutes gagnées par réponse réussie
    hourly_cost: float = 40.0       # $ par heure de travail humain
    wrong_minutes: float = 15.0     # minutes pour détecter et corriger une réponse fausse livrée
    refusal_minutes: float = 2.0    # minutes perdues quand le système ne répond pas à tort
    judged_share: float = 0.0       # part des réponses relues par un juge (0, 0.05, 1)
    catch_rate: float = 0.8         # part des réponses fausses qu'un juge détecte
    fixed_cost: dict = field(default_factory=lambda: {"naif": 200.0, "naif_strict": 200.0, "agent": 400.0})

    @property
    def gain_per_answer(self):
        return self.minutes_saved / 60 * self.hourly_cost

    @property
    def wrong_cost(self):
        return self.wrong_minutes / 60 * self.hourly_cost

    @property
    def refusal_cost(self):
        return self.refusal_minutes / 60 * self.hourly_cost


# ---------------------------------------------------------------- calculs
def value_per_question(p, a):
    """Valeur nette moyenne d'une question, décomposée ($)."""
    parts = {
        "gain": p.p_answer * a.gain_per_answer,
        "wrong": -p.w * (1 - a.judged_share * a.catch_rate) * a.wrong_cost,
        "refusal": -p.r * a.refusal_cost,
        "production": -p.c,
        "supervision": -a.judged_share * p.j,
    }
    parts["total"] = sum(parts.values())
    return parts


def monthly_net(p, a, volume=None):
    v = a.volume if volume is None else volume
    return v * value_per_question(p, a)["total"] - a.fixed_cost[p.system]


def break_even_volume(p, a):
    """Questions par mois à partir desquelles le système couvre son coût fixe ; None s'il ne le couvre jamais."""
    v = value_per_question(p, a)["total"]
    return a.fixed_cost[p.system] / v if v > 0 else None


def required_answer_rate(p, a, volume=None):
    """Part de réponses réussies nécessaire pour atteindre l'équilibre, les autres mesures restant telles quelles."""
    vol = a.volume if volume is None else volume
    costs = (p.w * (1 - a.judged_share * a.catch_rate) * a.wrong_cost + p.r * a.refusal_cost
             + p.c + a.judged_share * p.j + a.fixed_cost[p.system] / vol)
    return costs / a.gain_per_answer


def crossover(pa, pb, a):
    """(volume, a_gagne_au_dessus) : volume où A et B ont le même gain mensuel ; None si les courbes ne se croisent pas."""
    dv = value_per_question(pa, a)["total"] - value_per_question(pb, a)["total"]
    df = a.fixed_cost[pa.system] - a.fixed_cost[pb.system]
    if dv == 0:
        return None
    v0 = df / dv
    return (v0, dv > 0) if v0 > 0 else None


def wrong_cost_breakeven(pa, pb, a):
    """Coût d'une réponse fausse ($) au-delà duquel A vaut mieux que B par question ; None s'il n'existe pas.

    Par question, A l'emporte sur B quand X + (wb - wa)(1 - q k) e > 0, où X regroupe tout le reste.
    """
    base = replace(a, wrong_minutes=0.0)
    x = value_per_question(pa, base)["total"] - value_per_question(pb, base)["total"]
    slope = (pb.w - pa.w) * (1 - a.judged_share * a.catch_rate)
    if slope == 0:
        return None
    e = -x / slope
    return e if e > 0 else None


def wrong_cost_range(conn, agent_runs, strict_runs, a):
    """Seuil d'une réponse fausse (en $) pour chaque couple (lot agent, lot RAG strict).

    Montre à quel point la conclusion dépend du lot choisi. Renvoie [(lot_agent, lot_strict, seuil)].
    """
    out = []
    for ra in agent_runs:
        for rs in strict_runs:
            pa, pb = measured_profile(conn, ra, "agent"), measured_profile(conn, rs, "naif_strict")
            out.append((ra, rs, wrong_cost_breakeven(pa, pb, a)))
    return out


# ------------------------------------------------------------------ CLI
def main():
    from telemetry.store import DB_PATH
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    a = Assumptions()
    if len(sys.argv) > 1:
        profiles, used = {}, {}
        for s in SYSTEMS:
            try:
                profiles[s] = measured_profile(conn, sys.argv[1], s)
                used[s] = [sys.argv[1]]
            except ValueError as exc:
                print(f"(ignoré) {exc}")
    else:
        profiles, used = load_profiles(conn)
    print("LOTS UTILISÉS : " + " | ".join(f"{s} = {'+'.join(r)}" for s, r in used.items()))
    print("MESURÉ (parts des passages ; coûts par passage)")
    print(f"  {'système':<12} {'n':>4} {'réponses ok':>12} {'refus ok':>9} {'fausses':>8} {'sans rép.':>10} {'prod $':>9} {'juge $':>9}")
    for p in profiles.values():
        print(f"  {p.system:<12} {p.n:>4} {p.p_answer:>12.1%} {p.p_refusal:>9.1%} {p.w:>8.1%} {p.r:>10.1%} {p.c:>9.6f} {p.j:>9.6f}")
    print(f"\nHYPOTHÈSES ILLUSTRATIVES : {a.volume:,.0f} q/mois, {a.minutes_saved} min gagnées, {a.hourly_cost} $/h, "
          f"réponse fausse {a.wrong_minutes} min, refus à tort {a.refusal_minutes} min, supervision {a.judged_share:.0%}")
    print(f"  {'système':<12} {'valeur/question':>16} {'gain mensuel':>13} {'volume équilibre':>17}")
    for p in profiles.values():
        v = value_per_question(p, a)["total"]
        be = break_even_volume(p, a)
        print(f"  {p.system:<12} {v:>15.3f}$ {monthly_net(p, a):>12,.0f}$ {('%.0f q/mois' % be) if be else 'jamais':>17}")
    if "agent" in profiles and "naif_strict" in profiles:
        pa, pb = profiles["agent"], profiles["naif_strict"]
        e = wrong_cost_breakeven(pa, pb, a)
        cx = crossover(pa, pb, a)
        print("\nAGENT contre RAG strict")
        print("  coût d'une réponse fausse au-delà duquel l'agent vaut mieux par question : "
              + (f"{e:.2f} $ ({e / a.hourly_cost * 60:.1f} min)" if e else "n'existe pas"))
        if cx:
            print(f"  les gains mensuels se croisent à {cx[0]:,.0f} q/mois ; "
                  f"{'agent' if cx[1] else 'RAG strict'} gagne au-dessus")
        else:
            print("  les gains mensuels ne se croisent pas")
        if len(sys.argv) == 1:
            rng = [t for *_, t in wrong_cost_range(conn, used["agent"], used["naif_strict"], a) if t]
            if rng:
                print(f"  couple par couple de lots, ce seuil va de {min(rng):.2f} $ ({min(rng) / a.hourly_cost * 60:.1f} min) "
                      f"à {max(rng):.2f} $ ({max(rng) / a.hourly_cost * 60:.1f} min)")


if __name__ == "__main__":
    main()
