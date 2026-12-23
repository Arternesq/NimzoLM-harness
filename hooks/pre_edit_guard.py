"""
Script de hook PreToolUse pour bloquer ou confirmer la modification de fichiers sensibles ou protégés.

Reçoit le payload Antigravity sur stdin lors de write_file ou edit_file,
vérifie le chemin cible contre les fichiers protégés (.env / .env.* hors .env.example,
.dvc/config.local, LICENSE, .git/, fichiers .bin) et à confirmation (tokenizer / vocabulaire),
et renvoie allow, ask ou deny sur stdout en JSON avec une raison explicite.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

NOMS_ENV_AUTORISES: Final[frozenset[str]] = frozenset({".env.example"})
CHEMINS_RELATIFS_PROTEGES: Final[dict[tuple[str, ...], str]] = {
    (".dvc", "config.local"): "Fichier de credentials DVC local (.dvc/config.local) protégé contre toute modification.",
    ("license",): "Fichier LICENSE (GPL-3.0-or-later) protégé contre toute modification.",
    (".agents", "license"): "Fichier .agents/LICENSE (MITNC-1.0) protégé contre toute modification.",
}
CHEMINS_RELATIFS_CONFIRMATION: Final[dict[tuple[str, ...], str]] = {
    ("src", "nimzolm", "model", "tokenizer.py"): (
        "Modification du tokenizer (src/nimzolm/model/tokenizer.py) susceptible d'invalider ~35 Go de datasets .bin pré-encodés."
    ),
    ("src", "nimzolm", "model", "vocab.json"): (
        "Modification du vocabulaire (src/nimzolm/model/vocab.json) susceptible d'invalider ~35 Go de datasets .bin pré-encodés."
    ),
}


def _resoudre_racine(payload: Mapping[str, Any]) -> Path:
    """Détermine la racine du dépôt depuis `cwd` du payload ou l'emplacement du script."""
    cwd_brut = payload.get("cwd")
    if isinstance(cwd_brut, str) and cwd_brut.strip():
        candidat = Path(cwd_brut)
        if candidat.is_dir():
            return candidat
    return Path(__file__).resolve().parents[2]


def evaluer_chemin_edition(chemin_brut: str, racine: Path) -> dict[str, str]:
    """Évalue un chemin cible d'écriture/édition et retourne la décision JSON PreToolUse."""
    if not chemin_brut.strip():
        return {"decision": "allow"}

    cible = Path(chemin_brut)
    if not cible.is_absolute():
        cible = racine / cible

    try:
        cible_resolue = cible.resolve(strict=False)
        racine_resolue = racine.resolve(strict=False)
    except OSError:
        return {"decision": "allow"}

    nom_min = cible_resolue.name.lower()
    if (nom_min == ".env" or nom_min.startswith(".env.")) and nom_min not in NOMS_ENV_AUTORISES:
        return {
            "decision": "deny",
            "reason": (
                f"SÉCURITÉ NIMZOLM : Écriture bloquée sur le fichier de secrets '{cible_resolue.name}'. "
                "Modifier manuellement hors agent."
            ),
        }

    try:
        relatif = cible_resolue.relative_to(racine_resolue)
    except ValueError:
        return {"decision": "allow"}

    cle_relative = tuple(partie.lower() for partie in relatif.parts)
    if ".git" in cle_relative:
        return {
            "decision": "deny",
            "reason": "SÉCURITÉ NIMZOLM : Écriture bloquée dans le répertoire interne Git (.git/).",
        }

    motif = CHEMINS_RELATIFS_PROTEGES.get(cle_relative)
    if motif is not None:
        return {
            "decision": "deny",
            "reason": f"SÉCURITÉ NIMZOLM : Écriture bloquée. Motif : {motif}",
        }

    if cible_resolue.suffix.lower() == ".bin":
        return {
            "decision": "deny",
            "reason": (
                "SÉCURITÉ NIMZOLM : Écriture directe bloquée sur un fichier binaire .bin "
                "(datasets pré-encodés protégés)."
            ),
        }

    motif_ask = CHEMINS_RELATIFS_CONFIRMATION.get(cle_relative)
    if motif_ask is not None:
        return {
            "decision": "ask",
            "reason": f"SÉCURITÉ NIMZOLM : Confirmation requise. {motif_ask}",
        }

    return {"decision": "allow"}


def main() -> None:
    """Point d'entrée du hook PreToolUse pour write_file / edit_file."""
    reconfig_in = getattr(sys.stdin, "reconfigure", None)
    if callable(reconfig_in):
        reconfig_in(encoding="utf-8", errors="replace")

    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError, ValueError):
        sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
        return

    if not isinstance(data, dict):
        sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
        return

    racine = _resoudre_racine(data)
    tool_call = data.get("toolCall", {})
    args = tool_call.get("args", {}) if isinstance(tool_call, dict) else {}
    chemin_brut = args.get("Path", "") if isinstance(args, dict) else ""

    reponse = evaluer_chemin_edition(chemin_brut if isinstance(chemin_brut, str) else "", racine)
    sys.stdout.write(json.dumps(reponse, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
