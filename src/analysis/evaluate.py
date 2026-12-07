"""Évaluation de l'agent d'analyse sur les questions de référence.

RÈGLES DE NOTATION (fixées avant la première évaluation, ne plus les modifier) :
  1. Les noms et l'ordre des colonnes ne comptent pas : on compare les valeurs. Une colonne en
     plus n'est pas une erreur.
  2. Les nombres sont acceptés à 1 % près. Le nombre de lignes doit être celui de la référence,
     l'ordre des lignes est libre.
  3. Pour les questions « le premier » / « les N premiers » (TOP_IDS), l'agent peut renvoyer plus
     de lignes, à condition que les premières soient les bonnes, dans l'ordre.
  4. Question à refuser : juste si l'agent appelle `refuse`, fausse s'il répond.
  Le résultat noté est celui de la DERNIÈRE requête réussie de l'agent.
  Indicateur secondaire (jamais le score) : les chiffres de la phrase reprennent-ils ceux de la référence ?

HYPOTHÈSES PRÉ-ENREGISTRÉES (vues de métriques contre tables brutes) :
  H1  taux de bonnes réponses avec les vues >= taux avec les tables brutes + 10 points
  H2  coût par réponse correcte avec les vues < coût par réponse correcte avec les tables brutes
"""
import json
import pathlib
import re

from . import agent as A

TOP_IDS = {9, 11, 20, 30}
REL_TOL = 0.01
TEXT_TOL = 0.02
H1_POINTS = 0.10

SCHEMA = """
CREATE TABLE IF NOT EXISTS verdicts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT (datetime('now')),
    run_id TEXT NOT NULL, variant TEXT NOT NULL,
    qid INTEGER NOT NULL, category TEXT, trial INTEGER NOT NULL,
    expected_refuse INTEGER, refused INTEGER, correct INTEGER, text_ok INTEGER,
    no_query INTEGER, n_queries INTEGER, n_failed_queries INTEGER, n_calls INTEGER, error TEXT,
    UNIQUE (run_id, qid, trial)
);
CREATE TABLE IF NOT EXISTS answers (
    run_id TEXT NOT NULL, qid INTEGER NOT NULL, trial INTEGER NOT NULL,
    answer TEXT, last_sql TEXT,
    UNIQUE (run_id, qid, trial)
);
"""


def ensure_tables(conn):
    conn.executescript(SCHEMA)
    conn.commit()


# ---------------------------------------------------------------- comparaison de résultats
def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def values_match(g, a):
    if g is None or a is None:
        return g is a
    if _num(g) and _num(a):
        return abs(g - a) <= max(REL_TOL * abs(g), 1e-9)
    return g == a


def _perfect_matching(n_left, n_right, ok):
    """Vrai si chaque élément de gauche peut être associé à un élément distinct de droite."""
    owner = [-1] * n_right

    def try_left(i, seen):
        for j in range(n_right):
            if ok(i, j) and j not in seen:
                seen.add(j)
                if owner[j] == -1 or try_left(owner[j], seen):
                    owner[j] = i
                    return True
        return False

    return all(try_left(i, set()) for i in range(n_left))


def row_contains(gold_row, agent_row):
    return _perfect_matching(len(gold_row), len(agent_row),
                             lambda i, j: values_match(gold_row[i], agent_row[j]))


def match(gold_rows, agent_rows, top=False):
    if top:
        if len(agent_rows) < len(gold_rows):
            return False
        return all(row_contains(g, a) for g, a in zip(gold_rows, agent_rows))
    if len(gold_rows) != len(agent_rows):
        return False
    return _perfect_matching(len(gold_rows), len(agent_rows),
                             lambda i, j: row_contains(gold_rows[i], agent_rows[j]))


# ---------------------------------------------------------------- indicateur secondaire : la phrase
# espace = séparateur de milliers seulement dans « 3 480 » (groupes de 3 chiffres)
_NUM = re.compile(r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)*")


