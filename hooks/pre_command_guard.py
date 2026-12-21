"""
Script de hook PreToolUse pour bloquer ou confirmer les commandes destructrices.

Reçoit le payload Antigravity sur stdin, vérifie l'argument CommandLine de run_command,
et renvoie allow, ask ou deny sur stdout en JSON avec une raison explicite.
"""

from __future__ import annotations

import json
import re
import sys

_GIT_OPTS = (
    r"(?:\s+(?:-[cC]\s+(?:\"[^\"]+\"|'[^']+'|\S+)"
    r"|--git-dir(?:=|\s+)(?:\"[^\"]+\"|'[^']+'|\S+)"
    r"|--work-tree(?:=|\s+)(?:\"[^\"]+\"|'[^']+'|\S+)"
    r"|--no-pager|-p|--paginate))*"
)

# 1. Règles à blocage strict (perte locale irréversible ou formatage)
REGLES_DENY: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(rf"\bgit{_GIT_OPTS}\s+reset\b[^\r\n]*--hard\b", re.IGNORECASE),
        "Interdiction formelle de 'git reset --hard' (risque de perte de travail non commité).",
    ),
    (
        re.compile(rf"\bgit{_GIT_OPTS}\s+clean\b[^\r\n]*(?:(?:^|\s)-[a-zA-Z]*f[a-zA-Z]*\b|--force\b)", re.IGNORECASE),
        "Interdiction de 'git clean -f' (risque de suppression de fichiers non suivis).",
    ),
    (
        re.compile(r"\b(?:rmdir|rd)\b[^\r\n]*(?:\s|^)/[sS]\b", re.IGNORECASE),
        "Suppression récursive brute Windows interdite via cmd. Utiliser Remove-Item ciblé.",
    ),
    (
        re.compile(r"\bdel\b[^\r\n]*(?:\s|^)/[sS]\b", re.IGNORECASE),
        "Suppression récursive via 'del /s' interdite.",
    ),
    (
        re.compile(r"\bformat\s+[a-zA-Z]:", re.IGNORECASE),
        "Commande de formatage disque interdite.",
    ),
]

# 2. Règles nécessitant une confirmation utilisateur explicite
REGLES_ASK: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(rf"\bgit{_GIT_OPTS}\s+push\b[^\r\n]*(?:--force(?!-with-lease)\b|(?:\s|^)-f(?:\s|$))", re.IGNORECASE),
        "Confirmation requise avant un 'git push --force' (risque de réécriture d'historique distant).",
    ),
    (
        re.compile(rf"\bgit{_GIT_OPTS}\s+(?:checkout\s+--\s+\.|restore\s+(?:--staged\s+)?\.)(?:\s|$)", re.IGNORECASE),
        "Confirmation requise avant d'annuler toutes les modifications du répertoire de travail.",
    ),
    (
        re.compile(rf"\b(?:dvc\s+gc|git{_GIT_OPTS}\s+dgc)\b", re.IGNORECASE),
        "Confirmation requise avant un 'dvc gc' (risque de purge du cache DVC ~140 Go).",
    ),
    (
        re.compile(
            rf"\bgit{_GIT_OPTS}\s+branch\b[^\r\n]*(?:(?:\s|^)-[a-zA-Z]*(?-i:D)[a-zA-Z]*\b|--delete\s+--force\b|--force\s+--delete\b)",
            re.IGNORECASE,
        ),
        "Confirmation requise avant un 'git branch -D' (suppression forcée d'une branche potentiellement non fusionnée).",
    ),
    (
        re.compile(rf"\bgit{_GIT_OPTS}\s+stash\s+(?:drop|clear)\b", re.IGNORECASE),
        "Confirmation requise avant de supprimer une entrée du stash ('git stash drop/clear').",
    ),
    (
        re.compile(
            rf"\bgit{_GIT_OPTS}\s+(?:checkout|switch)\b[^\r\n]*(?:(?:\s|^)-[a-zA-Z]*f[a-zA-Z]*\b|--force\b|--discard-changes\b)",
            re.IGNORECASE,
        ),
        "Confirmation requise avant un 'git checkout/switch --force' (risque d'écrasement des modifications locales).",
    ),
]

