# AI Unit Economics

**How much does one successful answer cost, failures and refusals included, and from what volume and success rate does a RAG or an agent pay for itself?**

This project measures what two AI approaches really cost per answer, then models when they pay for themselves. A natural-language analysis agent then answers questions about the measured data (see [Analysis agent](#analysis-agent-asking-the-measured-data-in-plain-language)). The project keeps two layers strictly apart:

- **Measured**: tokens, cost, success, wasted spend, reconciled against the provider's billing console.
- **Modelled** (see [Modelled layer](#modelled-layer)): value, ROI and break-even, built on explicit, adjustable assumptions. Illustrative, never presented as data.

**Live demo:** [dashboard and "Ask the data" page](https://ai-unit-economics-v3fvhgty3cykupbgjry9xm.streamlit.app/). The dashboard is public. The "Ask the data" page calls a paid API, so it asks for an access code: it is available on request (see [Deployment](#deployment)).

## The three systems compared

| System | What it is |
|---|---|
| **Original RAG** | Rewrites the question as an English search query, retrieves the top 5 passages, generates an answer with citations. |
| **Strict RAG** | The same pipeline, with the generation prompt used by the agent. It isolates the effect of the prompt from the effect of the agent's architecture. |
| **Agent** | A LangGraph agent: routes the question (off-topic questions get a polite refusal), rewrites it, retrieves passages and *grades* them. If they are not relevant it loops back to rewrite, at most 2 times, then answers "I don't know". Otherwise it generates the answer. |

All three come from my previous project, [AWS-Agentic-Rag](https://github.com/Titoweb12/Aws-Agentic-Rag), which is left untouched: the measurement wraps its model clients from outside.

## Headline result

![Key figures for the three systems](docs/dashboard-key-figures.png)

80 questions × 3 trials × 3 systems = 720 runs, about 3,500 model calls, $0.61 in total (judge included).

| | Original RAG | Strict RAG | Agent |
|---|---|---|---|
| Success rate | 76 % | 89 % | 88 % |
| Cost per 1,000 successes | $0.64 | $0.57 | $0.92 |
| Share of spend wasted on failed runs | 29 % | 13 % | 21 % |

- Success includes failures and refusals: a wrong refusal or an unsupported claim counts as a failure, and its cost stays in the numerator.
- The agent is not measurably better than the strict RAG on success rate (the gap is smaller than the variation between trials) but costs about 1.6× more per success. It does fail differently: see the [Modelled layer](#modelled-layer) for wrong answers delivered versus no useful answer.
- Cost reconciliation: tokens match the provider console exactly (3,176,109); cost is $0.622 computed against $0.62 displayed (the console rounds to the cent).

## How success and cost are defined

**Success** (defined once, in the SQL view `v_outcomes`):
- For a question that has an answer: an answer is given, the judge finds **0 unsupported claims**, and the expected passage was among those used (when the question has one).
- For a question that should be refused (no answer in the corpus, or off-topic): the system refuses.
- An execution error is a failure. The answer's language is recorded but is not part of success.

**Cost of a call** = (input tokens × input price + output tokens × output price) / 1,000,000, using the token counts returned by the provider. Prices are in `config/prices.json`, dated 2026-11-02: Claude Haiku 5.5 at $0.10 / $0.50 per million input / output tokens, Titan Text Embeddings V2 at $0.20 per million input tokens. A missing price gives no cost, never a silent zero. Cache tokens are recorded but not priced.

**Cost per success** = production spend of *all* runs, successes and failures, divided by the number of successes.
**Cost per question** = production spend of *all* runs, successes and failures, divided by the number of runs. It is the basic unit: cost per success = cost per question / success rate.

**Refusal rate** = share of runs where the system declines to answer. A refusal is correct when the question has no answer in the corpus or is off-topic, and wrongful when it does have one; only the second counts as a failure. The dashboard shows the wrongful refusals among the failure causes (section 4) and the correct ones in the modelled scenario (section 5).

**Wasted spend** = production spend of failed runs / total production spend. The two are linked: cost per success = average cost of a successful answer / (1 − wasted share).

**The judge** (an LLM that checks each answer against the passages it was given) exists only for evaluation. Its cost is reported separately from production cost: here it adds about 41 % on top of production spend. It uses the same model family as the generators, which can bias it in their favour.

## How it was measured

**Telemetry.** Every model call is logged to SQLite (`data/telemetry.db`): one row with the system, question, trial, step (route, rewrite, embed, grade, generate, say, judge), model, token counts (including hidden reasoning tokens when the provider reports them), latency, cost and status. A thin wrapper replaces the model clients of the RAG project *after* import, so the original code is not modified. Anthropic token counts come from the response's `usage` field; Bedrock (Titan) input tokens come from the response header, which leaves the response body untouched.

**Questions and trials.** 80 questions (50 main, 12 multilingual, 18 held out): 74 have an answer in the corpus, 2 have none, 4 are off-topic. Each question is run 3 times per system, 720 runs in total. The 3 trials show how much results move between identical runs, since model outputs vary. They are not independent samples, so the spread between trials is a rough indicator, not a confidence interval.

**Quality scoring.** A judge model scores each answer during the same run, and only its verdict is stored (refused or not, number of unsupported claims, language), never the answer text. The expected-passage check is plain code, not an LLM call.

**Failures.** Runs that crash count as failures. In this batch one run failed on a validation error (an invalid request to the embedding model, most likely from an empty rewritten query) and was kept as a genuine failure. No infrastructure error (timeout, overload) occurred.

**Reconciliation with billing.** Two checks against the provider console, which counts everything billed to the API key:

- *25 November 2026* (first full batch): 3,176,109 Anthropic tokens recorded and 3,176,109 on the console, identical; $0.622 computed vs $0.62 displayed (the console rounds to the cent).
- *28 November 2026* (four later batches, reasoning tokens included): 3,637,470 tokens and $0.684 recorded vs 3,674,050 tokens and $0.69 on the console, a gap of 36,580 tokens (1.0 %). The gap is consistent with two diagnostic scripts that call the API without logging: the console's hourly breakdown shows an isolated 10,933-token hour matching the first one (estimated at about 11,000 tokens), and the remainder matches the second (estimated at about 25,000). This was not verified call by call.

Titan costs only a few cents over several hundred calls, too small to check against the AWS bill.

## Experiments

Each experiment compares one change of the agent against a reference batch of 240 runs (80 questions × 3 trials). The hypotheses and their thresholds were written down before each run and never changed afterwards.

| Experiment | Hypotheses | Result |
|---|---|---|
| **Reproducibility.** The same agent measured twice. | – | Success 87.5 % vs 86.2 %, cost per success −1.3 %. Success per trial ranges from 83.8 % to 90.0 %: this is the noise a variant has to beat. |
| **Grade sees only 300 characters per passage.** | Grade input −30 %; success loss ≤ 4 points; wrongful refusals ≤ 22. | All three refuted. Grade input −25 %, but success −10 points, wrongful refusals 16 → 32, cost per success **+16 %**: the grader needs the full text, and the extra rewrite loops cost more than the shorter prompt saves. |
| **Low reasoning effort on the grading step.** | Grade output −50 %; success loss ≤ 4 points; wrongful refusals ≤ 22; cost per success −8 %. | Two confirmed (success 86.2 % → 87.9 %, wrongful refusals 16 → 16), two refuted: grade output −27 %, cost per success **−7.0 %**, one point short of the threshold. |

**What the measurements also showed.** The models reason before answering, and that reasoning is billed as output tokens. Recording it separately showed that hidden reasoning is about 37 % of the agent's production cost, and that 90 % of what the grading step outputs is reasoning, for a visible answer of about 30 tokens. Asking for a lower effort reduced the reasoning of that step by about 30 %, not more: the model keeps reasoning on the cases it finds hard.

## Modelled layer

Everything above is measured. This section is a **model**: it combines the measured costs and outcomes with assumptions you can change. The default assumptions are illustrative, not data.

**What is measured and reused.** For each system, the share of runs that end as a correct answer, a correct refusal, a wrong answer delivered, or no useful answer, plus the production cost per run. The reference batches are pooled: `lot_A` for the three systems, plus `strict_base2` and `agent_base2` (480 runs each for the strict RAG and the agent, 240 for the original RAG).

**What is assumed** (all adjustable in the dashboard): questions per month (10,000), minutes saved per correct answer (5), cost of an hour of work ($40), minutes lost to catch and fix a wrong answer (15) or to a wrongful refusal (2), share of answers reviewed by a judge (0 / 5 / 100 %), and a fixed monthly cost per system ($200 / $200 / $400).

```
value per question = correct answers × gain per answer
                   − wrong answers × (1 − reviewed × caught) × cost of a wrong answer
                   − wrongful refusals × minutes lost
                   − production cost − reviewed × judge cost
net per month      = questions × value per question − fixed cost
```

With the default assumptions:

| | Original RAG | Strict RAG | Agent |
|---|---|---|---|
| Correct answers | 69.6 % | 82.1 % | 79.4 % |
| Wrong answers delivered | 21.7 % | 11.0 % | 6.5 % |
| No useful answer | 2.5 % | 1.2 % | 6.7 % |
| Break-even (questions / month) | 1,681 | 124 | 209 |

![Modelled scenario: value per question, break-even and crossover, agent vs strict RAG](docs/scenario.png)

*Section 5 of the dashboard. Modelled, not measured: only the production costs come from the database.*

**How to read it.** The agent delivers about 40 % fewer wrong answers than the strict RAG (6.5 % vs 11.0 %), but gives more "no useful answer". Per question it beats the strict RAG once a wrong answer costs more than about $3.55 (5.3 min of work); between pairs of batches this threshold ranges from 2.6 to 11.2 min. Below that cost the strict RAG wins, above it the agent does. The conclusion therefore rests on an assumption (what a wrong answer costs), not on a measurement.

## Analysis agent: asking the measured data in plain language

A small agent answers questions such as *"What did the grade step cost in agent_base2?"* from the **measured** layer only. It runs read-only SQL on `telemetry.db` and answers from the result. It refuses anything that rests on assumptions (ROI, break-even: those belong to the Scenario section), anything that writes, and anything the database does not hold (the text of questions or answers).

- **Model:** Claude Haiku 5.5, about **0.0007 $ per question** (measured by the same telemetry wrapper as everything else; logged to a separate `analysis.db` so the measured data stays untouched).
- **Guard (`src/analysis/guard.py`):** read-only connection, a single `SELECT`/`WITH`, a table and function allowlist enforced by SQLite's authorizer, 200 rows maximum, 5 s timeout. 27 checks attack it.
- **Loop:** at most 3 queries per question; the model sees the error message and corrects itself.
- **Two ways to give it the data**, compared in the evaluation: *views*, three temporary SQL views built on `v_outcomes` (`v_pass` per run, `v_run_system` per batch and system with cost per question, cost per success, wasted share and refusal rates, `v_step` per step; created per connection, never stored in the database), or *raw tables* only (`calls`, `outcomes`, `v_outcomes`).

### How it was evaluated

34 reference questions (counts, costs, success, steps, comparisons, 12 of 34 must be refused), each with a hand-written gold SQL whose answer is frozen in `tests/reference_answers.json`. Each question is asked 3 times (102 passes per run). Scoring rules and two hypotheses were written **before** the first run:

- **H1:** with the metric views, accuracy is at least 10 points above the same agent on raw tables.
- **H2:** with the views, cost per correct answer is lower.

The first scoring rule (v1) compared the shape of the last SQL result. After reading the failures it turned out too brittle (49.54 % vs 0.4954, a list instead of a total). A second rule (**v2**) was written and dated **before** the next runs: an answer is correct if its sentence contains every expected value **and** each value appears in the result of at least one successful query (the value was read, not computed in the model's head). Both rules are reported. v2 was audited on 15 random passes that v1 rejected and v2 accepted: all 15 were genuinely correct (0 false positives; with 15 samples this cannot exclude up to ~18 %).

| Run | Prompt | Views, v2 | Raw tables, v2 |
|---|---|---|---|
| 34 questions, first run (v1 rule only) | original | 62/102 (60.8 %, v1) | 66/102 (64.7 %, v1) |
| 34 questions | original | 88/102 (86.3 %) | 93/102 (91.2 %) |
| 34 questions | + "SQL does the arithmetic" | **96/102 (94.1 %)** | **97/102 (95.1 %)** |
| 10 held-out questions, written before the prompt change | original | 15/30 (50.0 %) | 27/30 (90.0 %) |
| 10 held-out questions | + "SQL does the arithmetic" | **26/30 (86.7 %)** | 27/30 (90.0 %) |

### What it showed

- **H1 is refuted.** The views never beat raw tables on accuracy (+1.0, −4.9, −1.0 points on the three comparisons of the 34 questions, −3.3 on the held-out set). The gaps are inside the run-to-run noise of about ±3 points.
- **H2 is borderline.** Cost per correct answer is 3.9 % lower with views on the 34 questions (0.000749 $ vs 0.000779 $) and 6.7 % higher on the held-out set.
- **The real finding is the prompt.** Most failures were the model adding or dividing numbers *in its head* (a total of three per-system rows, a percentage). The numbers were often right, but unchecked. Two generic rules (let SQL do all arithmetic; answer with one query returning the single figure asked) raised the views from 86.3 % to 94.1 % and from 50 % to 86.7 % on questions never used to tune the prompt. Raw tables barely moved because they already let the model write `SUM(...)`.
- **A design lesson for the views:** they are per system and per step, with no total per batch, which pushes the agent towards mental sums. A per-batch view would have avoided most of those failures.
- **The cost of getting the prompt right was small:** the whole experiment (10 runs, 732 agent answers) cost about $0.50.

### Limits, stated plainly

- The held-out set was written knowing the failure mode, so it is not a neutral test; it shows the fix generalises, not that the agent is generally correct.
- Q108 ("which system produced the most output tokens?") is ambiguous: the reference counts all calls including the judge, the agent excludes the judge, which follows the project's convention. Three passes per variant fail because of the reference, not the agent. Scores are published as frozen.
- Q6 fails by form in v2: the agent writes "un seul appel" in words and the check looks for the digit 1. Small numbers (0, 1) are checked weakly.
- 34 questions × 3 trials is a small sample, and questions are not independent; treat differences of a few points as noise.
- The agent is not trusted for money decisions: refusing every ROI or break-even question is by design.

## Limits

- **The judge is Haiku, the same family as the generators**, which can favour them. One unsupported claim is enough to fail an answer, which is strict. "Wrong answer" in the modelled layer means a judge-found unsupported claim.
- **Small and narrow**: 80 FAQ-style questions, 3 non-independent trials. Differences smaller than the spread between trials (for example agent vs strict RAG on success rate) are not conclusions.
- **Language is not part of success**, although it is recorded.
- **Reasoning tokens are included in all costs** (the models reason before answering and this is billed as output). They are recorded separately only from the second agent batch onwards, so the first batch cannot be broken down.
- **Partial cost coverage**: only Haiku 5.5 and Titan at the dated prices; cache tokens are not priced; the judge is excluded from production cost.
- **The modelled layer rests on illustrative assumptions.** Value, ROI and break-even depend on the minutes saved and the cost of a wrong answer, which are not measured. The strict RAG and agent figures pool two batches each, and the threshold between them moves a lot from one pair of batches to another.

## Dashboard

The dashboard has an English / French / Italian switch (top right). Sections 1 to 4 are measured and follow the run selected in the sidebar; section 5 is the modelled scenario.

![Success rate and cost per 1,000 successes across the three trials](docs/dashboard-trials.png)

![Where the money goes, per step and per system](docs/dashboard-costs.png)

## Run it

**Dashboard** (needs only `requirements.txt`):

```bash
pip install -r requirements.txt
streamlit run src/dashboard.py
```

The working database is not stored in the repository (`data/` is git-ignored). A fresh clone can still display everything from the public snapshot `snapshot/telemetry.db` (no question text, keys or account data), by pointing the dashboard at it:

```bash
AUE_DB=snapshot/telemetry.db streamlit run src/dashboard.py          # Linux, macOS, Git Bash
$env:AUE_DB="snapshot/telemetry.db"; streamlit run src/dashboard.py   # PowerShell
```

The "Ask the data" page also needs an Anthropic key and an access code, both in a git-ignored `.env` (`ANTHROPIC_API_KEY`, `AGENT_ACCESS_CODE`). Without an access code the page stays closed on purpose. The snapshot is rebuilt with `python -X utf8 src/make_snapshot.py`, which lists every long text value for review before you commit it.

**New measurement** (needs `requirements-measure.txt`, an Anthropic key, AWS access to Bedrock, and the RAG project cloned in a sibling folder named `Aws-Agentic-Rag`, with its `.env`):

```bash
pip install -r requirements-measure.txt
python -X utf8 src/run_measure.py --set all --trials 3 --run-id lot_A
```

The full batch (720 runs) cost about $0.61. Use `--n 5` to try five questions per set first. Re-running the same `--run-id` skips runs already stored, so an interrupted batch can resume.

**Text report** (read-only):

```bash
python -X utf8 src/report.py lot_A --day 2026-11-25
```

**Modelled layer** (read-only) and its checks:

```bash
python -X utf8 src/model.py
python -X utf8 tests/check_model.py
```

**Compare a variant with its reference batch**, against hypotheses written beforehand:

```bash
python -X utf8 src/compare.py agent_base2 agent_effort_low --hyp effort_low
```

**Analysis agent** (needs an Anthropic key; answers are logged to `data/analysis.db`, never to `telemetry.db`):

```bash
python -X utf8 src/analysis/ask.py "What share of the agent's cost comes from the grade step in agent_base2?" --show
python -X utf8 src/run_analysis.py --variant views --trials 3 --run-id my_run     # 34 reference questions
python -X utf8 src/run_analysis.py --set heldout --variant raw --trials 3 --run-id my_run_raw
python -X utf8 src/run_analysis.py --compare my_run my_run_raw                    # H1 / H2, both scoring rules
python -X utf8 src/run_analysis.py --failures my_run                              # what the agent got wrong
python -X utf8 tests/check_metrics.py && python -X utf8 tests/check_guard.py && python -X utf8 tests/check_agent.py && python -X utf8 tests/check_evaluate.py
python -X utf8 tests/check_service.py && python -X utf8 tests/check_gate.py                  # web page protections and access code
```

A full run of the 34 questions costs about $0.07.

## Deployment

| Where | What | Cost |
|---|---|---|
| Streamlit Community Cloud | Permanent public demo: dashboard plus the "Ask the data" page, started from `src/dashboard.py` | free |
| Docker + Docker Compose (tested locally) | The same app in an image, behind a Caddy reverse proxy that handles HTTPS | free locally |

How it is put together:

- **The measurements are a frozen snapshot.** `src/make_snapshot.py` copies `data/telemetry.db` to `snapshot/telemetry.db` after checking that it holds only the expected tables and columns, and prints every long text value for review before anything is published. No question, answer or prompt text is in it. The deployed app reads it read-only (`AUE_DB`).
- **The agent's own log is separate.** Each question asked on the site is logged to `analysis.db`; the daily budget is computed from it. In the Docker setup it lives on a named volume and survives restarts and rebuilds. On Streamlit Community Cloud the disk is ephemeral, so that daily counter resets when the app restarts.
- **The money is capped outside the code.** The demo uses its own API key, created in a dedicated workspace with a monthly spend limit of $2. The in-app limits (300 characters per question, 10 questions per session, $0.25 and 300 questions per day, one question at a time) are a first layer, not the guarantee.
- **Secrets never enter the repository or the image.** The API key and the access code come from environment variables or the host's secrets store. A missing access code leaves the page closed.

Run the containers locally (needs Docker and a `.env` with `ANTHROPIC_API_KEY` and `AGENT_ACCESS_CODE`):

```
docker compose up -d --build     # app + Caddy, https://localhost
docker compose down              # stop (volumes are kept)
```

Measured once on the local container (`docker stats`, after a few questions): about 205 MiB of memory. This is one reading at low load, not a capacity test. A short-lived deployment on an AWS EC2 instance is planned; it is not part of what is running today.

## Repository layout

```
config/prices.json        dated model prices
src/telemetry/            pricing, SQLite store, client wrapper, variants
src/run_measure.py        runs the three systems and the judge
src/report.py             SQL report and billing reconciliation
src/compare.py            variant vs reference, with pre-registered hypotheses
src/model.py              modelled layer: value, break-even, crossover
src/dashboard.py          Streamlit dashboard (measured + modelled)
src/pages/               "Ask the data" page (same Streamlit app)
src/make_snapshot.py      public copy of the measurements, with checks
src/analysis/             analysis agent: metric views, SQL guard, agent loop, evaluation, one-question CLI
src/run_analysis.py       runs and compares the agent evaluation (views vs raw tables)
tests/                    checks for the store, the wrapper, the model and the agent
tests/reference_*         34 reference questions and their frozen answers (heldout_*: 10 control questions)
data/                     telemetry.db (git-ignored)
snapshot/                 telemetry.db, the public frozen copy (versioned on purpose)
Dockerfile, docker-compose.yml, Caddyfile   container deployment
```

## Status

Done: telemetry, measurement batches, reconciliation, cost-variant experiments, modelled layer, dashboard, metric views, a read-only analysis agent with its evaluation. The agent inside the dashboard behind an access code, a public demo, and a Docker/Compose deployment with a static snapshot. Next: a short AWS EC2 deployment and a portfolio site.
