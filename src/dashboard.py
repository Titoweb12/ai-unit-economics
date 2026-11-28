"""AI Unit Economics dashboard: MEASURED layer only (EN / FR / IT).

Run:  streamlit run src/dashboard.py
Reads data/telemetry.db read-only. No assumption, no modelled value on this page.
"""
import os
import sqlite3
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
DB = Path(os.environ.get("AUE_DB", ROOT / "data" / "telemetry.db"))

SYSTEMS = ["naif", "naif_strict", "agent"]
SYS_COLORS = {"naif": "#9aa5b1", "naif_strict": "#2a7f9e", "agent": "#e07b39"}
STEP_ORDER = ["route", "rewrite", "embed", "grade", "generate", "say"]
CAUSES = ["error", "wrong_refusal", "unfaithful", "wrong_passage", "wrong_answer", "other"]
KEY = "c.run_id = o.run_id AND c.system = o.system AND c.question_id = o.question_id AND c.trial = o.trial"

TEXT = {
    "en": {
        "lang_name": "EN",
        "systems": {"naif": "Original RAG", "naif_strict": "Strict RAG", "agent": "Agent"},
        "causes": {
            "error": "Execution error", "wrong_refusal": "Wrongful refusal",
            "unfaithful": "Unfaithful answer", "wrong_passage": "Wrong passage",
            "wrong_answer": "Answered when it should refuse", "other": "Other",
        },
        "db_missing": "Database not found: {path}",
        "db_empty": "No results in the database.",
        "run_label": "Measurement batch",
        "judge_box": "Include the judge's cost in the totals",
        "judge_help": "By default the judge's cost is kept apart: it would not exist in production.",
        "title": "How much does one successful answer cost?",
        "caption": "Batch “{run}” · measured only (real tokens × dated prices) · no business value or ROI on this page.",
        "s1": "1. Key figures",
        "cost1000": "Cost per 1,000 successes",
        "success_rate": "Success rate",
        "success_help": "{ok} successes out of {n} runs",
        "wasted": "Wasted spend",
        "wasted_help": "Share of spend that went to failed runs",
        "totals": "Production: ${prod:.4f} · judge: ${judge:.4f} (+{pct:.0%} on top of production) · cost per success = spend of all runs ÷ number of successes.",
        "s2": "2. Does the result hold from one trial to the next?",
        "trial": "Trial",
        "system": "System",
        "y_success": "Success rate",
        "y_cost": "$ per 1,000 successes",
        "s2_note": "Reading: if the gap between two systems is smaller than the variation between trials for one system, this criterion cannot separate them.",
        "s3": "2b. Where does the money go?",
        "s3_axis": "Production spend ($)",
        "step": "Step",
        "calls": "Calls",
        "avg_in": "Avg input tokens",
        "cost": "Cost ($)",
        "share": "Share",
        "s4": "3. Paths taken",
        "path": "Path",
        "runs": "Runs",
        "avg_cost": "Avg cost ($)",
        "spend": "Spend ($)",
        "success_col": "Success rate",
        "path_share": "Share of spend",
        "no_paths": "No paths for this system.",
        "s4_note": "The 8 most expensive paths. A path repeating “rewrite > embed > grade” is a rewrite loop.",
        "s5": "4. Why do runs fail?",
        "failed_runs": "Failed runs",
        "cause": "Cause",
        "no_fail": "No failures in this batch.",
        "limits_title": "Limits of this measurement",
        "limits": [
            "The judge is a model of the same family as the generators (Haiku): a self-preference bias is possible.",
            "A single unsupported claim is enough to fail a run.",
            "The answer's language is recorded but does not count toward success.",
            "FAQ-style questions only; repeated trials are not independent.",
            "Cache tokens are not priced. Only Haiku and Titan are priced, at the dated prices in `config/prices.json`.",
            "Titan costs are too small to be checked against the AWS bill.",
        ],
    },
    "fr": {
        "lang_name": "FR",
        "systems": {"naif": "RAG original", "naif_strict": "RAG strict", "agent": "Agent"},
        "causes": {
            "error": "Erreur d'exécution", "wrong_refusal": "Refus à tort",
            "unfaithful": "Réponse infidèle", "wrong_passage": "Mauvais passage",
            "wrong_answer": "Réponse à tort", "other": "Autre",
        },
        "db_missing": "Base introuvable : {path}",
        "db_empty": "Aucun résultat dans la base.",
        "run_label": "Lot de mesure",
        "judge_box": "Inclure le coût du juge dans les totaux",
        "judge_help": "Par défaut, le coût du juge est séparé : il n'existerait pas en production.",
        "title": "Combien coûte une réponse réussie ?",
        "caption": "Lot « {run} » · mesuré uniquement (tokens réels × prix datés) · aucune valeur métier ni ROI sur cette page.",
        "s1": "1. Chiffres clés",
        "cost1000": "Coût pour 1 000 succès",
        "success_rate": "Taux de succès",
        "success_help": "{ok} succès sur {n} passages",
        "wasted": "Dépense gaspillée",
        "wasted_help": "Part de la dépense consacrée à des passages en échec",
        "totals": "Production : {prod:.4f} $ · juge : {judge:.4f} $ (+{pct:.0%} par rapport à la production) · coût par succès = dépense de tous les passages ÷ nombre de succès.",
        "s2": "2. Le résultat tient-il d'un essai à l'autre ?",
        "trial": "Essai",
        "system": "Système",
        "y_success": "Taux de succès",
        "y_cost": "$ pour 1 000 succès",
        "s2_note": "Lecture : si l'écart entre deux systèmes est plus petit que la variation d'un essai à l'autre pour un même système, ce critère ne les départage pas.",
        "s3": "2b. Où va l'argent ?",
        "s3_axis": "Dépense de production ($)",
        "step": "Étape",
        "calls": "Appels",
        "avg_in": "Tokens d'entrée moyens",
        "cost": "Coût ($)",
        "share": "Part",
        "s4": "3. Les chemins suivis",
        "path": "Chemin",
        "runs": "Passages",
        "avg_cost": "Coût moyen ($)",
        "spend": "Dépense ($)",
        "success_col": "Taux de succès",
        "path_share": "Part de la dépense",
        "no_paths": "Pas de chemins pour ce système.",
        "s4_note": "Les 8 chemins les plus chers. Un chemin qui répète « rewrite > embed > grade » est une boucle de reformulation.",
        "s5": "4. Pourquoi les échecs ?",
        "failed_runs": "Passages en échec",
        "cause": "Cause",
        "no_fail": "Aucun échec dans ce lot.",
        "limits_title": "Limites de cette mesure",
        "limits": [
            "Le juge est un modèle de la même famille que les générateurs (Haiku) : un biais d'auto-préférence est possible.",
            "Un seul énoncé non soutenu suffit à faire échouer un passage.",
            "La langue de la réponse est enregistrée mais ne compte pas dans le succès.",
            "Questions de type FAQ uniquement ; les essais répétés ne sont pas indépendants.",
            "Les tokens du cache ne sont pas valorisés. Seuls Haiku et Titan sont chiffrés, aux prix datés de `config/prices.json`.",
            "Les coûts Titan sont trop faibles pour être vérifiés sur la facture AWS.",
        ],
    },
    "it": {
        "lang_name": "IT",
        "systems": {"naif": "RAG originale", "naif_strict": "RAG strict", "agent": "Agente"},
        "causes": {
            "error": "Errore di esecuzione", "wrong_refusal": "Rifiuto errato",
            "unfaithful": "Risposta infedele", "wrong_passage": "Passaggio sbagliato",
            "wrong_answer": "Risposta data a torto", "other": "Altro",
        },
        "db_missing": "Database non trovato: {path}",
        "db_empty": "Nessun risultato nel database.",
        "run_label": "Lotto di misura",
        "judge_box": "Includere il costo del giudice nei totali",
        "judge_help": "Di default il costo del giudice è separato: in produzione non esisterebbe.",
        "title": "Quanto costa una risposta riuscita?",
        "caption": "Lotto «{run}» · solo misurato (token reali × prezzi datati) · nessun valore di business né ROI in questa pagina.",
        "s1": "1. Cifre chiave",
        "cost1000": "Costo per 1.000 successi",
        "success_rate": "Tasso di successo",
        "success_help": "{ok} successi su {n} esecuzioni",
        "wasted": "Spesa sprecata",
        "wasted_help": "Quota della spesa andata a esecuzioni fallite",
        "totals": "Produzione: {prod:.4f} $ · giudice: {judge:.4f} $ (+{pct:.0%} rispetto alla produzione) · costo per successo = spesa di tutte le esecuzioni ÷ numero di successi.",
        "s2": "2. Il risultato regge da una prova all'altra?",
        "trial": "Prova",
        "system": "Sistema",
        "y_success": "Tasso di successo",
        "y_cost": "$ per 1.000 successi",
        "s2_note": "Lettura: se il divario tra due sistemi è più piccolo della variazione tra prove di uno stesso sistema, questo criterio non li distingue.",
        "s3": "2b. Dove vanno i soldi?",
        "s3_axis": "Spesa di produzione ($)",
        "step": "Fase",
        "calls": "Chiamate",
        "avg_in": "Token in ingresso medi",
        "cost": "Costo ($)",
        "share": "Quota",
        "s4": "3. Percorsi seguiti",
        "path": "Percorso",
        "runs": "Esecuzioni",
        "avg_cost": "Costo medio ($)",
        "spend": "Spesa ($)",
        "success_col": "Tasso di successo",
        "path_share": "Quota della spesa",
        "no_paths": "Nessun percorso per questo sistema.",
        "s4_note": "I 8 percorsi più costosi. Un percorso che ripete «rewrite > embed > grade» è un ciclo di riformulazione.",
        "s5": "4. Perché falliscono le esecuzioni?",
        "failed_runs": "Esecuzioni fallite",
        "cause": "Causa",
        "no_fail": "Nessun fallimento in questo lotto.",
        "limits_title": "Limiti di questa misura",
        "limits": [
            "Il giudice è un modello della stessa famiglia dei generatori (Haiku): è possibile un bias di auto-preferenza.",
            "Basta una sola affermazione non supportata per far fallire un'esecuzione.",
            "La lingua della risposta è registrata ma non conta per il successo.",
            "Solo domande in stile FAQ; le prove ripetute non sono indipendenti.",
            "I token della cache non sono valorizzati. Solo Haiku e Titan hanno un prezzo, ai prezzi datati di `config/prices.json`.",
            "I costi di Titan sono troppo bassi per essere verificati sulla fattura AWS.",
        ],
    },
}

