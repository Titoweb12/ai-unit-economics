"""Diagnostic : pourquoi `grade` (et `rewrite`) produisent-ils autant de tokens de sortie ?

Fait tourner l'agent RÉEL du projet 1 sur quelques questions, SANS écrire dans
la base. Pour chaque appel au modèle, affiche :
  - l'étape (devinée d'après le début du prompt),
  - les blocs de la réponse (type et nombre de caractères visibles),
  - output_tokens facturés par le fournisseur,
  - la longueur visible convertie en tokens approximatifs (÷3).
Si output_tokens est bien plus grand que le texte visible, des tokens sont
produits mais non renvoyés dans le texte (par exemple du raisonnement).

  python -X utf8 tests/probe_output.py        (3 questions, environ 0,003 $)
  python -X utf8 tests/probe_output.py 6
"""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROJECT1 = pathlib.Path(os.environ.get("AUE_PROJECT1", ROOT.parent / "Aws-Agentic-Rag"))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 3

os.chdir(PROJECT1)
sys.path.insert(0, str(PROJECT1 / "src"))
import agent  # noqa: E402  (importé après le chdir : le projet 1 lit data/ en chemin relatif)

PREFIXES = [
    (agent.GRADE_INSTRUCTIONS[:60], "grade"),
    ("Decide whether", "route"),
    ("Traduis et reformule", "rewrite"),
    ("Une recherche n'a pas", "rewrite"),
    ("Answer the question using ONLY", "generate"),
    ("Translate this message", "say"),
]
rows = []


def guess(prompt):
    return next((name for p, name in PREFIXES if prompt.startswith(p)), "?")


class Spy:
    def __init__(self, inner):
        self.inner = inner
        self.messages = self

    def create(self, **kw):
        msg = self.inner.messages.create(**kw)
        prompt = kw["messages"][0]["content"]
        blocks = [(b.type, len(getattr(b, "text", "") or getattr(b, "thinking", "") or "")) for b in msg.content]
        rows.append(dict(step=guess(prompt), blocks=blocks, out=msg.usage.output_tokens,
                         inp=msg.usage.input_tokens, stop=msg.stop_reason, usage=msg.usage))
        return msg


agent.claude = Spy(agent.claude)
questions = [json.loads(l) for l in open(PROJECT1 / "eval" / "questions.jsonl", encoding="utf-8") if l.strip()][:N]
for q in questions:
    agent.app.invoke({"question": q["question"]})

print("\n\nétape      blocs de la réponse                        sortie  texte visible ≈ tokens   arrêt")
for r in rows:
    visible = sum(n for t, n in r["blocks"] if t == "text")
    blocks = ", ".join(f"{t}:{n}c" for t, n in r["blocks"])
    print(f"{r['step']:<10} {blocks:<42} {r['out']:>6}  {visible / 3:>20.0f}   {r['stop']}")

print("\nMoyennes par étape")
for step in sorted({r["step"] for r in rows}):
    sub = [r for r in rows if r["step"] == step]
    vis = sum(sum(n for t, n in r["blocks"] if t == "text") for r in sub) / len(sub) / 3
    print(f"  {step:<9} {len(sub):>2} appels  sortie moyenne {sum(r['out'] for r in sub) / len(sub):>6.0f} tok.  "
          f"texte visible ≈ {vis:>5.0f} tok.")
first = next((r for r in rows if r["step"] == "grade"), None)
if first:
    print("\nChamps usage du premier appel grade :", first["usage"].model_dump())