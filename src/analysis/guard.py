"""Garde-fou de l'agent d'analyse : lecture seule, SELECT uniquement, tables autorisées.

Quatre couches, chacune suffisante contre une famille d'attaques :
  1. fichier ouvert en lecture seule (mode=ro) : aucune écriture possible, quoi qu'il arrive ;
  2. une seule instruction, qui doit commencer par SELECT ou WITH (message clair pour l'agent) ;
  3. autorisateur SQLite : chaque lecture de table et chaque fonction est vérifiée AVANT
     l'exécution, d'après une liste blanche. ATTACH, PRAGMA, INSERT, DROP… sont refusés ;
  4. limites : 200 lignes au plus, 5 secondes au plus.

Les vues de métriques sont temporaires (voir metrics.py) : le fichier n'est jamais modifié.
"""
import re
import sqlite3
import time

from .metrics import create_views

ALLOWED_TABLES = {"v_pass", "v_run_system", "v_step", "v_outcomes", "calls", "outcomes"}
ALLOWED_FUNCTIONS = {
    # agrégats
    "count", "sum", "avg", "min", "max", "total", "group_concat",
    # scalaires
    "round", "abs", "coalesce", "ifnull", "nullif", "iif", "length", "lower", "upper",
    "substr", "substring", "instr", "trim", "ltrim", "rtrim", "replace", "printf", "format",
    "typeof", "like", "glob", "date", "datetime", "time", "strftime", "julianday",
    # fenêtres
    "row_number", "rank", "dense_rank", "lag", "lead", "ntile", "first_value", "last_value",
    "percent_rank", "cume_dist",
}
MAX_ROWS = 200
MAX_SECONDS = 5.0


class GuardError(Exception):
    """Requête refusée ou impossible. Le message est écrit pour être relu par l'agent."""


_COMMENTS = re.compile(r"(--[^\n]*|/\*.*?\*/)", re.S)


def _first_word(sql):
    return (_COMMENTS.sub(" ", sql).strip().split(None, 1) or [""])[0].lower()


class ReadOnlyDB:
    def __init__(self, path, allowed_tables=None):
        self.allowed = set(allowed_tables or ALLOWED_TABLES)
        self._conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        create_views(self._conn)          # avant l'autorisateur : créer une vue est du DDL
        self._conn.set_authorizer(self._authorize)
        self._deadline = None
        self._why = None

    # -- couche 3 : autorisateur -------------------------------------------------
    def _authorize(self, action, arg1, arg2, db_name, source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            if arg1 in self.allowed:
                return sqlite3.SQLITE_OK
            self._why = f"la table ou vue « {arg1} » n'est pas autorisée"
        elif action == sqlite3.SQLITE_FUNCTION:
            if (arg2 or "").lower() in ALLOWED_FUNCTIONS:
                return sqlite3.SQLITE_OK
            self._why = f"la fonction « {arg2} » n'est pas autorisée"
        elif action == sqlite3.SQLITE_RECURSIVE:
            self._why = "les requêtes récursives (WITH RECURSIVE) sont refusées"
        else:
            self._why = "cette opération n'est pas autorisée (lecture seule)"
        return sqlite3.SQLITE_DENY

    def _tick(self):
        return 1 if self._deadline and time.monotonic() > self._deadline else 0

    # -- point d'entrée ----------------------------------------------------------
    def query(self, sql, max_rows=MAX_ROWS, max_seconds=MAX_SECONDS):
        """Retourne {"columns": [...], "rows": [[...]], "truncated": bool} ou lève GuardError."""
        if not isinstance(sql, str) or not sql.strip():
            raise GuardError("Requête vide.")
        if _first_word(sql) not in ("select", "with"):
            raise GuardError("Seules les requêtes SELECT (ou WITH … SELECT) sont autorisées.")
        self._why = None
        self._deadline = time.monotonic() + max_seconds
        self._conn.set_progress_handler(self._tick, 10000)
        try:
            cur = self._conn.execute(sql)
            rows = cur.fetchmany(max_rows + 1)
            cols = [d[0] for d in cur.description]
        except (sqlite3.Warning, sqlite3.ProgrammingError) as e:
            if "one statement" in str(e):
                raise GuardError("Une seule instruction à la fois est autorisée.") from None
            raise GuardError(f"Erreur SQL : {e}") from None
        except sqlite3.DatabaseError as e:
            msg = str(e)
            if "not authorized" in msg or "prohibited" in msg:
                why = self._why or msg
                raise GuardError(f"Accès refusé : {why}. Tables et vues autorisées : "
                                 f"{', '.join(sorted(self.allowed))}.") from None
            if "interrupted" in msg:
                raise GuardError(f"Requête interrompue : plus de {max_seconds:g} s.") from None
            raise GuardError(f"Erreur SQL : {msg}") from None
        finally:
            self._conn.set_progress_handler(None, 0)
        truncated = len(rows) > max_rows
        return {"columns": cols, "rows": [list(r) for r in rows[:max_rows]], "truncated": truncated}

    def close(self):
        self._conn.close()
