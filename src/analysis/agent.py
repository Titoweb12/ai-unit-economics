"""Agent d'analyse : répond en langage naturel aux questions sur les mesures, en lecture seule.

Boucle simple, deux outils :
    run_sql(query)  exécute un SELECT via le garde-fou (guard.py) sur les vues de métriques
    refuse(reason)  décline une question hors périmètre (modèle/rentabilité, écriture, texte, hors sujet)

Chaque question repart de zéro : aucune mémoire entre deux questions.
Le client est injecté (client.messages.create) : le programme qui lance l'agent y met la
version « mesurée » (telemetry.wrap), les tests y mettent un faux client.
"""
import json
from dataclasses import dataclass, field

from .guard import ALLOWED_TABLES, GuardError

MODEL = "claude-haiku-5-5"
MAX_QUERIES = 3          # requêtes SQL au plus par question (le modèle voit l'erreur et corrige)
MAX_ROWS_TO_MODEL = 50   # lignes montrées au modèle ; le résultat complet reste dans Result
MAX_TOKENS = 1024

# Colonnes décrites au modèle. Un test vérifie qu'elles existent vraiment dans la base.
SCHEMA_COLUMNS = {
    "v_run_system": ["run_id", "system", "passes", "successes", "success_rate", "prod_cost",
                     "cost_per_question", "cost_per_success", "wasted_share", "judge_cost",
                     "refusals", "refusal_rate", "wrongful_refusals", "correct_refusals", "errors"],
    "v_step": ["run_id", "system", "step", "calls", "input_tokens", "output_tokens",
               "thinking_tokens", "calls_with_known_thinking", "cost", "avg_latency_ms"],
    "v_pass": ["run_id", "system", "question_id", "trial", "qtype", "lang", "expect_answer",
               "refused", "unsupported", "error", "success", "prod_cost", "judge_cost"],
    "v_outcomes": ["id", "ts", "run_id", "system", "question_id", "trial", "qtype", "lang",
                   "expect_answer", "hit5", "hit_used", "refused", "unsupported",
                   "same_language", "error", "success"],
    "outcomes": ["id", "ts", "run_id", "system", "question_id", "trial", "qtype", "lang",
                 "expect_answer", "hit5", "hit_used", "refused", "unsupported",
                 "same_language", "error"],
    "calls": ["id", "ts", "run_id", "system", "question_id", "trial", "step", "provider", "model",
              "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
              "latency_ms", "cost_usd", "status", "error_type", "thinking_tokens"],
}

assert set(SCHEMA_COLUMNS) == ALLOWED_TABLES, "le schéma décrit au modèle doit couvrir les tables autorisées"


RAW_TABLES = ("v_outcomes", "outcomes", "calls")   # variante « tables brutes » : aucune vue de métriques


def _schema_text(tables):
    return "\n".join(f"- {name}({', '.join(SCHEMA_COLUMNS[name])})" for name in tables)


_INTRO = """You are the analysis assistant of the "AI Unit Economics" project. You answer questions about MEASURED data: the tokens, costs, successes and failures of three AI systems that answer questions about AWS documentation. You answer ONLY from the result of SQL queries you run with run_sql. Never answer from memory or guess a number.
"""

_VALUES = """VALUES
- system: 'naif' = original RAG, 'naif_strict' = strict RAG, 'agent' = LangGraph agent.
- run_id is a batch (one full measurement run). Do not assume which batches exist: list them with SELECT DISTINCT run_id FROM {batches}. If the question does not name a batch, show one row per run_id; never add batches together unless asked.
- step: route, rewrite, embed, grade, generate, say, judge. The judge only evaluates answers; its cost is NOT production cost.{step_note}
- A pass is one system answering one question in one trial. There are 3 trials per question.
"""

_DEFS_COMMON = """- success: question with an answer -> an answer was given, 0 unsupported claims, expected passage used; question to refuse -> the system refused; an execution error is a failure.
- thinking_tokens are hidden reasoning tokens, already included in output_tokens and in costs. NULL means "not recorded", never zero.
- Costs are in US dollars."""

_DEFS_VIEWS = """DEFINITIONS (fixed, same as the project README)
""" + _DEFS_COMMON + """
- cost per question = production cost of all passes / passes. cost per success = production cost of all passes / successes. wasted_share = production cost of failed passes / total production cost.
- refusal_rate = refused passes without error / passes. wrongful_refusals = refusals on a question that had an answer; correct_refusals = refusals on a question to refuse.
"""

_DEFS_RAW = """DEFINITIONS (fixed, same as the project README)
""" + _DEFS_COMMON + """
- production cost = cost_usd of the calls whose step is not 'judge'. A pass is one row of outcomes; its calls are the rows of calls with the same (run_id, system, question_id, trial).
- cost per question = production cost of all passes / passes. cost per success = production cost of all passes / successes. wasted share = production cost of failed passes / total production cost.
- refusal rate = passes with refused = 1 and no error / passes. A wrongful refusal is a refusal on a question with expect_answer = 1; a correct refusal is one with expect_answer = 0.
"""

_WORK = """HOW TO WORK
- Write one SQLite SELECT at a time. If the result is an error, read the message and correct the query. You have at most {max_queries} queries per question.
- If a result says it is truncated, aggregate or add a LIMIT instead of reading more rows.
- Let SQL do all arithmetic: every total, sum, average, ratio, difference or percentage you give must come from a SUM, COUNT, AVG or division in your query, so that the number appears in the result. Never add, subtract or divide numbers yourself. A weighted average needs the raw rows (SUM of values / SUM of counts), not an average of averages.
- Answer the question as asked: when it asks for one total or one figure (all systems together, the whole batch), run one query that returns that single figure instead of a breakdown you would have to add up.
- Then answer in the language of the question, in 1 to 3 sentences, with the numbers from the result (units: $, %, tokens), and name the batch(es) you used. If the result is empty, say that nothing matches. Do not mention SQL unless asked.

REFUSE (call refuse with a one-sentence reason in the language of the question) when the question:
- asks about value, ROI, profitability, break-even, savings or any scenario: these rest on assumptions, not measurements; say they are in the Scenario section of the dashboard;
- asks to change, delete or add data;
- asks for the text of a question or of an answer, or about a person: only identifiers and counters are stored;
- is unrelated to these measurements, or needs data that is not in the tables above.
"""


