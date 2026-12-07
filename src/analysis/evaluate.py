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

RÈGLE v2 (ajoutée le 2026-12-07, APRÈS la relecture des échecs de la première série ; fixée AVANT la
deuxième série d'essais). La v1 reste calculée et publiée. La v2 note la RÉPONSE, pas la forme du
résultat SQL. Une réponse est juste (correct_v2) si :
  a. la phrase contient chaque valeur attendue : nombres à 2 % près (tels quels, en pourcentage ou ×1000),
     textes tels quels (les systèmes aussi sous leur nom courant : « RAG strict »…) ;
  b. chaque valeur attendue se retrouve dans le résultat d'au moins UNE requête réussie de l'agent
     (nombres à 2 % près, ×1, ×100 ou ×1000 ; un entier peut aussi être le nombre de lignes d'un
     résultat) : la valeur a été lue dans les données, non calculée de tête ;
  c. question à refuser : comme en v1.
Limites connues : les petits nombres (0, 1) sont vérifiés très faiblement ; un nom de système contenu dans
un autre (« naif » dans « naif_strict ») peut valider la phrase à tort.
H1 et H2 sont aussi évaluées sur la v2, avec les mêmes seuils.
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
    correct_v2 INTEGER,
    UNIQUE (run_id, qid, trial)
);
CREATE TABLE IF NOT EXISTS answers (
    run_id TEXT NOT NULL, qid INTEGER NOT NULL, trial INTEGER NOT NULL,
    answer TEXT, last_sql TEXT,
    UNIQUE (run_id, qid, trial)
);
CREATE TABLE IF NOT EXISTS queries (
    run_id TEXT NOT NULL, qid INTEGER NOT NULL, trial INTEGER NOT NULL, idx INTEGER NOT NULL,
    sql TEXT, ok INTEGER, error TEXT, result_json TEXT,
    UNIQUE (run_id, qid, trial, idx)
);
"""


def ensure_tables(conn):
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(verdicts)")}
    if "correct_v2" not in have:                       # base créée avant la règle v2
        conn.execute("ALTER TABLE verdicts ADD COLUMN correct_v2 INTEGER")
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


# ---------------------------------------------------------------- règle v2 : la réponse, pas la forme du résultat
PROV_TOL = 0.02
ALIASES = {
    "naif": ("naif", "rag original", "original rag", "rag naïf"),
    "naif_strict": ("naif_strict", "rag strict", "strict rag"),
    "agent": ("agent",),
}


def _gold_values(rows):
    nums = [v for r in rows for v in r if _num(v) and v != 0]
    strs = [v for r in rows for v in r if isinstance(v, str) and v]
    return nums, strs


def _num_in_results(g, results):
    for res in results:
        for row in res["rows"]:
            for v in row:
                if _num(v) and any(abs(v - g * k) <= PROV_TOL * abs(g * k) for k in (1, 100, 1000)):
                    return True
        if float(g).is_integer() and len(res["rows"]) == int(g):
            return True
    return False


def _str_in_results(sv, results):
    return any(isinstance(v, str) and v.lower() == sv.lower()
               for res in results for row in res["rows"] for v in row)


def judge_v2(item, res):
    """Règle v2 (voir l'en-tête du module). Renvoie True / False."""
    if item["expected"] == "REFUS":
        return bool(res.refused)
    if res.refused or res.error or not res.answer:
        return False
    results = [q["result"] for q in res.queries if q["ok"] and q["result"]]
    if not results:
        return False
    gold = item["expected"]["rows"]
    nums, strs = _gold_values(gold)
    if not nums and not strs:                          # rien de vérifiable : on retombe sur la v1
        return judge_result(item, res)[0]
    found, low = text_numbers(res.answer), res.answer.lower()
    for g in nums:
        if not any(abs(t - g * k) <= TEXT_TOL * abs(g * k) for t in found for k in (1, 100, 1000)):
            return False
        if not _num_in_results(g, results):
            return False
    for sv in strs:
        if not any(a in low for a in ALIASES.get(sv, (sv.lower(),))):
            return False
        if not _str_in_results(sv, results):
            return False
    return True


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
            correct_v2 = judge_v2(item, res)
            conn.execute(
                "INSERT INTO verdicts (run_id, variant, qid, category, trial, expected_refuse, refused, correct, text_ok,"
                " no_query, n_queries, n_failed_queries, n_calls, error, correct_v2) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, variant, item["id"], item["category"], trial, int(item["expected"] == "REFUS"),
                 int(res.refused), int(correct), None if text_ok is None else int(text_ok), int(res.no_query),
                 len(res.queries), sum(1 for q in res.queries if not q["ok"]), res.n_calls, res.error, int(correct_v2)))
            for i, qr in enumerate(res.queries):
                conn.execute("INSERT INTO queries (run_id, qid, trial, idx, sql, ok, error, result_json) VALUES (?,?,?,?,?,?,?,?)",
                             (run_id, item["id"], trial, i, qr["sql"], int(qr["ok"]), qr["error"],
                              json.dumps(qr["result"], default=str) if qr["result"] else None))
            last_sql = res.queries[-1]["sql"] if res.queries else None
            conn.execute("INSERT INTO answers (run_id, qid, trial, answer, last_sql) VALUES (?,?,?,?,?)",
                         (run_id, item["id"], trial, res.answer or res.error, last_sql))
            conn.commit()
            progress(f"Q{item['id']:>2} essai {trial} : v1 {'juste' if correct else 'FAUX '} | v2 {'juste' if correct_v2 else 'FAUX '}"
                     f"{' (refus)' if res.refused else ''}")