_PATTERN_CMD_SUPPRESSION = re.compile(r"\b(?:Remove-Item|ri|rm|del|rd|rmdir|erase)\b", re.IGNORECASE)
_PATTERN_FLAG_RECURSIF = re.compile(
    r"(?:^|\s)-(?:r(?:e(?:c(?:u(?:r(?:s(?:e)?)?)?)?)?)?\b|[fivd]*r[fivd]+\b|[fivd]+r[fivd]*\b)",
    re.IGNORECASE,
)
_PATTERN_DOSSIER_PROTEGE = re.compile(
    r"(?:^|[\s\"'\\/])(?:src|tools|\.git|\.agents|drive)(?:[\s\"'\\/]|$)", re.IGNORECASE
)
_PATTERN_CIBLE_GLOBALE = re.compile(r"(?:^|[\s\"'])(?:\.{1,2}[\\/]?|(?:\.[\\/])?\*)(?=[\s\"']|$)")
_PATTERN_WRAPPER_SHELL = re.compile(
    r"\b(?:cmd(?:\.exe)?\s+/c|powershell(?:\.exe)?\s+-(?:c|command)\b|pwsh(?:\.exe)?\s+-(?:c|command)\b|(?:ba)?sh\s+-c\b)",
    re.IGNORECASE,
)


def _avancer_litteral(texte: str, debut: int) -> tuple[int, str] | None:
    """Consomme un littéral (here-string PowerShell ou chaîne simple/double) depuis `debut`."""
    longueur = len(texte)
    if debut >= longueur:
        return None

    # Here-string PowerShell (@' ... '@ ou @" ... "@) avec fermeture en colonne 0
    if texte[debut] == "@" and debut + 1 < longueur and texte[debut + 1] in ("'", '"'):
        guillemet = texte[debut + 1]
        pos = debut + 2
        while pos < longueur and texte[pos] in (" ", "\t"):
            pos += 1
        if pos < longueur and texte[pos] in ("\r", "\n"):
            if texte[pos] == "\r" and pos + 1 < longueur and texte[pos + 1] == "\n":
                pos += 2
            else:
                pos += 1
            fermeture = f"{guillemet}@"
            marqueur = f"{guillemet}_{guillemet}"
            while pos < longueur:
                if texte.startswith(fermeture, pos):
                    return pos + 2, marqueur
                fin_ligne = texte.find("\n", pos)
                if fin_ligne == -1:
                    break
                pos = fin_ligne + 1
            return longueur, marqueur

    if texte[debut] == "'":
        i = debut + 1
        while i < longueur:
            # PowerShell échappe l'apostrophe par doublement ('')
            if texte[i] == "'" and i + 1 < longueur and texte[i + 1] == "'":
                i += 2
                continue
            if texte[i] == "'":
                return i + 1, "'_'"
            i += 1
        return longueur, "'_'"

    if texte[debut] == '"':
        i = debut + 1
        while i < longueur:
            if texte[i] in ("\\", "`") and i + 1 < longueur:
                i += 2
                continue
            if texte[i] == '"':
                return i + 1, '"_"'
            i += 1
        return longueur, '"_"'

    return None


def _decouper_segments_commande(cmd_line: str) -> list[str]:
    """Découpe une ligne de commande sur ;, &&, || et retours ligne hors littéraux."""
    segments: list[str] = []
    courant: list[str] = []
    i = 0
    longueur = len(cmd_line)

    while i < longueur:
        litteral = _avancer_litteral(cmd_line, i)
        if litteral is not None:
            fin, _ = litteral
            courant.append(cmd_line[i:fin])
            i = fin
            continue

        car = cmd_line[i]
        if car in (";", "\r", "\n"):
            morceau = "".join(courant).strip()
            if morceau:
                segments.append(morceau)
            courant.clear()
            i += 1
            continue

        if i + 1 < longueur and cmd_line[i : i + 2] in ("&&", "||"):
            morceau = "".join(courant).strip()
            if morceau:
                segments.append(morceau)
            courant.clear()
            i += 2
            continue

        courant.append(car)
        i += 1

    dernier = "".join(courant).strip()
    if dernier:
        segments.append(dernier)
    return segments


def _neutraliser_litteraux(texte: str) -> str:
    """Remplace le contenu des littéraux (chaînes et here-strings) par un marqueur neutre."""
    resultat: list[str] = []
    i = 0
    longueur = len(texte)

    while i < longueur:
        litteral = _avancer_litteral(texte, i)
        if litteral is not None:
            fin, marqueur = litteral
            resultat.append(marqueur)
            i = fin
            continue

        resultat.append(texte[i])
        i += 1

    return "".join(resultat)


def _decouper_pipeline(segment: str) -> list[str]:
    """Découpe un segment sur les pipes simples `|` hors littéraux (sans découper `||`)."""
    etapes: list[str] = []
    courant: list[str] = []
    i = 0
    longueur = len(segment)

    while i < longueur:
        litteral = _avancer_litteral(segment, i)
        if litteral is not None:
            fin, _ = litteral
            courant.append(segment[i:fin])
            i = fin
            continue

        car = segment[i]
        if car == "|":
            if i + 1 < longueur and segment[i + 1] == "|":
                courant.append("||")
                i += 2
                continue
            morceau = "".join(courant).strip()
            if morceau:
                etapes.append(morceau)
            courant.clear()
            i += 1
            continue

        courant.append(car)
        i += 1

    dernier = "".join(courant).strip()
    if dernier:
        etapes.append(dernier)
    return etapes


