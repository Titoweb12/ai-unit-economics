"""Fabrique snapshot/telemetry.db : une copie propre des mesures, publiable dans le dépôt.

    python -X utf8 src/make_snapshot.py                 # data/telemetry.db -> snapshot/telemetry.db
    python -X utf8 src/make_snapshot.py --source autre.db --out snapshot/telemetry.db

La copie sert au déploiement (la base de travail data/ n'est pas versionnée). Le script vérifie, et refuse
d'écrire sinon, que la base ne contient que les tables et colonnes attendues, et affiche les valeurs de texte
libres (erreurs) et les plus longues pour que tu les relises avant de publier : aucun texte de question,
de réponse ni de prompt ne doit y figurer.
"""
import argparse
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from telemetry import store  # noqa: E402

TABLES = {"calls": set(store.COLUMNS) | {"id"}, "outcomes": set(store.OUTCOME_COLUMNS) | {"id"}}
LONG = 80          # un texte plus long que cela est signalé


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=str(ROOT / "data" / "telemetry.db"))
    ap.add_argument("--out", default=str(ROOT / "snapshot" / "telemetry.db"))
    args = ap.parse_args()
    src_path, out = pathlib.Path(args.source), pathlib.Path(args.out)
    if not src_path.exists():
        sys.exit(f"Base introuvable : {src_path}")

    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    views = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='view'")]
    if tables != set(TABLES):
        sys.exit(f"Tables inattendues : {sorted(tables)} (attendu : {sorted(TABLES)}). Rien n'est écrit.")
    for t, expected in TABLES.items():
        cols = {r[1] for r in src.execute(f"PRAGMA table_info({t})")}
        if cols != expected:
            sys.exit(f"Colonnes inattendues dans {t} : {sorted(cols ^ expected)}. Rien n'est écrit.")

    # relecture humaine : textes longs et valeurs libres
    print("Relis ces valeurs avant de publier (aucun texte de question ou de réponse ne doit apparaître) :")
    flagged = 0
    for t in TABLES:
        text_cols = [r[1] for r in src.execute(f"PRAGMA table_info({t})") if (r[2] or "").upper() in ("TEXT", "")]
        for c in text_cols:
            n, longest = src.execute(f"SELECT COUNT(DISTINCT {c}), MAX(LENGTH({c})) FROM {t}").fetchone()
            print(f"  {t}.{c}: {n} valeurs distinctes, la plus longue : {longest or 0} caractères")
            if (longest or 0) > LONG:
                flagged += 1
                for (v,) in src.execute(f"SELECT DISTINCT {c} FROM {t} WHERE LENGTH({c}) > {LONG} LIMIT 5"):
                    print(f"      LONG : {v[:200]!r}")
    for c in ("error", "error_type"):
        tbl = "outcomes" if c == "error" else "calls"
        vals = [r[0] for r in src.execute(f"SELECT DISTINCT {c} FROM {tbl} WHERE {c} IS NOT NULL LIMIT 20")]
        print(f"  valeurs de {tbl}.{c} : {vals}")

    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    dst = sqlite3.connect(out)
    src.backup(dst)
    dst.execute("VACUUM")
    dst.commit()
    counts = {t: dst.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
    runs = [r[0] for r in dst.execute("SELECT DISTINCT run_id FROM calls ORDER BY run_id")]
    dst.close()
    src.close()
    print(f"\nÉcrit : {out} ({out.stat().st_size / 1024:.0f} Ko)")
    print(f"  lignes : {counts} | vues copiées : {views} | lots : {runs}")
    if flagged:
        print(f"\nATTENTION : {flagged} colonne(s) avec des textes de plus de {LONG} caractères : relis-les ci-dessus avant de commiter.")


if __name__ == "__main__":
    main()