# ---------------------------------------------------------------- synthèse
def summarize(conn, run_id):
    q = lambda sql, *a: conn.execute(sql, a).fetchall()  # noqa: E731
    n, ok, ok2 = q("SELECT COUNT(*), SUM(correct), SUM(correct_v2) FROM verdicts WHERE run_id=?", run_id)[0]
    if not n:
        return None
    cost, tin, tout = q("SELECT SUM(cost_usd), SUM(input_tokens), SUM(output_tokens) FROM calls WHERE run_id=?", run_id)[0]
    by_cat = q("SELECT category, COUNT(*), SUM(correct) FROM verdicts WHERE run_id=? GROUP BY category ORDER BY category", run_id)
    by_trial = q("SELECT trial, COUNT(*), SUM(correct) FROM verdicts WHERE run_id=? GROUP BY trial ORDER BY trial", run_id)
    text = q("SELECT COUNT(text_ok), SUM(text_ok) FROM verdicts WHERE run_id=?", run_id)[0]
    extra = q("SELECT SUM(no_query), SUM(n_failed_queries), SUM(n_calls), SUM(error IS NOT NULL) FROM verdicts WHERE run_id=?", run_id)[0]
    wrong = q("SELECT qid, COUNT(*) FROM verdicts WHERE run_id=? AND correct=0 GROUP BY qid ORDER BY COUNT(*) DESC, qid", run_id)
    out = {
        "run_id": run_id, "passes": n, "correct": ok, "accuracy": ok / n,
        "correct_v2": ok2, "accuracy_v2": (ok2 / n) if ok2 is not None else None, "cost_per_correct_v2": None,
        "by_category": by_cat, "by_trial": by_trial,
        "text_checked": text[0], "text_ok": text[1] or 0,
        "no_query": extra[0] or 0, "failed_queries": extra[1] or 0, "calls": extra[2] or 0, "errors": extra[3] or 0,
        "cost": cost, "input_tokens": tin, "output_tokens": tout,
        "cost_per_question": (cost / n) if cost else None,
        "cost_per_correct": (cost / ok) if cost and ok else None,
        "wrong": wrong,
    }
    if ok2 and cost:
        out["cost_per_correct_v2"] = cost / ok2
    return out


