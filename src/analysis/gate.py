"""Code d'accès des pages qui appellent l'API (protection contre l'usage non voulu).

Le code vient du serveur (variable AGENT_ACCESS_CODE ou secret Streamlit du même nom), jamais du dépôt.
Sans code configuré, la page reste FERMÉE (on ne laisse jamais une démo payante ouverte par oubli).
Le tableau de bord, lui, reste public : il ne coûte rien.
"""
import hmac
import time

MAX_TRIES = 5          # essais ratés par session avant blocage (protection légère ; la vraie limite reste la clé API)
DELAY_S = 1.0          # pause après un code faux, pour ralentir les essais automatiques


def configured_code(env, secrets=None):
    """Code attendu : variable d'environnement, sinon secrets Streamlit. Chaîne vide si rien n'est configuré."""
    code = (env.get("AGENT_ACCESS_CODE") or "").strip()
    if not code and secrets is not None:
        try:
            code = str(secrets["AGENT_ACCESS_CODE"]).strip()
        except Exception:  # noqa: BLE001 - pas de fichier de secrets, ou clé absente
            code = ""
    return code


def is_valid(entered, expected):
    """Comparaison en temps constant ; faux si aucun code n'est configuré ou si la saisie est vide."""
    if not expected or not entered:
        return False
    return hmac.compare_digest(entered.strip().encode(), expected.encode())


def attempt(entered, expected, tries, sleep=time.sleep):
    """Un essai. Retourne (ok, tries_après, message). Bloque après MAX_TRIES essais ratés."""
    if tries >= MAX_TRIES:
        return False, tries, "Too many wrong codes in this session. Reload the page to try again."
    if is_valid(entered, expected):
        return True, tries, ""
    sleep(DELAY_S)
    return False, tries + 1, "Wrong access code."
