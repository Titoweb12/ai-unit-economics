"""Variantes de l'agent, appliquées depuis l'extérieur (le projet 1 reste intact).

truncate_grade(agent_module, max_chars) : l'étape `grade` ne voit que les
`max_chars` premiers caractères de chaque passage. Les passages retenus par
`grade` restent complets dans l'état de l'agent : `generate` écrit donc sa
réponse avec le texte entier. Seule la DÉCISION de `grade` est affectée.

Pourquoi `ask_json` : le graphe est compilé à l'import avec une référence à
grade_node, qu'on ne peut plus remplacer ; mais grade_node cherche `ask_json`
dans son module à chaque appel, on peut donc l'envelopper.
"""
import re

ENTRY_START = re.compile(r"\n(?=\[[A-Za-z0-9_\-.]+\] )")

stats = {"grade_calls": 0, "grade_truncated": 0, "grade_unparsed": 0, "chars_removed": 0}


def truncate_listing(listing, max_chars):
    """Tronque le texte de chaque entrée `[id] texte` ; renvoie (listing, nb_entrées, nb_tronquées, caractères_retirés)."""
    entries = ENTRY_START.split(listing)
    out, cut, removed = [], 0, 0
    for e in entries:
        head, sep, text = e.partition("] ")
        if len(text) > max_chars:
            removed += len(text) - max_chars
            cut += 1
            text = text[:max_chars].rstrip() + "…"
        out.append(head + sep + text)
    return "\n".join(out), len(entries), cut, removed


def truncate_grade(agent, max_chars):
    """Enveloppe agent.ask_json pour tronquer les passages du prompt de `grade`."""
    if getattr(agent, "_grade_truncated", False):
        return
    original = agent.ask_json
    prefix = agent.GRADE_INSTRUCTIONS + agent.FEWSHOT

    def ask_json(prompt, *a, **kw):
        if prompt.startswith(prefix):
            stats["grade_calls"] += 1
            tail = prompt[len(prefix):]
            start = tail.find("\nPassages :\n")
            end = tail.rfind("\nRéponse :")
            if start == -1 or end == -1 or end <= start:
                stats["grade_unparsed"] += 1  # on ne touche à rien, mais on le compte
            else:
                s = start + len("\nPassages :\n")
                listing, n, cut, removed = truncate_listing(tail[s:end], max_chars)
                stats["grade_truncated"] += 1 if cut else 0
                stats["chars_removed"] += removed
                prompt = prefix + tail[:s] + listing + tail[end:]
        return original(prompt, *a, **kw)

    agent.ask_json = ask_json
    agent._grade_truncated = True


def set_effort(steps, level):
    """Demande l'effort `level` ("low", "medium"...) pour les étapes données, tous modules confondus.

    Passe par extra_body : le projet 1 n'est pas modifié et le SDK n'a pas besoin
    de connaître le paramètre. Si l'API refuse la valeur, l'appel échoue et
    l'erreur est enregistrée (status=error) : rien n'est caché.
    """
    from . import wrap
    for step in steps:
        wrap.step_extra_body[step] = {"output_config": {"effort": level}}
