"""
Script de hook PostToolUse pour déclencher instantanément les linters ciblés.

Reçoit le payload Antigravity sur stdin lors de write_file ou edit_file.
Résout la racine du projet via le champ `cwd` du payload (ou l'arborescence locale)
afin de fonctionner correctement même lorsque le processus hook démarre dans `.agents/`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

TIMEOUT_LINTER_SECONDES: Final[float] = 10.0


def _trouver_binaire_venv(racine: Path, nom: str) -> str | None:
    """Recherche un binaire dans .venv (Windows/Linux), .venv-wsl puis le PATH système."""
    candidats = (
        racine / ".venv" / "Scripts" / f"{nom}.exe",
        racine / ".venv" / "bin" / nom,
        racine / ".venv-wsl" / "bin" / nom,
    )
    for candidat in candidats:
        if candidat.is_file():
            return str(candidat)
    return shutil.which(nom)


def _trouver_commande_node(racine: Path, nom: str) -> list[str] | None:
    """Résout un outil Node depuis node_modules/.bin avant repli sur npx --no-install."""
    candidats = (
        racine / "node_modules" / ".bin" / f"{nom}.cmd",
        racine / "node_modules" / ".bin" / nom,
    )
    for candidat in candidats:
        if candidat.is_file():
            return [str(candidat)]
    npx_bin = shutil.which("npx")
    if npx_bin is not None:
        return [npx_bin, "--no-install", nom]
    return None


def _resoudre_racine(payload: Mapping[str, Any]) -> Path:
    """Détermine la racine du dépôt depuis `cwd` du payload ou l'emplacement du script."""
    cwd_brut = payload.get("cwd")
    if isinstance(cwd_brut, str) and cwd_brut.strip():
        candidat = Path(cwd_brut)
        if candidat.is_dir():
            return candidat
    return Path(__file__).resolve().parents[2]


def _executer_linter(nom_linter: str, cmd: list[str], cwd: Path, nom_fichier: str) -> str | None:
    """Exécute un linter ciblé dans `cwd` et retourne son diagnostic en cas d'échec."""
    try:
        res = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=TIMEOUT_LINTER_SECONDES,
        )
    except subprocess.TimeoutExpired:
        return f"[HOOK LINT {nom_linter}] Délai dépassé ({TIMEOUT_LINTER_SECONDES:.0f}s) sur {nom_fichier}."
    except (subprocess.SubprocessError, OSError):
        return None

    sortie = "\n".join(bloc.strip() for bloc in (res.stdout, res.stderr) if bloc and bloc.strip())
    if res.returncode != 0 and sortie:
        return f"[HOOK LINT {nom_linter}] Erreurs détectées sur {nom_fichier} :\n{sortie}"
    return None