st.set_page_config(page_title="AI Unit Economics", layout="wide")

# ---------- language switch (button row at the top of the page) ----------
if "lang" not in st.session_state:
    st.session_state["lang"] = "en"
_, switch_col = st.columns([5, 1])
with switch_col:
    st.radio(
        "Language", list(TEXT), key="lang", horizontal=True,
        format_func=lambda k: TEXT[k]["lang_name"], label_visibility="collapsed",
    )
L = TEXT[st.session_state["lang"]]
SYS = L["systems"]


@st.cache_data(show_spinner=False)
def q(sql, params=(), _mtime=0.0):
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        return pd.read_sql(sql, con, params=params)
    finally:
        con.close()


def query(sql, params=()):
    return q(sql, params, _mtime=DB.stat().st_mtime)


def named(df):
    df = df.copy()
    df["Sys"] = df["system"].map(SYS)
    return df


COLOR_MAP = {SYS[s]: SYS_COLORS[s] for s in SYSTEMS}
SYS_ORDER = [SYS[s] for s in SYSTEMS]

if not DB.exists():
    st.error(L["db_missing"].format(path=DB))
    st.stop()

runs = query("SELECT run_id, COUNT(*) AS n FROM outcomes GROUP BY run_id ORDER BY MIN(ts)")
if runs.empty:
    st.warning(L["db_empty"])
    st.stop()