def _retirer_commentaire_ligne(texte: str) -> str:
    """Tronque une ligne de commande au premier `#` de commentaire hors littéral."""
    i = 0
    longueur = len(texte)
    while i < longueur:
        litteral = _avancer_litteral(texte, i)
        if litteral is not None:
            fin, _ = litteral
            i = fin
            continue
        if texte[i] == "#" and (i == 0 or texte[i - 1] in (" ", "\t")):
            return texte[:i].rstrip()
        i += 1
    return texte


def _verifier_suppression_recursive_protegee(sous_cmd: str) -> str | None:
    """Détecte une suppression récursive PowerShell ciblant un dossier critique ou la racine."""
    sans_commentaire = _retirer_commentaire_ligne(sous_cmd)
    sous_neutre = _neutraliser_litteraux(sans_commentaire)
    textes = (sous_neutre, sans_commentaire) if _PATTERN_WRAPPER_SHELL.search(sous_neutre) else (sous_neutre,)
    a_suppression_recursive = any(
        _PATTERN_CMD_SUPPRESSION.search(texte) and _PATTERN_FLAG_RECURSIF.search(texte) for texte in textes
    )
    if a_suppression_recursive:
        if _PATTERN_DOSSIER_PROTEGE.search(sans_commentaire):
            return "Suppression récursive interdite sur les dossiers protégés (src, tools, .git, .agents, drive)."
        if _PATTERN_CIBLE_GLOBALE.search(sans_commentaire):
            return "Suppression récursive interdite sur la racine ou un joker global (., .., *)."
    return None


def evaluer_commande(cmd_line: str) -> dict[str, str]:
    """Évalue une ligne de commande et retourne la décision JSON conforme au contrat PreToolUse."""
    if not cmd_line.strip():
        return {"decision": "allow"}

    segments = _decouper_segments_commande(cmd_line)

    # Phase 1 : blocages stricts prioritaires sur tout segment et sous-commande de pipeline
    for segment in segments:
        for sous_cmd in _decouper_pipeline(segment):
            motif_suppression = _verifier_suppression_recursive_protegee(sous_cmd)
            if motif_suppression is not None:
                return {
                    "decision": "deny",
                    "reason": f"SÉCURITÉ NIMZOLM : Commande bloquée par hook de sécurité. Motif : {motif_suppression}",
                }
            sans_commentaire = _retirer_commentaire_ligne(sous_cmd)
            sous_neutre = _neutraliser_litteraux(sans_commentaire)
            textes = (sous_neutre, sans_commentaire) if _PATTERN_WRAPPER_SHELL.search(sous_neutre) else (sous_neutre,)
            for pattern, motif in REGLES_DENY:
                if any(pattern.search(texte) for texte in textes):
                    return {
                        "decision": "deny",
                        "reason": f"SÉCURITÉ NIMZOLM : Commande bloquée par hook de sécurité. Motif : {motif}",
                    }

    # Phase 2 : confirmations utilisateur sur tout segment et sous-commande de pipeline
    for segment in segments:
        for sous_cmd in _decouper_pipeline(segment):
            sans_commentaire = _retirer_commentaire_ligne(sous_cmd)
            sous_neutre = _neutraliser_litteraux(sans_commentaire)
            textes = (sous_neutre, sans_commentaire) if _PATTERN_WRAPPER_SHELL.search(sous_neutre) else (sous_neutre,)
            for pattern, motif in REGLES_ASK:
                if any(pattern.search(texte) for texte in textes):
                    return {
                        "decision": "ask",
                        "reason": f"SÉCURITÉ NIMZOLM : {motif}",
                    }

    return {"decision": "allow"}


def main() -> None:
    """Point d'entrée du hook PreToolUse."""
    reconfig_in = getattr(sys.stdin, "reconfigure", None)
    if callable(reconfig_in):
        reconfig_in(encoding="utf-8", errors="replace")

    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError, ValueError):
        # Si le flux JSON est illisible, on laisse passer par précaution
        sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
        return

    if not isinstance(data, dict):
        sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
        return

    tool_call = data.get("toolCall", {})
    args = tool_call.get("args", {}) if isinstance(tool_call, dict) else {}
    cmd_line = args.get("CommandLine", "") if isinstance(args, dict) else ""

    reponse = evaluer_commande(cmd_line if isinstance(cmd_line, str) else "")
    # ensure_ascii=True garantit un JSON valide quel que soit le codepage Windows (cmd /c)
    sys.stdout.write(json.dumps(reponse, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
