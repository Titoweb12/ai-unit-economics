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

import model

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
        "cost1000q": "Cost per 1,000 questions",
        "cost1000q_help": "All runs, successes and failures, divided by the number of runs",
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
        "cost1000q": "Coût pour 1 000 questions",
        "cost1000q_help": "Tous les passages, succès et échecs, divisés par le nombre de passages",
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
        "cost1000q": "Costo per 1.000 domande",
        "cost1000q_help": "Tutte le esecuzioni, successi e fallimenti, divise per il numero di esecuzioni",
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


SCEN = {
    "en": {
        "title": "5. Scenario (modelled, not measured)",
        "banner": "This section is a model, not a measurement. It combines the measured figures above with assumptions that you can change; the default assumptions are illustrative, not data.",
        "no_data": "The reference batches are not in this database, so no scenario can be computed.",
        "lots_used": "Measured inputs pool these batches: {lots}.",
        "meas_title": "Measured inputs (share of runs)",
        "m_runs": "Runs", "m_ans": "Answered correctly", "m_ref": "Correct refusals",
        "m_wrong": "Wrong answers delivered", "m_none": "No useful answer", "m_prod": "Production cost per question ($)",
        "assump_title": "Assumptions (change them)",
        "a_volume": "Questions per month", "a_minutes": "Minutes saved per correct answer",
        "a_hourly": "Cost of one hour of work ($)", "a_wrong": "Minutes to catch and fix a wrong answer",
        "a_refusal": "Minutes lost on a wrongful refusal", "a_judged": "Answers reviewed by a judge",
        "a_catch": "Wrong answers a judge catches", "a_fixed": "Fixed monthly cost, {system} ($)",
        "res_title": "Result per system",
        "r_gain": "Gain", "r_wrong": "Wrong answers", "r_refusal": "Wrongful refusals", "r_prod": "Production",
        "r_sup": "Supervision", "r_value": "Value per question ($)", "r_net": "Net per month ($)",
        "r_be": "Break-even (questions/month)", "never": "never",
        "chart_title": "Net per month by volume", "chart_x": "Questions per month", "chart_y": "Net per month ($)",
        "head_e": "Per question, the {agent} beats the {strict} once a wrong answer costs more than **${usd:.2f}** (about {mins:.1f} min of work).",
        "head_e_range": "Pair by pair of batches, this threshold ranges from {lo:.1f} to {hi:.1f} min: the conclusion depends on which batches are compared.",
        "head_e_none": "With these assumptions, no cost of a wrong answer makes the two systems swap places.",
        "head_x": "Monthly gains cross at **{v:,.0f} questions per month**; above it, the {winner} earns more.",
        "head_x_none": "With these assumptions, the monthly gains do not cross.",
        "formula_title": "How the value per question is computed",
        "formula": "```\nvalue per question = correct answers × gain per answer\n                   − wrong answers × (1 − reviewed × caught) × cost of a wrong answer\n                   − wrongful refusals × minutes lost\n                   − production cost − reviewed × judge cost\nnet per month      = questions × value per question − fixed cost\n```\nCorrect refusals bring no time saving: only correct answers do. Costs are measured; everything else is an assumption.",
    },
    "fr": {
        "title": "5. Scénario (modélisé, non mesuré)",
        "banner": "Cette section est un modèle, pas une mesure. Elle combine les chiffres mesurés ci-dessus avec des hypothèses que vous pouvez changer ; les hypothèses par défaut sont illustratives, ce ne sont pas des données.",
        "no_data": "Les lots de référence ne sont pas dans cette base : aucun scénario ne peut être calculé.",
        "lots_used": "Les entrées mesurées regroupent ces lots : {lots}.",
        "meas_title": "Entrées mesurées (part des passages)",
        "m_runs": "Passages", "m_ans": "Réponses correctes", "m_ref": "Refus corrects",
        "m_wrong": "Réponses fausses livrées", "m_none": "Aucune réponse utile", "m_prod": "Coût de production par question ($)",
        "assump_title": "Hypothèses (à modifier)",
        "a_volume": "Questions par mois", "a_minutes": "Minutes gagnées par réponse correcte",
        "a_hourly": "Coût d'une heure de travail ($)", "a_wrong": "Minutes pour repérer et corriger une réponse fausse",
        "a_refusal": "Minutes perdues pour un refus à tort", "a_judged": "Réponses relues par un juge",
        "a_catch": "Réponses fausses détectées par un juge", "a_fixed": "Coût fixe mensuel, {system} ($)",
        "res_title": "Résultat par système",
        "r_gain": "Gain", "r_wrong": "Réponses fausses", "r_refusal": "Refus à tort", "r_prod": "Production",
        "r_sup": "Supervision", "r_value": "Valeur par question ($)", "r_net": "Net par mois ($)",
        "r_be": "Équilibre (questions/mois)", "never": "jamais",
        "chart_title": "Net par mois selon le volume", "chart_x": "Questions par mois", "chart_y": "Net par mois ($)",
        "head_e": "Par question, {agent} vaut mieux que {strict} dès qu'une réponse fausse coûte plus de **{usd:.2f} $** (environ {mins:.1f} min de travail).",
        "head_e_range": "Couple de lots par couple de lots, ce seuil va de {lo:.1f} à {hi:.1f} min : la conclusion dépend des lots comparés.",
        "head_e_none": "Avec ces hypothèses, aucun coût de réponse fausse n'inverse l'ordre des deux systèmes.",
        "head_x": "Les gains mensuels se croisent à **{v:,.0f} questions par mois** ; au-dessus, {winner} gagne davantage.",
        "head_x_none": "Avec ces hypothèses, les gains mensuels ne se croisent pas.",
        "formula_title": "Comment la valeur par question est calculée",
        "formula": "```\nvaleur par question = réponses correctes × gain par réponse\n                    − réponses fausses × (1 − relues × détectées) × coût d'une réponse fausse\n                    − refus à tort × minutes perdues\n                    − coût de production − relues × coût du juge\nnet par mois        = questions × valeur par question − coût fixe\n```\nLes refus corrects ne font gagner aucun temps : seules les réponses correctes en font gagner. Les coûts sont mesurés ; tout le reste est une hypothèse.",
    },
    "it": {
        "title": "5. Scenario (modellato, non misurato)",
        "banner": "Questa sezione è un modello, non una misura. Combina le cifre misurate qui sopra con ipotesi che puoi modificare; le ipotesi predefinite sono illustrative, non sono dati.",
        "no_data": "I lotti di riferimento non sono in questo database: non si può calcolare alcuno scenario.",
        "lots_used": "Gli input misurati raggruppano questi lotti: {lots}.",
        "meas_title": "Input misurati (quota delle esecuzioni)",
        "m_runs": "Esecuzioni", "m_ans": "Risposte corrette", "m_ref": "Rifiuti corretti",
        "m_wrong": "Risposte sbagliate consegnate", "m_none": "Nessuna risposta utile", "m_prod": "Costo di produzione per domanda ($)",
        "assump_title": "Ipotesi (da modificare)",
        "a_volume": "Domande al mese", "a_minutes": "Minuti risparmiati per risposta corretta",
        "a_hourly": "Costo di un'ora di lavoro ($)", "a_wrong": "Minuti per individuare e correggere una risposta sbagliata",
        "a_refusal": "Minuti persi per un rifiuto errato", "a_judged": "Risposte riviste da un giudice",
        "a_catch": "Risposte sbagliate individuate da un giudice", "a_fixed": "Costo fisso mensile, {system} ($)",
        "res_title": "Risultato per sistema",
        "r_gain": "Guadagno", "r_wrong": "Risposte sbagliate", "r_refusal": "Rifiuti errati", "r_prod": "Produzione",
        "r_sup": "Supervisione", "r_value": "Valore per domanda ($)", "r_net": "Netto al mese ($)",
        "r_be": "Pareggio (domande/mese)", "never": "mai",
        "chart_title": "Netto al mese in base al volume", "chart_x": "Domande al mese", "chart_y": "Netto al mese ($)",
        "head_e": "Per domanda, {agent} vale più di {strict} quando una risposta sbagliata costa oltre **{usd:.2f} $** (circa {mins:.1f} min di lavoro).",
        "head_e_range": "Coppia di lotti per coppia di lotti, questa soglia va da {lo:.1f} a {hi:.1f} min: la conclusione dipende dai lotti confrontati.",
        "head_e_none": "Con queste ipotesi, nessun costo di una risposta sbagliata inverte l'ordine dei due sistemi.",
        "head_x": "I guadagni mensili si incrociano a **{v:,.0f} domande al mese**; oltre questa soglia {winner} guadagna di più.",
        "head_x_none": "Con queste ipotesi, i guadagni mensili non si incrociano.",
        "formula_title": "Come si calcola il valore per domanda",
        "formula": "```\nvalore per domanda = risposte corrette × guadagno per risposta\n                   − risposte sbagliate × (1 − riviste × individuate) × costo di una risposta sbagliata\n                   − rifiuti errati × minuti persi\n                   − costo di produzione − riviste × costo del giudice\nnetto al mese      = domande × valore per domanda − costo fisso\n```\nI rifiuti corretti non fanno risparmiare tempo: solo le risposte corrette lo fanno. I costi sono misurati; tutto il resto è un'ipotesi.",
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
def q(sql, params=(), mtime=0.0):  # `mtime` (sans _) fait partie de la clé de cache : un lot ajouté apparaît sans redémarrer
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        return pd.read_sql(sql, con, params=params)
    finally:
        con.close()


def query(sql, params=()):
    return q(sql, params, mtime=DB.stat().st_mtime)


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
    # lot de référence en premier, essais jetables (essai_*) à la fin, le reste par ordre chronologique
    ids = list(runs["run_id"])
    ids = [r for r in ids if not r.startswith("essai")] + [r for r in ids if r.startswith("essai")]
    run = st.selectbox(L["run_label"], ids, index=ids.index("lot_A") if "lot_A" in ids else 0, key="run_sel")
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
            "cpq": spend / n,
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
        st.metric(L["cost1000q"], f"{r['cpq'] * 1000:.3f} $", help=L["cost1000q_help"])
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

# ---------- 5. Scenario (modelled) ----------
S = SCEN[st.session_state["lang"]]
st.divider()
st.subheader(S["title"])
st.warning(S["banner"])


@st.cache_data(show_spinner=False)
def scenario_data(mtime):
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        profiles, used = model.load_profiles(con)
        singles = {(sy, r): model.measured_profile(con, r, sy) for sy, runs in used.items() for r in runs}
        return profiles, used, singles
    finally:
        con.close()


profiles, used, singles = scenario_data(DB.stat().st_mtime)
if not profiles:
    st.info(S["no_data"])
else:
    st.caption(S["lots_used"].format(lots=" · ".join(f"{SYS[sy]} = {'+'.join(r)}" for sy, r in used.items())))
    meas = pd.DataFrame(
        [{"": SYS[sy], S["m_runs"]: p.n, S["m_ans"]: p.p_answer, S["m_ref"]: p.p_refusal,
          S["m_wrong"]: p.w, S["m_none"]: p.r, S["m_prod"]: p.c} for sy, p in profiles.items()])
    st.markdown(f"**{S['meas_title']}**")
    st.dataframe(meas, hide_index=True, width="stretch", column_config={
        S["m_ans"]: st.column_config.NumberColumn(format="percent"),
        S["m_ref"]: st.column_config.NumberColumn(format="percent"),
        S["m_wrong"]: st.column_config.NumberColumn(format="percent"),
        S["m_none"]: st.column_config.NumberColumn(format="percent"),
        S["m_prod"]: st.column_config.NumberColumn(format="%.6f"),
    })

    st.markdown(f"**{S['assump_title']}**")
    c1, c2, c3, c4 = st.columns(4)
    volume = c1.select_slider(S["a_volume"], options=[100, 300, 1000, 3000, 10000, 30000, 100000],
                              value=10000, format_func=lambda v: f"{v:,}", key="a_volume")
    minutes = c2.slider(S["a_minutes"], 0.0, 30.0, 5.0, 0.5, key="a_minutes")
    hourly = c3.slider(S["a_hourly"], 10, 150, 40, 5, key="a_hourly")
    wrong_min = c4.slider(S["a_wrong"], 0, 120, 15, 1, key="a_wrong")
    c5, c6, c7 = st.columns(3)
    refusal_min = c5.slider(S["a_refusal"], 0.0, 15.0, 2.0, 0.5, key="a_refusal")
    judged = c6.select_slider(S["a_judged"], options=[0, 5, 100], value=0, format_func=lambda v: f"{v} %", key="a_judged")
    catch = c7.slider(S["a_catch"], 0, 100, 80, 5, format="%d%%", key="a_catch")
    fixed_defaults = {"naif": 200, "naif_strict": 200, "agent": 400}
    fcols = st.columns(len(profiles))
    fixed = {sy: fc.number_input(S["a_fixed"].format(system=SYS[sy]), min_value=0, value=fixed_defaults[sy],
                                 step=50, key=f"a_fixed_{sy}") for fc, sy in zip(fcols, profiles)}
    a = model.Assumptions(volume=volume, minutes_saved=minutes, hourly_cost=hourly, wrong_minutes=wrong_min,
                          refusal_minutes=refusal_min, judged_share=judged / 100, catch_rate=catch / 100,
                          fixed_cost={**model.Assumptions().fixed_cost, **fixed})

    # --- results
    st.markdown(f"**{S['res_title']}**")
    rows = []
    for sy, p in profiles.items():
        v = model.value_per_question(p, a)
        be = model.break_even_volume(p, a)
        rows.append({"": SYS[sy], S["r_gain"]: v["gain"], S["r_wrong"]: v["wrong"], S["r_refusal"]: v["refusal"],
                     S["r_prod"]: v["production"], S["r_sup"]: v["supervision"], S["r_value"]: v["total"],
                     S["r_net"]: model.monthly_net(p, a), S["r_be"]: f"{be:,.0f}" if be else S["never"]})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        k: st.column_config.NumberColumn(format="%.3f") for k in (S["r_gain"], S["r_wrong"], S["r_refusal"], S["r_prod"], S["r_sup"], S["r_value"])
    } | {S["r_net"]: st.column_config.NumberColumn(format="%,.0f")})

    # --- chart: net per month by volume
    vols = [10 ** (2 + 3 * i / 39) for i in range(40)]
    curve = pd.DataFrame([{"v": x, "net": model.monthly_net(p, a, volume=x), "Sys": SYS[sy]}
                          for sy, p in profiles.items() for x in vols])
    fig = px.line(curve, x="v", y="net", color="Sys", log_x=True, color_discrete_map=COLOR_MAP,
                  category_orders={"Sys": SYS_ORDER}, title=S["chart_title"],
                  labels={"v": S["chart_x"], "net": S["chart_y"], "Sys": L["system"]})
    fig.add_hline(y=0, line_color="#888", line_width=1)
    fig.add_vline(x=a.volume, line_dash="dot", line_color="#888")
    fig.update_layout(height=360)
    st.plotly_chart(fig, width="stretch")

    # --- headline: agent vs strict RAG
    if "agent" in profiles and "naif_strict" in profiles:
        pa, pb = profiles["agent"], profiles["naif_strict"]
        e = model.wrong_cost_breakeven(pa, pb, a)
        if e:
            st.markdown(S["head_e"].format(agent=SYS["agent"], strict=SYS["naif_strict"], usd=e, mins=e / a.hourly_cost * 60))
            pairs = [model.wrong_cost_breakeven(singles[("agent", ra)], singles[("naif_strict", rs)], a)
                     for ra in used["agent"] for rs in used["naif_strict"]]
            pairs = [x for x in pairs if x]
            if len(pairs) > 1:
                st.caption(S["head_e_range"].format(lo=min(pairs) / a.hourly_cost * 60, hi=max(pairs) / a.hourly_cost * 60))
        else:
            st.markdown(S["head_e_none"])
        cx = model.crossover(pa, pb, a)
        if cx:
            st.markdown(S["head_x"].format(v=cx[0], winner=SYS["agent"] if cx[1] else SYS["naif_strict"]))
        else:
            st.markdown(S["head_x_none"])

    with st.expander(S["formula_title"]):
        st.markdown(S["formula"])


# ---------- Limits ----------
with st.expander(L["limits_title"]):
    st.markdown("\n".join(f"- {x}" for x in L["limits"]))