with st.sidebar:
    run = st.selectbox(L["run_label"], runs["run_id"], index=len(runs) - 1)
    show_judge = st.checkbox(L["judge_box"], value=False)
    st.caption(L["judge_help"])

st.title(L["title"])
st.caption(L["caption"].format(run=run))

# ---------- base data: one cost per run (question x trial x system) ----------
passes = query(
    f"""
    SELECT o.system, o.trial, o.question_id, o.qtype, v.success,
           COALESCE(SUM(CASE WHEN c.step != 'judge' THEN c.cost_usd END), 0) AS prod_cost,
           COALESCE(SUM(CASE WHEN c.step  = 'judge' THEN c.cost_usd END), 0) AS judge_cost
    FROM outcomes o
    JOIN v_outcomes v ON v.run_id=o.run_id AND v.system=o.system
                     AND v.question_id=o.question_id AND v.trial=o.trial
    LEFT JOIN calls c ON {KEY}
    WHERE o.run_id = ?
    GROUP BY o.system, o.trial, o.question_id
    """,
    (run,),
)
passes["total_cost"] = passes["prod_cost"] + (passes["judge_cost"] if show_judge else 0)


def summarize(g):
    n, ok = len(g), int(g["success"].sum())
    spend = g["total_cost"].sum()
    return pd.Series(
        {
            "n": n,
            "ok": ok,
            "rate": ok / n,
            "spend": spend,
            "cps": spend / ok if ok else None,
            "wasted": g.loc[g["success"] == 0, "total_cost"].sum() / spend if spend else 0,
        }
    )