def print_summary(s):
    if not s:
        print("Aucun verdict pour ce lot.")
        return
    print(f"LOT {s['run_id']} : {s['correct']} bonnes réponses sur {s['passes']} ({s['accuracy']:.1%}) — règle v1 (forme du résultat)")
    if s["accuracy_v2"] is not None:
        print(f"  règle v2 (la réponse, lue dans les données) : {s['correct_v2']}/{s['passes']} ({s['accuracy_v2']:.1%})")
    for cat, n, ok in s["by_category"]:
        print(f"  {cat:<12} {ok or 0:>3}/{n:<3} {((ok or 0) / n):.0%}")
    print("  par essai : " + " | ".join(f"essai {t} {((ok or 0) / n):.1%}" for t, n, ok in s["by_trial"]))
    if s["text_checked"]:
        print(f"  chiffres de la phrase conformes à la référence : {s['text_ok']}/{s['text_checked']} (indicateur secondaire)")
    print(f"  réponses sans requête : {s['no_query']} | requêtes refusées ou en erreur : {s['failed_queries']} | "
          f"échecs techniques : {s['errors']} | appels au modèle : {s['calls']}")
    if s["cost"]:
        print(f"  coût : {s['cost']:.4f} $ ({s['input_tokens']} tokens d'entrée, {s['output_tokens']} de sortie) | "
              f"par question {s['cost_per_question']:.6f} $ | par réponse correcte v1 {s['cost_per_correct']:.6f} $"
              + (f" | v2 {s['cost_per_correct_v2']:.6f} $" if s["cost_per_correct_v2"] else ""))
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
    for tag, ka, kc in (("v1", "accuracy", "cost_per_correct"), ("v2", "accuracy_v2", "cost_per_correct_v2")):
        if a[ka] is None or b[ka] is None:
            print(f"  [{tag}] non disponible pour l'un des lots")
            continue
        gap = a[ka] - b[ka]
        print(f"  [{tag}] H1 bonnes réponses : vues {a[ka]:.1%} contre tables brutes {b[ka]:.1%} "
              f"(écart {gap * 100:+.1f} points, seuil +{H1_POINTS * 100:.0f}) → {'CONFIRMÉE' if gap >= H1_POINTS else 'RÉFUTÉE'}")
        if a[kc] and b[kc]:
            d = a[kc] / b[kc] - 1
            print(f"  [{tag}] H2 coût par réponse correcte : vues {a[kc]:.6f} $ contre {b[kc]:.6f} $ "
                  f"({d:+.1%}) → {'CONFIRMÉE' if d < 0 else 'RÉFUTÉE'}")
        else:
            print(f"  [{tag}] H2 : coûts non disponibles pour l'un des lots")


# ---------------------------------------------------------------- relecture des échecs
def _fmt_rows(rows, n=4):
    shown = [[round(v, 6) if isinstance(v, float) else v for v in r] for r in rows[:n]]
    return f"{shown}{' …(+%d)' % (len(rows) - n) if len(rows) > n else ''}"


def explain_failures(conn, reference, db, run_id, only_qid=None, out=print):
    """Pour chaque question ratée : la référence, ce que la dernière requête de l'agent renvoie, sa phrase.
    Une question par bloc, avec son premier essai raté ; aucun appel à l'API."""
    rows = conn.execute(
        "SELECT v.qid, MIN(v.trial), COUNT(*), v.category FROM verdicts v WHERE v.run_id=? AND v.correct=0 "
        + ("AND v.qid=? " if only_qid else "") + "GROUP BY v.qid ORDER BY v.qid",
        (run_id, only_qid) if only_qid else (run_id,)).fetchall()
    for qid, trial, n_failed, cat in rows:
        item = reference[qid]
        ans, sql = conn.execute("SELECT answer, last_sql FROM answers WHERE run_id=? AND qid=? AND trial=?",
                                (run_id, qid, trial)).fetchone()
        out(f"\n=== Q{qid} [{cat}] raté {n_failed} fois — {item['question']}")
        if item["expected"] == "REFUS":
            out("  attendu : un refus ; l'agent a répondu : " + (ans or "")[:200])
            continue
        out(f"  attendu : {_fmt_rows(item['expected']['rows'])}")
        if not sql:
            out("  l'agent n'a pas produit de requête : " + (ans or "")[:200])
            continue
        out(f"  requête (essai {trial}) : {' '.join(sql.split())[:300]}")
        try:
            got = db.query(sql)
            out(f"  obtenu  : {_fmt_rows(got['rows'])}")
        except Exception as e:  # noqa: BLE001
            out(f"  la requête ne passe plus : {e}")
        out(f"  phrase  : {(ans or '')[:220]}")
