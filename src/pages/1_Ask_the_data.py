"""Page « Ask the data » : l'agent d'analyse en langage naturel (lecture seule sur les mesures).

Lancée avec le tableau de bord : streamlit run src/dashboard.py  (Streamlit charge src/pages/).
Les protections de coût sont dans analysis/service.py.
"""
import os

import pandas as pd
import streamlit as st

from analysis import gate, service

st.set_page_config(page_title="Ask the data", layout="wide")

EXAMPLES = [
    "Which system has the lowest cost per success in lot_A?",
    "What share of the agent's cost comes from the grade step in agent_base2?",
    "How many calls have an unknown reasoning-token count in lot_A?",
    "Did the agent's success rate change between lot_A and agent_base2?",
]

st.title("Ask the data")
st.write(
    "Ask a question about the **measured** data (tokens, costs, successes, refusals) in plain language. "
    "An AI agent writes read-only SQL on the measurement database and answers from the result. "
    "It refuses anything that rests on assumptions (value, ROI, break-even: see the scenario section of the "
    "dashboard), anything that writes, and anything the database does not hold."
)

# clé API : secret du serveur, jamais affichée ni envoyée au navigateur
if not os.environ.get("ANTHROPIC_API_KEY"):
    try:                                   # en local : fichier .env du projet (ou du projet RAG voisin)
        from dotenv import load_dotenv
        for env in (service.ROOT / ".env", service.ROOT.parent / "Aws-Agentic-Rag" / ".env"):
            if env.exists():
                load_dotenv(env)
                break
    except ImportError:
        pass
if not os.environ.get("ANTHROPIC_API_KEY"):
    try:
        os.environ["ANTHROPIC_API_KEY"] = st.secrets["ANTHROPIC_API_KEY"]
    except Exception:  # noqa: BLE001 - pas de fichier de secrets, ou clé absente
        pass

# code d'accès : la démo appelle une API payante, donc elle reste fermée sans le code
expected = gate.configured_code(os.environ, st.secrets)
if not expected:
    st.warning("This demo is closed: no access code is configured on this server.")
    st.stop()
if not st.session_state.get("unlocked"):
    st.session_state.setdefault("tries", 0)
    st.info("This demo calls a paid API, so it is protected by an access code "
            "(ask me for it, or watch the demo video). The dashboard stays public.")
    with st.form("unlock"):
        entered = st.text_input("Access code", type="password")
        submitted = st.form_submit_button("Unlock")
    if submitted:
        ok, st.session_state["tries"], message = gate.attempt(entered, expected, st.session_state["tries"])
        if ok:
            st.session_state["unlocked"] = True
            st.rerun()
        st.error(message)
    st.stop()

if not service.TELEMETRY_DB.exists():
    st.error("The measurement database is not available on this server.")
    st.stop()
if not os.environ.get("ANTHROPIC_API_KEY"):
    st.warning("The agent is not configured on this server (no API key), so it cannot answer questions.")
    st.stop()

st.session_state.setdefault("asked", 0)
st.session_state.setdefault("question", "")

st.caption("Examples")
cols = st.columns(len(EXAMPLES))
for col, example in zip(cols, EXAMPLES):
    if col.button(example, use_container_width=True):
        st.session_state["question"] = example

with st.form("ask"):
    question = st.text_input("Your question", key="question", max_chars=service.MAX_CHARS)
    go = st.form_submit_button("Ask")

if go:
    with st.spinner("Querying the data..."):
        reply = service.ask_web(question, asked_in_session=st.session_state["asked"])
    if reply.used_api:
        st.session_state["asked"] += 1
    if reply.status == "ok":
        st.success(reply.text)
    elif reply.status == "refused":
        st.info(reply.text)
    else:
        st.warning(reply.text)
    if reply.queries:
        with st.expander("SQL used and results"):
            for i, q in enumerate(reply.queries, 1):
                st.markdown(f"**Query {i}**" + ("" if q["ok"] else " (rejected)"))
                st.code(q["sql"], language="sql")
                if q["ok"]:
                    st.dataframe(pd.DataFrame(q["result"]["rows"], columns=q["result"]["columns"]),
                                 use_container_width=True, hide_index=True)
                else:
                    st.caption(q["error"])
    if reply.used_api:
        st.caption(f"This answer cost ${reply.cost:.5f}. Today's demo budget: "
                   f"${reply.spent_today:.3f} of ${service.DAILY_USD:.2f} used.")

st.caption(
    "Answers come from a language model and can be wrong: the SQL above shows exactly what was read. "
    f"Limits: {service.MAX_CHARS} characters per question, {service.SESSION_LIMIT} questions per session, "
    "a shared daily budget. Questions are not stored with your identity."
)