by_sys = passes.groupby("system").apply(summarize, include_groups=False).reindex(SYSTEMS).dropna(how="all")

# ---------- 1. Key figures ----------
st.subheader(L["s1"])
cols = st.columns(len(by_sys))
for col, (system, r) in zip(cols, by_sys.iterrows()):
    with col:
        st.markdown(f"**{SYS[system]}**")
        st.metric(L["cost1000"], f"{r['cps'] * 1000:.3f} $")
        st.metric(L["success_rate"], f"{r['rate']:.0%}", help=L["success_help"].format(ok=int(r["ok"]), n=int(r["n"])))
        st.metric(L["wasted"], f"{r['wasted']:.0%}", help=L["wasted_help"])

tot = passes["prod_cost"].sum()
jud = passes["judge_cost"].sum()
st.caption(L["totals"].format(prod=tot, judge=jud, pct=jud / tot if tot else 0))

# ---------- 2. Variation across trials ----------
st.subheader(L["s2"])
by_trial = named(passes.groupby(["system", "trial"]).apply(summarize, include_groups=False).reset_index())
by_trial["cost1000"] = by_trial["cps"] * 1000
c1, c2 = st.columns(2)
with c1:
    fig = px.line(by_trial, x="trial", y="rate", color="Sys", markers=True,
                  color_discrete_map=COLOR_MAP, category_orders={"Sys": SYS_ORDER})
    fig.update_layout(yaxis_tickformat=".0%", yaxis_title=L["y_success"], xaxis_title=L["trial"],
                      xaxis_dtick=1, legend_title_text=L["system"], height=330)
    st.plotly_chart(fig, width="stretch")
with c2:
    fig = px.line(by_trial, x="trial", y="cost1000", color="Sys", markers=True,
                  color_discrete_map=COLOR_MAP, category_orders={"Sys": SYS_ORDER})
    fig.update_layout(yaxis_title=L["y_cost"], xaxis_title=L["trial"], xaxis_dtick=1,
                      legend_title_text=L["system"], height=330)
    st.plotly_chart(fig, width="stretch")
st.caption(L["s2_note"])

# ---------- 2b. Cost per step ----------
st.subheader(L["s3"])
steps = query(
    f"""
    SELECT c.system, c.step, SUM(c.cost_usd) AS cost, COUNT(*) AS calls,
           AVG(c.input_tokens) AS avg_in
    FROM calls c JOIN outcomes o ON {KEY}
    WHERE c.run_id = ? AND c.step != 'judge'
    GROUP BY c.system, c.step
    """,
    (run,),
)
steps["part"] = steps["cost"] / steps.groupby("system")["cost"].transform("sum")
steps = named(steps)
fig = px.bar(
    steps, x="cost", y="Sys", color="step", orientation="h", barmode="stack",
    category_orders={"step": STEP_ORDER, "Sys": SYS_ORDER},
    labels={"cost": L["s3_axis"], "step": L["step"], "Sys": L["system"]},
    color_discrete_sequence=["#6b8f71", "#c9a227", "#9aa5b1", "#e07b39", "#2a7f9e", "#b5838d"],
)
fig.update_layout(height=300)
st.plotly_chart(fig, width="stretch")
show = steps.sort_values(["system", "cost"], ascending=[True, False])[
    ["Sys", "step", "calls", "avg_in", "cost", "part"]
].rename(columns={"Sys": L["system"], "step": L["step"], "calls": L["calls"],
                  "avg_in": L["avg_in"], "cost": L["cost"], "part": L["share"]})