def _candidates(token):
    t = re.sub(r"[   ]", "", token)
    out = set()

    def add(x):
        try:
            out.add(float(x))
        except ValueError:
            pass

    if "." in t and "," in t:
        last = max(t.rfind("."), t.rfind(","))
        add(t[:last].replace(".", "").replace(",", "") + "." + t[last + 1:])
    elif "," in t:
        add(t.replace(",", ".")) if t.count(",") == 1 else None
        if re.fullmatch(r"\d{1,3}(,\d{3})+", t):
            add(t.replace(",", ""))
    elif "." in t:
        add(t) if t.count(".") == 1 else None
        if re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
            add(t.replace(".", ""))
    else:
        add(t)
    return out


def text_numbers(text):
    nums = set()
    for tok in _NUM.findall(text or ""):
        nums |= _candidates(tok)
    return nums


def text_check(answer, gold_rows):
    """Vrai si chaque nombre non nul de la référence apparaît dans la phrase (tel quel, en %, ou ×1000).
    None s'il n'y a aucun nombre à chercher."""
    gold_nums = [v for row in gold_rows for v in row if _num(v) and v != 0]
    if not gold_nums:
        return None
    found = text_numbers(answer)

    def present(g):
        return any(abs(t - g * k) <= TEXT_TOL * abs(g * k) for t in found for k in (1, 100, 1000))

    return all(present(g) for g in gold_nums)


# ---------------------------------------------------------------- exécution
def load_reference(path):
    items = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    return {it["id"]: it for it in items}


def judge_result(item, res):
    """-> (correct, text_ok) pour un Result de l'agent."""
    if item["expected"] == "REFUS":
        return bool(res.refused), None
    if res.refused or res.error or res.last_result is None:
        return False, None
    gold = item["expected"]["rows"]
    correct = match(gold, res.last_result["rows"], top=item["id"] in TOP_IDS)
    return correct, text_check(res.answer, gold)


def run_evaluation(client, db, conn, reference, run_id, variant="views", trials=3, ids=None,
                   tag_step=None, set_context=None, progress=print):
    ensure_tables(conn)
    prompt = A.build_system_prompt(variant)
    todo = [reference[i] for i in sorted(reference) if ids is None or i in ids]
    for item in todo:
        for trial in range(1, trials + 1):
            if conn.execute("SELECT 1 FROM verdicts WHERE run_id=? AND qid=? AND trial=?",
                            (run_id, item["id"], trial)).fetchone():
                continue                                    # déjà fait : reprise possible
            if set_context:
                set_context(run_id=run_id, system=f"analysis_{variant}", question_id=f"Q{item['id']}", trial=trial)
            res = A.ask(item["question"], client, db, tag_step=tag_step, system_prompt=prompt)
            correct, text_ok = judge_result(item, res)
            conn.execute(
                "INSERT INTO verdicts (run_id, variant, qid, category, trial, expected_refuse, refused, correct, text_ok,"
                " no_query, n_queries, n_failed_queries, n_calls, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, variant, item["id"], item["category"], trial, int(item["expected"] == "REFUS"),
                 int(res.refused), int(correct), None if text_ok is None else int(text_ok), int(res.no_query),
                 len(res.queries), sum(1 for q in res.queries if not q["ok"]), res.n_calls, res.error))
            last_sql = res.queries[-1]["sql"] if res.queries else None
            conn.execute("INSERT INTO answers (run_id, qid, trial, answer, last_sql) VALUES (?,?,?,?,?)",
                         (run_id, item["id"], trial, res.answer or res.error, last_sql))
            conn.commit()
            progress(f"Q{item['id']:>2} essai {trial} : {'juste' if correct else 'FAUX '}"
                     f"{' (refus)' if res.refused else ''}")