def main() -> None:
    """Point d'entrée du hook PostToolUse."""
    reconfig_in = getattr(sys.stdin, "reconfigure", None)
    if callable(reconfig_in):
        reconfig_in(encoding="utf-8", errors="replace")

    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError, ValueError):
        sys.stdout.write("{}\n")
        return

    if not isinstance(data, dict) or data.get("error"):
        sys.stdout.write("{}\n")
        return

    racine = _resoudre_racine(data)
    tool_call = data.get("toolCall", {})
    args = tool_call.get("args", {}) if isinstance(tool_call, dict) else {}
    chemin_brut = args.get("Path", "") if isinstance(args, dict) else ""

    if not isinstance(chemin_brut, str) or not chemin_brut:
        sys.stdout.write("{}\n")
        return

    fichier = Path(chemin_brut)
    if not fichier.is_absolute():
        fichier = racine / fichier

    if not fichier.is_file():
        sys.stdout.write("{}\n")
        return

    try:
        relatif = fichier.resolve(strict=False).relative_to(racine.resolve(strict=False))
    except (ValueError, OSError):
        sys.stdout.write("{}\n")
        return

    extension = fichier.suffix.lower()
    parties_min = tuple(partie.lower() for partie in relatif.parts)
    est_dans_gui = len(parties_min) >= 3 and parties_min[0] == "src" and parties_min[1] == "gui"
    est_test_gui = (
        len(parties_min) >= 4 and parties_min[0] == "src" and parties_min[1] == "tests" and parties_min[2] == "gui"
    )
    taches: list[tuple[str, list[str]]] = []

    # 1. Fichiers Python (respecte extend-exclude de pyproject.toml ; évite le double spawn uv)
    if extension == ".py":
        ruff_bin = _trouver_binaire_venv(racine, "ruff")
        cmd_ruff = (
            [ruff_bin, "check", "--force-exclude", str(fichier)]
            if ruff_bin is not None
            else ["uv", "run", "--no-sync", "ruff", "check", "--force-exclude", str(fichier)]
        )
        taches.append(("RUFF", cmd_ruff))

        cmd_ruff_fmt = (
            [ruff_bin, "format", "--check", "--force-exclude", str(fichier)]
            if ruff_bin is not None
            else ["uv", "run", "--no-sync", "ruff", "format", "--check", "--force-exclude", str(fichier)]
        )
        taches.append(("RUFF FORMAT", cmd_ruff_fmt))

        ty_bin = _trouver_binaire_venv(racine, "ty")
        cmd_ty = (
            [ty_bin, "check", "--output-format", "concise", str(fichier)]
            if ty_bin is not None
            else ["uv", "run", "--no-sync", "ty", "check", "--output-format", "concise", str(fichier)]
        )
        taches.append(("TY", cmd_ty))

    # 2. Fichiers GUI (JS / HTML / CSS)
    elif est_dans_gui and extension in (".js", ".html", ".css"):
        cmd_prettier = _trouver_commande_node(racine, "prettier")
        if cmd_prettier is not None:
            taches.append(("PRETTIER", [*cmd_prettier, "--check", str(fichier)]))
        if extension in (".js", ".html"):
            cmd_eslint = _trouver_commande_node(racine, "eslint")
            if cmd_eslint is not None:
                taches.append(("ESLINT", [*cmd_eslint, "--max-warnings", "0", str(fichier)]))
        if extension == ".html":
            cmd_htmlhint = _trouver_commande_node(racine, "htmlhint")
            if cmd_htmlhint is not None:
                taches.append(("HTMLHINT", [*cmd_htmlhint, str(fichier)]))
        if extension == ".css":
            cmd_stylelint = _trouver_commande_node(racine, "stylelint")
            if cmd_stylelint is not None:
                taches.append(("STYLELINT", [*cmd_stylelint, "--max-warnings", "0", str(fichier)]))

    # 3. Tests unitaires GUI (JS)
    elif est_test_gui and extension == ".js":
        cmd_prettier = _trouver_commande_node(racine, "prettier")
        if cmd_prettier is not None:
            taches.append(("PRETTIER", [*cmd_prettier, "--check", str(fichier)]))
        cmd_eslint = _trouver_commande_node(racine, "eslint")
        if cmd_eslint is not None:
            taches.append(("ESLINT", [*cmd_eslint, "--max-warnings", "0", str(fichier)]))

    # 4. Documentation & skills Markdown
    elif extension == ".md":
        cmd_markdownlint = _trouver_commande_node(racine, "markdownlint-cli2")
        if cmd_markdownlint is not None:
            taches.append(("MARKDOWNLINT", [*cmd_markdownlint, str(fichier)]))

    diagnostics: list[str] = []
    if len(taches) == 1:
        nom_linter, cmd = taches[0]
        resultat = _executer_linter(nom_linter, cmd, racine, fichier.name)
        if resultat is not None:
            diagnostics.append(resultat)
    elif len(taches) > 1:
        with ThreadPoolExecutor(max_workers=len(taches)) as executeur:
            futures = [
                executeur.submit(_executer_linter, nom_linter, cmd, racine, fichier.name) for nom_linter, cmd in taches
            ]
            for future in futures:
                resultat = future.result()
                if resultat is not None:
                    diagnostics.append(resultat)

    if diagnostics:
        rapport = f"Modification appliquée sur {fichier.name}, erreurs de lint détectées :\n\n" + "\n\n".join(
            diagnostics
        )
        sys.stdout.write(json.dumps({"overwriteResult": rapport}, ensure_ascii=True) + "\n")
        return

    # Aucune erreur : réponse vide conforme au contrat PostToolUse (laisse le résultat d'outil intact)
    sys.stdout.write("{}\n")


if __name__ == "__main__":
    main()