st.dataframe(
    show, hide_index=True, width="stretch",
    column_config={
        L["avg_in"]: st.column_config.NumberColumn(format="%.0f"),
        L["cost"]: st.column_config.NumberColumn(format="%.5f"),
        L["share"]: st.column_config.NumberColumn(format="percent"),
    },
)

# ---------- 3. Paths ----------
st.subheader(L["s4"])
path_sys = st.radio(L["system"], SYSTEMS, format_func=SYS.get, horizontal=True, index=len(SYSTEMS) - 1)
paths = query(
    f"""
    WITH ordered AS (
        SELECT c.system, c.trial, c.question_id, c.step, c.cost_usd
        FROM calls c JOIN outcomes o ON {KEY}
        WHERE c.run_id = ? AND c.system = ? AND c.step != 'judge'
        ORDER BY c.id
    ), p AS (
        SELECT system, trial, question_id, group_concat(step, ' > ') AS path, SUM(cost_usd) AS cost
        FROM ordered GROUP BY system, trial, question_id
    )
    SELECT p.path, COUNT(*) AS runs, AVG(p.cost) AS avg_cost, SUM(p.cost) AS spend,
           AVG(v.success) AS rate
    FROM p JOIN v_outcomes v ON v.run_id = ? AND v.system = p.system
                            AND v.question_id = p.question_id AND v.trial = p.trial
    GROUP BY p.path ORDER BY spend DESC LIMIT 8
    """,
    (run, path_sys, run),
)
if paths.empty:
    st.info(L["no_paths"])
else:
    paths["part"] = paths["spend"] / paths["spend"].sum()
    st.dataframe(
        paths.rename(columns={"path": L["path"], "runs": L["runs"], "avg_cost": L["avg_cost"],
                              "spend": L["spend"], "rate": L["success_col"], "part": L["path_share"]}),
        hide_index=True, width="stretch",
        column_config={
            L["avg_cost"]: st.column_config.NumberColumn(format="%.6f"),
            L["spend"]: st.column_config.NumberColumn(format="%.4f"),
            L["success_col"]: st.column_config.NumberColumn(format="percent"),
            L["path_share"]: st.column_config.NumberColumn(format="percent"),
        },
    )
    st.caption(L["s4_note"])

# ---------- 4. Failure causes ----------
st.subheader(L["s5"])
fails = query(
    """
    SELECT system,
      CASE
        WHEN error IS NOT NULL THEN 'error'
        WHEN expect_answer = 1 AND refused = 1 THEN 'wrong_refusal'
        WHEN expect_answer = 1 AND unsupported > 0 THEN 'unfaithful'
        WHEN expect_answer = 1 AND COALESCE(hit_used, 1) = 0 THEN 'wrong_passage'
        WHEN expect_answer = 0 AND refused = 0 THEN 'wrong_answer'
        ELSE 'other'
      END AS cause, COUNT(*) AS n
    FROM v_outcomes WHERE run_id = ? AND success = 0
    GROUP BY system, cause
    """,
    (run,),
)
if fails.empty:
    st.success(L["no_fail"])
else:
    fails = named(fails)
    fails["cause_name"] = fails["cause"].map(L["causes"])
    fig = px.bar(
        fails, x="n", y="Sys", color="cause_name", orientation="h", barmode="stack",
        category_orders={"Sys": SYS_ORDER, "cause_name": [L["causes"][c] for c in CAUSES]},
        labels={"n": L["failed_runs"], "cause_name": L["cause"], "Sys": L["system"]},
        color_discrete_sequence=["#b5838d", "#e07b39", "#c9a227", "#2a7f9e", "#6b8f71", "#9aa5b1"],
    )
    fig.update_layout(height=300)
    st.plotly_chart(fig, width="stretch")

# ---------- Limits ----------
with st.expander(L["limits_title"]):
    st.markdown("\n".join(f"- {x}" for x in L["limits"]))