# ---------------------------------------------------------------- synthèse
def summarize(conn, run_id):
    q = lambda sql, *a: conn.execute(sql, a).fetchall()  # noqa: E731
    n, ok = q("SELECT COUNT(*), SUM(correct) FROM verdicts WHERE run_id=?", run_id)[0]
    if not n:
        return None
    cost, tin, tout = q("SELECT SUM(cost_usd), SUM(input_tokens), SUM(output_tokens) FROM calls WHERE run_id=?", run_id)[0]
    by_cat = q("SELECT category, COUNT(*), SUM(correct) FROM verdicts WHERE run_id=? GROUP BY category ORDER BY category", run_id)
    by_trial = q("SELECT trial, COUNT(*), SUM(correct) FROM verdicts WHERE run_id=? GROUP BY trial ORDER BY trial", run_id)
    text = q("SELECT COUNT(text_ok), SUM(text_ok) FROM verdicts WHERE run_id=?", run_id)[0]
    extra = q("SELECT SUM(no_query), SUM(n_failed_queries), SUM(n_calls), SUM(error IS NOT NULL) FROM verdicts WHERE run_id=?", run_id)[0]
    wrong = q("SELECT qid, COUNT(*) FROM verdicts WHERE run_id=? AND correct=0 GROUP BY qid ORDER BY COUNT(*) DESC, qid", run_id)
    return {
        "run_id": run_id, "passes": n, "correct": ok, "accuracy": ok / n,
        "by_category": by_cat, "by_trial": by_trial,
        "text_checked": text[0], "text_ok": text[1] or 0,
        "no_query": extra[0] or 0, "failed_queries": extra[1] or 0, "calls": extra[2] or 0, "errors": extra[3] or 0,
        "cost": cost, "input_tokens": tin, "output_tokens": tout,
        "cost_per_question": (cost / n) if cost else None,
        "cost_per_correct": (cost / ok) if cost and ok else None,
        "wrong": wrong,
    }


def print_summary(s):
    if not s:
        print("Aucun verdict pour ce lot.")
        return
    print(f"LOT {s['run_id']} : {s['correct']} bonnes réponses sur {s['passes']} ({s['accuracy']:.1%})")
    for cat, n, ok in s["by_category"]:
        print(f"  {cat:<12} {ok or 0:>3}/{n:<3} {((ok or 0) / n):.0%}")
    print("  par essai : " + " | ".join(f"essai {t} {((ok or 0) / n):.1%}" for t, n, ok in s["by_trial"]))
    if s["text_checked"]:
        print(f"  chiffres de la phrase conformes à la référence : {s['text_ok']}/{s['text_checked']} (indicateur secondaire)")
    print(f"  réponses sans requête : {s['no_query']} | requêtes refusées ou en erreur : {s['failed_queries']} | "
          f"échecs techniques : {s['errors']} | appels au modèle : {s['calls']}")
    if s["cost"]:
        print(f"  coût : {s['cost']:.4f} $ ({s['input_tokens']} tokens d'entrée, {s['output_tokens']} de sortie) | "
              f"par question {s['cost_per_question']:.6f} $ | par réponse correcte {s['cost_per_correct']:.6f} $")
    else:
        print("  coût : non enregistré pour ce lot")
    if s["wrong"]:
        print("  questions ratées (numéro : nombre d'essais) : " + ", ".join(f"Q{q}:{n}" for q, n in s["wrong"]))


def compare(conn, views_run, raw_run):
    a, b = summarize(conn, views_run), summarize(conn, raw_run)
    if not a or not b:
        print("Il faut un lot « vues » et un lot « tables brutes » complets.")
        return
    print_summary(a)
    print()
    print_summary(b)
    print("\nHYPOTHÈSES PRÉ-ENREGISTRÉES")
    gap = a["accuracy"] - b["accuracy"]
    print(f"  H1 bonnes réponses : vues {a['accuracy']:.1%} contre tables brutes {b['accuracy']:.1%} "
          f"(écart {gap * 100:+.1f} points, seuil +{H1_POINTS * 100:.0f}) → {'CONFIRMÉE' if gap >= H1_POINTS else 'RÉFUTÉE'}")
    if a["cost_per_correct"] and b["cost_per_correct"]:
        d = a["cost_per_correct"] / b["cost_per_correct"] - 1
        print(f"  H2 coût par réponse correcte : vues {a['cost_per_correct']:.6f} $ contre {b['cost_per_correct']:.6f} $ "
              f"({d:+.1%}) → {'CONFIRMÉE' if d < 0 else 'RÉFUTÉE'}")
    else:
        print("  H2 : coûts non disponibles pour l'un des lots")
