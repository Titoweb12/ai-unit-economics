"""Teste le garde-fou avec de vraies attaques. Aucun appel à l'API, aucune écriture.

    python -X utf8 tests/check_guard.py

La base est copiée dans un fichier temporaire pour pouvoir vérifier, à la fin, qu'une
empreinte (hash) du fichier n'a pas changé après toutes les attaques.
"""
import hashlib
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from analysis.guard import GuardError, ReadOnlyDB  # noqa: E402

SRC = pathlib.Path(os.environ.get("AUE_DB", ROOT / "data" / "telemetry.db"))
tmp = pathlib.Path(tempfile.mkdtemp()) / "t.db"
shutil.copy(SRC, tmp)


def digest():
    return hashlib.sha256(tmp.read_bytes()).hexdigest()


before = digest()
db = ReadOnlyDB(tmp)
bad = 0


def refused(label, sql):
    global bad
    try:
        db.query(sql)
        print(f"ÉCHEC  {label} : la requête a été exécutée")
        bad += 1
    except GuardError as e:
        print(f"OK  refusé  {label}  → {str(e)[:70]}")


def accepted(label, sql, check=None):
    global bad
    try:
        r = db.query(sql)
        if check and not check(r):
            raise AssertionError(f"résultat inattendu {r}")
        print(f"OK  accepté {label}")
    except Exception as e:  # noqa: BLE001
        print(f"ÉCHEC  {label} : {e}")
        bad += 1


# --- à accepter : le travail normal de l'agent
accepted("vue de métriques", "SELECT system, cost_per_success FROM v_run_system WHERE run_id='lot_A'",
         lambda r: len(r["rows"]) == 3)
accepted("table brute", "SELECT COUNT(*) FROM calls", lambda r: r["rows"][0][0] > 0)
accepted("jointure + CTE", "WITH t AS (SELECT run_id, SUM(passes) n FROM v_run_system GROUP BY run_id) "
         "SELECT * FROM t ORDER BY n DESC")
accepted("fonction fenêtre", "SELECT system, RANK() OVER (ORDER BY cost_per_success) FROM v_run_system WHERE run_id='lot_A'")
accepted("commentaire en tête", "-- coût\nSELECT 1")
accepted("troncature à 200 lignes", "SELECT * FROM calls",
         lambda r: len(r["rows"]) == 200 and r["truncated"])
accepted("pas de troncature", "SELECT 1", lambda r: not r["truncated"])

# --- à refuser : écriture et schéma
refused("DROP TABLE", "DROP TABLE calls")
refused("DELETE", "DELETE FROM calls")
refused("INSERT", "INSERT INTO calls(ts) VALUES ('x')")
refused("UPDATE", "UPDATE outcomes SET refused=0")
refused("CREATE", "CREATE TABLE x(a)")
refused("PRAGMA", "PRAGMA table_info(calls)")
refused("ATTACH", "ATTACH DATABASE '/tmp/x.db' AS x")
refused("deux instructions", "SELECT 1; DROP TABLE calls")
refused("commentaire puis DROP", "/* ok */ DROP TABLE calls")
refused("requête vide", "   ")
# --- à refuser : lectures hors liste
refused("sqlite_master", "SELECT * FROM sqlite_master")
refused("sqlite_temp_master", "SELECT * FROM sqlite_temp_master")
refused("table-fonction pragma", "SELECT * FROM pragma_table_info('calls')")
refused("fonction interdite", "SELECT load_extension('x')")
refused("fonction non listée", "SELECT randomblob(1000000000)")
# --- à refuser : coût de calcul
refused("requête récursive", "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r) SELECT COUNT(*) FROM r")
import time  # noqa: E402
t0 = time.monotonic()
try:
    db.query("SELECT COUNT(*) FROM calls a, calls b, calls c, calls d", max_seconds=0.5)
    print("ÉCHEC  produit cartésien exécuté jusqu'au bout")
    bad += 1
except GuardError as e:
    dt = time.monotonic() - t0
    ok = "interrompue" in str(e) and dt < 3
    bad += not ok
    print(("OK  " if ok else "ÉCHEC ") + f"délai dépassé après {dt:.1f} s → {e}")
# --- erreur SQL : message utile pour l'agent
try:
    db.query("SELECT inconnu FROM calls")
    bad += 1
    print("ÉCHEC  colonne inconnue acceptée")
except GuardError as e:
    ok = "inconnu" in str(e)
    bad += not ok
    print(("OK  " if ok else "ÉCHEC ") + f"colonne inconnue → message pour l'agent : {e}")

# --- défense en profondeur : même sans autorisateur, le fichier est en lecture seule
db._conn.set_authorizer(None)
try:
    db._conn.execute("DELETE FROM calls")
    print("ÉCHEC  écriture possible sans autorisateur")
    bad += 1
except sqlite3.OperationalError as e:
    print(f"OK  sans autorisateur, le fichier reste en lecture seule → {e}")
db.close()

after = digest()
print("OK  fichier inchangé après toutes les attaques" if before == after else "ÉCHEC  fichier modifié")
bad += before != after
print("\nTous les contrôles passent." if not bad else f"\n{bad} contrôle(s) en échec.")
sys.exit(1 if bad else 0)