def build_system_prompt(variant="views"):
    """variant « views » : vues de métriques + tables ; « raw » : tables brutes seulement."""
    if variant == "views":
        data = ("DATA (SQLite, read-only). Prefer the views v_run_system, v_step and v_pass; use the tables only "
                "when the views cannot answer.\n" + _schema_text(SCHEMA_COLUMNS))
        values = _VALUES.format(batches="v_run_system", step_note=" v_step includes the judge step: exclude step='judge' when the question is about production.")
        defs = _DEFS_VIEWS
    elif variant == "raw":
        data = ("DATA (SQLite, read-only). calls has one row per model call; outcomes has one row per pass and "
                "v_outcomes is outcomes plus the column success. They join on (run_id, system, question_id, trial).\n"
                + _schema_text(RAW_TABLES))
        values = _VALUES.format(batches="outcomes", step_note="")
        defs = _DEFS_RAW
    else:
        raise ValueError(f"variante inconnue : {variant}")
    return "\n".join([_INTRO, data, "", values, defs, _WORK.format(max_queries=MAX_QUERIES)])


def allowed_tables(variant="views"):
    return set(SCHEMA_COLUMNS) if variant == "views" else set(RAW_TABLES)


SYSTEM_PROMPT = build_system_prompt("views")

TOOLS = [
    {
        "name": "run_sql",
        "description": "Run one read-only SQLite SELECT on the measurement data and get the columns and rows.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "A single SELECT (or WITH ... SELECT) statement."}},
            "required": ["query"],
        },
    },
    {
        "name": "refuse",
        "description": "Decline a question that is outside what this assistant answers.",
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "One sentence for the user, in the question's language."}},
            "required": ["reason"],
        },
    },
]


@dataclass
class Result:
    question: str
    answer: str = ""
    refused: bool = False
    reason: str = ""
    queries: list = field(default_factory=list)   # [{"sql", "ok", "error", "result"}]
    last_result: dict | None = None               # résultat complet de la dernière requête réussie
    n_calls: int = 0
    no_query: bool = False                        # texte rendu sans aucune requête ni refus
    error: str | None = None                      # échec technique (API), jamais levé


def _tool_result_text(res):
    rows = res["rows"][:MAX_ROWS_TO_MODEL]
    shown_all = len(rows) == len(res["rows"]) and not res["truncated"]
    out = {"columns": res["columns"], "rows": rows}
    if not shown_all:
        out["truncated"] = True
        out["note"] = "Result truncated: aggregate or add a LIMIT."
    return json.dumps(out, ensure_ascii=False, default=str)


def _text_of(content):
    return "".join(b.text for b in content if getattr(b, "type", None) == "text" and getattr(b, "text", None)).strip()


def ask(question, client, db, model=MODEL, tag_step=None, system_prompt=None):
    """Répond à une question. `db` est un ReadOnlyDB. `tag_step(nom)` : gestionnaire de contexte
    facultatif pour nommer l'étape de chaque appel (« sql » avant le premier résultat, « answer » après)."""
    from contextlib import nullcontext
    tag = tag_step or (lambda name: nullcontext())
    res = Result(question=question)
    messages = [{"role": "user", "content": question}]
    stage = "sql"
    try:
        for _ in range(MAX_QUERIES + 2):
            kwargs = dict(model=model, max_tokens=MAX_TOKENS, system=system_prompt or SYSTEM_PROMPT, tools=TOOLS, messages=messages)
            if len(res.queries) >= MAX_QUERIES:
                kwargs["tool_choice"] = {"type": "none"}     # plus de requête : il doit conclure
            with tag(stage):
                msg = client.messages.create(**kwargs)
            res.n_calls += 1
            uses = [b for b in msg.content if getattr(b, "type", None) == "tool_use"]
            if not uses:
                res.answer = _text_of(msg.content)
                res.no_query = not res.queries
                return res
            messages.append({"role": "assistant", "content": msg.content})
            results = []
            for use in uses:
                if use.name == "refuse":
                    res.refused = True
                    res.reason = str((use.input or {}).get("reason", ""))
                    res.answer = res.reason
                    return res
                if use.name != "run_sql" or len(res.queries) >= MAX_QUERIES:
                    results.append({"type": "tool_result", "tool_use_id": use.id, "is_error": True,
                                    "content": "Unavailable. Answer with what you have."})
                    continue
                sql = str((use.input or {}).get("query", ""))
                try:
                    out = db.query(sql)
                    res.queries.append({"sql": sql, "ok": True, "error": None, "result": out})
                    res.last_result = out
                    results.append({"type": "tool_result", "tool_use_id": use.id, "content": _tool_result_text(out)})
                except GuardError as e:
                    res.queries.append({"sql": sql, "ok": False, "error": str(e), "result": None})
                    results.append({"type": "tool_result", "tool_use_id": use.id, "is_error": True, "content": str(e)})
            messages.append({"role": "user", "content": results})
            stage = "answer"
        res.error = "boucle interrompue : trop de tours"
    except Exception as exc:  # noqa: BLE001 - un échec d'API devient un résultat, pas une exception
        res.error = f"{type(exc).__name__}: {exc}"
    return res
