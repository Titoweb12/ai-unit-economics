"""Couche « service » de l'agent d'analyse pour la page web : protections de coût et journal.

La page web (src/pages/1_Ask_the_data.py) n'appelle que `ask_web`. Les protections sont ici, hors de
l'interface, pour pouvoir les tester sans navigateur :

  - question vide ou trop longue (MAX_CHARS) : refusée avant tout appel à l'API ;
  - limite par session de navigateur (SESSION_LIMIT) : douce, un rechargement de la page la remet à zéro ;
  - plafond global par jour UTC, en dollars (DAILY_USD) et en nombre de questions (DAILY_QUESTIONS) :
    c'est la vraie protection de la facture ; il se lit dans le journal des appels (data/analysis.db),
    donc il survit au redémarrage du processus (pas à l'effacement du fichier : sur un serveur dont le
    disque est éphémère, le compteur repart de zéro au redéploiement) ;
  - une seule question à la fois dans tout le processus (_LOCK) : le contexte de mesure est global dans
    telemetry.wrap, deux questions en parallèle mélangeraient leurs appels ; cela borne aussi le dépassement
    du plafond à une seule question (de l'ordre de 0,001 $).

Les réglages se changent par variables d'environnement (AGENT_MAX_CHARS, AGENT_SESSION_LIMIT, AGENT_DAILY_USD,
AGENT_DAILY_QUESTIONS). L'agent lit data/telemetry.db en lecture seule ; il n'écrit que dans analysis.db.
"""
import os
import pathlib
import threading
import types
import uuid
from dataclasses import dataclass, field

import anthropic  # importé ici, au chargement de la page : l'import peut durer de longues secondes (Windows,
                  # disque froid) et ne doit pas tomber sur la première question d'un visiteur

from telemetry.pricing import load_prices
from telemetry.store import connect
from telemetry.wrap import install, set_context, tag_step

from . import agent as A
from .guard import ReadOnlyDB

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TELEMETRY_DB = pathlib.Path(os.environ.get("AUE_DB", ROOT / "data" / "telemetry.db"))
ANALYSIS_DB = pathlib.Path(os.environ.get("AUE_ANALYSIS_DB", ROOT / "data" / "analysis.db"))

MAX_CHARS = int(os.environ.get("AGENT_MAX_CHARS", 300))
SESSION_LIMIT = int(os.environ.get("AGENT_SESSION_LIMIT", 10))
DAILY_USD = float(os.environ.get("AGENT_DAILY_USD", 0.25))
DAILY_QUESTIONS = int(os.environ.get("AGENT_DAILY_QUESTIONS", 300))
RUN_ID = "web"
VARIANT = "views"

_LOCK = threading.Lock()

MESSAGES = {
    "empty": "Type a question first.",
    "too_long": "That question is too long (limit: {max_chars} characters).",
    "session_limit": "You have reached the limit of {session_limit} questions for this session.",
    "budget": "The daily budget for this demo is used up. Come back tomorrow (UTC).",
    "error": "The agent could not answer because of a technical error. Try again in a moment.",
}


@dataclass
class Reply:
    status: str                       # ok, refused, empty, too_long, session_limit, budget, error
    text: str = ""
    queries: list = field(default_factory=list)
    cost: float = 0.0
    spent_today: float = 0.0
    questions_today: int = 0

    @property
    def used_api(self):
        return self.status in ("ok", "refused", "error")


def usage_today(conn):
    """(dollars dépensés, questions posées) aujourd'hui (jour UTC), pour les questions du site."""
    spent, n = conn.execute(
        "SELECT COALESCE(SUM(cost_usd), 0), COUNT(DISTINCT question_id) FROM calls "
        "WHERE run_id = ? AND date(ts) = date('now')", (RUN_ID,)).fetchone()
    return float(spent), int(n)


def blocked(question, asked_in_session, conn):
    """Code du blocage (sans appel à l'API) ou None si la question peut partir."""
    if not question:
        return "empty"
    if len(question) > MAX_CHARS:
        return "too_long"
    if asked_in_session >= SESSION_LIMIT:
        return "session_limit"
    spent, n = usage_today(conn)
    if spent >= DAILY_USD or n >= DAILY_QUESTIONS:
        return "budget"
    return None


_CLIENT = None


def _default_client():
    """Client Anthropic créé une seule fois (sa création coûte une ou deux secondes). Clé : ANTHROPIC_API_KEY.
    Appelé sous _LOCK ; la mesure l'enveloppe à chaque question (install), sans le modifier."""
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = anthropic.Anthropic()
    return _CLIENT


def ask_web(question, asked_in_session=0, make_client=_default_client, analysis_db=None, telemetry_db=None):
    """Pose une question à l'agent avec toutes les protections. Ne lève jamais d'exception."""
    text = (question or "").strip()
    conn = connect(analysis_db or ANALYSIS_DB)
    try:
        with _LOCK:
            why = blocked(text, asked_in_session, conn)
            spent, n = usage_today(conn)
            if why:
                msg = MESSAGES[why].format(max_chars=MAX_CHARS, session_limit=SESSION_LIMIT)
                return Reply(why, msg, spent_today=spent, questions_today=n)
            qid = uuid.uuid4().hex[:12]
            try:
                holder = types.SimpleNamespace(claude=make_client())
                install(holder, conn, load_prices())
                set_context(run_id=RUN_ID, system="analysis", question_id=qid, trial=1)
                db = ReadOnlyDB(telemetry_db or TELEMETRY_DB, A.allowed_tables(VARIANT))
                try:
                    res = A.ask(text, holder.claude, db, tag_step=tag_step,
                                system_prompt=A.build_system_prompt(VARIANT))
                finally:
                    db.close()
            except Exception:  # noqa: BLE001 - jamais de détail technique vers le visiteur
                res = None
            cost = conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM calls WHERE run_id=? AND question_id=?",
                                (RUN_ID, qid)).fetchone()[0]
            spent, n = usage_today(conn)
        if res is None or res.error or not (res.answer or res.refused):
            return Reply("error", MESSAGES["error"], cost=float(cost), spent_today=spent, questions_today=n)
        return Reply("refused" if res.refused else "ok", res.answer, queries=res.queries, cost=float(cost),
                     spent_today=spent, questions_today=n)
    finally:
        conn.close()
