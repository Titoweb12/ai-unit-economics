"""Contrôle du modèle : une base fictive qui reproduit les comptes de lot_A, des résultats calculés à la main.

  python -X utf8 tests/check_model.py
Ne touche pas à ta vraie base : tout se passe dans un fichier temporaire.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from model import (Assumptions, crossover, break_even_volume, measured_profile,  # noqa: E402
                   monthly_net, required_answer_rate, value_per_question, wrong_cost_breakeven,
                   load_profiles, wrong_cost_range)
from telemetry.store import connect  # noqa: E402
from dataclasses import replace  # noqa: E402

# type de passage -> (expect_answer, refused, unsupported, hit_used, error)
KINDS = {
    "answer_ok": (1, 0, 0, 1, None),
    "refusal_ok": (0, 1, 0, None, None),
    "unfaithful": (1, 0, 1, 1, None),
    "wrong_passage": (1, 0, 0, 0, None),
    "answered_instead_of_refusing": (0, 0, 0, None, None),
    "wrongful_refusal": (1, 1, 0, None, None),
    "error_on_refusal_question": (0, None, None, None, "ValidationException"),
}
# Comptes de lot_A (rapport du 25 novembre) et coûts du résumé.
LOT_A = {
    "agent": ({"answer_ok": 192, "refusal_ok": 18, "unfaithful": 7, "wrong_passage": 7, "wrongful_refusal": 16}, 0.193583, 0.040713),
    "naif_strict": ({"answer_ok": 199, "refusal_ok": 15, "unfaithful": 8, "wrong_passage": 13,
                     "answered_instead_of_refusing": 3, "wrongful_refusal": 2}, 0.121939, 0.065118),
    "naif": ({"answer_ok": 167, "refusal_ok": 15, "unfaithful": 41, "wrong_passage": 9,
              "answered_instead_of_refusing": 2, "wrongful_refusal": 5, "error_on_refusal_question": 1}, 0.115699, 0.071860),
}
# Deuxième lot du RAG strict (strict_base2) : 195 réponses ok, 12 refus ok, 29 fausses, 4 sans réponse.
STRICT_2 = ({"answer_ok": 195, "refusal_ok": 12, "unfaithful": 14, "wrong_passage": 9,
             "answered_instead_of_refusing": 6, "wrongful_refusal": 4}, 0.128933, 0.065976)
# Deuxième lot de l'agent (agent_base2) : 189 réponses ok, 18 refus ok, 17 fausses, 16 sans réponse.
AGENT_2 = ({"answer_ok": 189, "refusal_ok": 18, "unfaithful": 9, "wrong_passage": 8, "wrongful_refusal": 16}, 0.188242, 0.040951)


def build(path, run_id="lot_A", missing_cost=False, lots=None, conn=None):
    """Crée la base fictive. Toutes les lignes sont écrites en UNE seule transaction (rapide, même sous Windows)."""
    conn = conn or connect(path)
    now = "2026-01-01T00:00:00+00:00"
    outcomes, calls = [], []
    for system, (counts, prod, judge) in (lots or LOT_A).items():
        n = sum(counts.values())
        i = 0
        for kind, k in counts.items():
            expect, refused, unsup, hit, err = KINDS[kind]
            for _ in range(k):
                i += 1
                qid = f"q-{i:03d}"
                outcomes.append((now, run_id, system, qid, 1, "x", "en", expect, 1, hit, refused, unsup, 1, err))
                cost = None if (missing_cost and system == "agent" and i == 1) else prod / n
                calls.append((now, run_id, system, qid, 1, "generate", "anthropic", "m", 1, 1, cost))
                calls.append((now, run_id, system, qid, 1, "judge", "anthropic", "m", 1, 1, judge / n))
    conn.executemany(
        "INSERT INTO outcomes (ts, run_id, system, question_id, trial, qtype, lang, expect_answer, hit5, hit_used, "
        "refused, unsupported, same_language, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", outcomes)
    conn.executemany(
        "INSERT INTO calls (ts, run_id, system, question_id, trial, step, provider, model, input_tokens, "
        "output_tokens, cost_usd) VALUES (?,?,?,?,?,?,?,?,?,?,?)", calls)
    conn.commit()
    return conn


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


def main():
    tmp = os.path.join(tempfile.mkdtemp(), "t.db")
    conn = build(tmp)
    ag, st, nv = (measured_profile(conn, "lot_A", s) for s in ("agent", "naif_strict", "naif"))

    # 1. Le profil mesuré : parts et partition
    assert ag.n == st.n == nv.n == 240
    assert close(ag.p_answer, 192 / 240) and close(ag.w, 14 / 240) and close(ag.r, 16 / 240)
    assert close(st.p_answer, 199 / 240) and close(st.w, 24 / 240) and close(st.r, 2 / 240)
    assert close(nv.w, 52 / 240) and close(nv.r, 6 / 240)  # l'erreur d'exécution compte comme « sans réponse »
    for p in (ag, st, nv):
        assert close(p.p_answer + p.p_refusal + p.w + p.r, 1.0)
    assert close(ag.c, 0.193583 / 240) and close(ag.j, 0.040713 / 240)
    print("OK  profil mesuré : parts et coûts conformes à lot_A")

    # 2. Valeur par question, calculée à la main (valeurs par défaut)
    a = Assumptions()
    g, e, u = 5 / 60 * 40, 15 / 60 * 40, 2 / 60 * 40
    assert close(g, 10 / 3) and close(e, 10) and close(u, 4 / 3)
    hand_agent = (192 / 240) * g - (14 / 240) * e - (16 / 240) * u - 0.193583 / 240
    hand_strict = (199 / 240) * g - (24 / 240) * e - (2 / 240) * u - 0.121939 / 240
    assert close(value_per_question(ag, a)["total"], hand_agent)
    assert close(value_per_question(st, a)["total"], hand_strict)
    assert close(hand_agent, 1.993638, 1e-5) and close(hand_strict, 1.752270, 1e-5)
    print(f"OK  valeur par question : agent {hand_agent:.4f} $, RAG strict {hand_strict:.4f} $")

    # 3. Gain mensuel et volume d'équilibre
    assert close(monthly_net(ag, a), 10_000 * hand_agent - 400, 1e-3)
    assert close(break_even_volume(st, a), 200 / hand_strict, 1e-6)
    assert close(monthly_net(ag, a, volume=break_even_volume(ag, a)), 0, 1e-6)
    print(f"OK  équilibre : agent {break_even_volume(ag, a):.0f} q/mois, RAG strict {break_even_volume(st, a):.0f} q/mois")

    # 4. Croisement agent / RAG strict et coût d'une réponse fausse à l'indifférence
    v0, agent_wins_above = crossover(ag, st, a)
    assert agent_wins_above and close(v0, 200 / (hand_agent - hand_strict), 1e-6)
    e_star = wrong_cost_breakeven(ag, st, a)
    assert close(e_star, 4.2073, 1e-3)
    at_star = replace(a, wrong_minutes=e_star / a.hourly_cost * 60)
    assert close(value_per_question(ag, at_star)["total"], value_per_question(st, at_star)["total"], 1e-9)
    print(f"OK  croisement à {v0:.0f} q/mois ; indifférence quand une réponse fausse coûte {e_star:.2f} $ ({e_star / 40 * 60:.1f} min)")

    # 5. Supervision : réduit le coût des réponses fausses, ajoute le coût du juge
    q = replace(a, judged_share=1.0)
    wrong_term = -ag.w * (1 - 1.0 * 0.8) * e
    assert close(value_per_question(ag, q)["wrong"], wrong_term)
    assert close(value_per_question(ag, q)["supervision"], -ag.j)
    print("OK  supervision à 100 % : réponses fausses réduites de 80 %, coût du juge ajouté")

    # 6. Taux de réussite nécessaire : au taux requis, le gain mensuel est nul
    need = required_answer_rate(ag, a)
    assert close(monthly_net(replace(ag, p_answer=need), a), 0, 1e-6)
    print(f"OK  réponses réussies nécessaires pour l'équilibre (agent, 10 000 q/mois) : {need:.1%} (mesuré : {ag.p_answer:.1%})")

    # 7. Cas limites : jamais rentable, pas de faux zéro, partition
    awful = replace(a, wrong_minutes=10_000)
    assert break_even_volume(st, awful) is None
    try:
        measured_profile(build(os.path.join(tempfile.mkdtemp(), "m.db"), run_id="x", missing_cost=True), "x", "agent")
        raise SystemExit("ÉCHEC : un coût manquant aurait dû être refusé")
    except ValueError as exc:
        assert "sans coût" in str(exc)
    try:
        measured_profile(conn, "inconnu", "agent")
        raise SystemExit("ÉCHEC : un lot inconnu aurait dû être refusé")
    except ValueError:
        pass
    print("OK  cas limites : « jamais » si la valeur est négative ; coût manquant et lot inconnu refusés")
    # 8. Regroupement de plusieurs lots : parts pondérées par le nombre de passages
    conn2 = build(tmp, run_id="strict_base2", lots={"naif_strict": STRICT_2}, conn=conn)
    build(tmp, run_id="agent_base2", lots={"agent": AGENT_2}, conn=conn2)
    pooled = measured_profile(conn2, ["lot_A", "strict_base2"], "naif_strict")
    assert pooled.n == 480 and close(pooled.w, (24 + 29) / 480) and close(pooled.p_answer, (199 + 195) / 480)
    assert close(pooled.c, (0.121939 + 0.128933) / 480)
    profiles, used = load_profiles(conn2)
    assert used == {"naif": ["lot_A"], "naif_strict": ["lot_A", "strict_base2"], "agent": ["lot_A", "agent_base2"]}
    assert profiles["agent"].n == 480
    only_a, used_a = load_profiles(conn, {"agent": ["lot_A", "n_existe_pas"]})  # lot absent : ignoré, sans erreur
    assert used_a == {"agent": ["lot_A"]}
    print("OK  regroupement : 480 passages par système, lots absents ignorés")

    # 9. Seuil couple par couple : 4 couples, tous calculés
    rng = wrong_cost_range(conn2, ["lot_A", "agent_base2"], ["lot_A", "strict_base2"], a)
    assert len(rng) == 4 and all(t and t > 0 for *_, t in rng)
    print("OK  seuil couple par couple : " + ", ".join(f"{t / 40 * 60:.1f} min" for *_, t in rng))
    print("\nTous les contrôles passent.")


if __name__ == "__main__":
    main()
