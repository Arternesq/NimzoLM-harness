"""
Script de Quality Gate autonome pour le rituel de vérification avant commit.

Exécute séquentiellement l'ensemble des vérifications d'intégrité du projet :
- Hooks de sécurité ciblés (pre-commit : detect-secrets, check-large-files, sans doublon avec les linters)
- Linter & formatage Python (Ruff check / format)
- Cohérence des dépendances Python (Deptry) & code mort (Vulture)
- Typage statique (ty)
- Compilation release et suite Rust (Cargo build, fmt, clippy, test ; omis avec --rapide)
- Tests unitaires (Pytest ; --ignore-server pour isoler test_server.py en sandbox Windows)
- Linters & formatage Web / Markdown (Prettier, ESLint, Stylelint, HTMLHint, markdownlint-cli2 si node disponible)
- Vérifications optionnelles du sous-dépôt .agents/ (--inclure-agents)
- Statut Git & seuil CodeRabbit

Affiche un tableau de synthèse Rich sans modifier aucun fichier sur le disque.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console: Final[Console] = Console()
SEUIL_DIFF_CODERABBIT: Final[int] = 300
TAILLE_MAX_FICHIER_NON_SUIVI_OCTETS: Final[int] = 5 * 1024 * 1024


@dataclass(frozen=True)
class ResumeDiffGit:
    """Synthèse volumétrique du diff Git courant (lignes ajoutées, supprimées et non suivies)."""

    insertions: int
    suppressions: int
    lignes_non_suivies: int
    fichiers_suivis_modifies: int
    fichiers_non_suivis: int

    @property
    def total_lignes(self) -> int:
        """Retourne le volume total de lignes modifiées (insertions + suppressions + non suivis)."""
        return self.insertions + self.suppressions + self.lignes_non_suivies


@dataclass(frozen=True)
class EtapeVerification:
    """Décrit une étape séquentielle exécutée par le script de Quality Gate."""

    nom: str
    commande: list[str]
    condition_active: bool = True
    description: str = ""
    bloquant: bool = True


def _resoudre_executable(cmd: list[str]) -> list[str]:
    """Résout le chemin complet de l'exécutable (gère .cmd/.exe sur Windows sans shell=True)."""
    if not cmd:
        return cmd
    resolu = shutil.which(cmd[0])
    if resolu is not None:
        return [resolu, *cmd[1:]]
    return cmd


def executer_commande(cmd: list[str]) -> tuple[int, str, float]:
    """Exécute une commande de test/linter et mesure son temps d'exécution."""
    t0 = time.perf_counter()
    try:
        processus = subprocess.run(
            _resoudre_executable(cmd),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as e:
        duree = time.perf_counter() - t0
        return -1, str(e), duree
    else:
        duree = time.perf_counter() - t0
        sortie = (processus.stdout + "\n" + processus.stderr).strip()
        return processus.returncode, sortie, duree


def _parser_numstat(sortie: str) -> tuple[int, int, int]:
    """Additionne les insertions et suppressions d'une sortie ``git diff --numstat``."""
    insertions = 0
    suppressions = 0
    fichiers = 0
    for ligne in sortie.splitlines():
        colonnes = ligne.split("\t", maxsplit=2)
        if len(colonnes) < 3:
            continue
        fichiers += 1
        ajout_str, suppr_str, _ = colonnes
        # Git émet '-' pour les fichiers binaires : ignorés du comptage textuel
        if ajout_str.isdigit():
            insertions += int(ajout_str)
        if suppr_str.isdigit():
            suppressions += int(suppr_str)
    return insertions, suppressions, fichiers


def _compter_lignes_fichier_texte(chemin: Path) -> int:
    """Compte les lignes d'un fichier texte non suivi en ignorant les binaires et fichiers > 5 Mo."""
    try:
        taille = chemin.stat().st_size
        if taille == 0 or taille > TAILLE_MAX_FICHIER_NON_SUIVI_OCTETS:
            return 0
        contenu = chemin.read_bytes()
    except OSError:
        return 0
    if b"\x00" in contenu[:8192]:
        return 0
    return contenu.count(b"\n") + (0 if contenu.endswith(b"\n") else 1)


def mesurer_volume_diff_git() -> ResumeDiffGit | None:
    """Mesure le volume total du diff Git sans modifier le dépôt (suivis + non suivis non ignorés)."""
    try:
        proc_head = subprocess.run(
            ["git", "diff", "HEAD", "--numstat"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc_head.returncode == 0:
            insertions, suppressions, fichiers_suivis = _parser_numstat(proc_head.stdout)
        else:
            # Repli si dépôt sans commit HEAD initial
            proc_staged = subprocess.run(
                ["git", "diff", "--cached", "--numstat"],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            proc_work = subprocess.run(
                ["git", "diff", "--numstat"],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            ins_s, sup_s, nb_s = _parser_numstat(proc_staged.stdout)
            ins_w, sup_w, nb_w = _parser_numstat(proc_work.stdout)
            insertions = ins_s + ins_w
            suppressions = sup_s + sup_w
            fichiers_suivis = nb_s + nb_w

        proc_untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "-z"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None

    lignes_non_suivies = 0
    fichiers_non_suivis = 0
    if proc_untracked.returncode == 0 and proc_untracked.stdout:
        for brut in proc_untracked.stdout.split("\0"):
            if not brut:
                continue
            chemin = Path(brut)
            if chemin.is_file():
                fichiers_non_suivis += 1
                lignes_non_suivies += _compter_lignes_fichier_texte(chemin)

    return ResumeDiffGit(
        insertions=insertions,
        suppressions=suppressions,
        lignes_non_suivies=lignes_non_suivies,
        fichiers_suivis_modifies=fichiers_suivis,
        fichiers_non_suivis=fichiers_non_suivis,
    )


def _lister_fichiers_python_agents(racine: Path = Path()) -> list[str]:
    """Liste les fichiers Python du sous-dépôt .agents/ (chemins POSIX triés)."""
    dossier_agents = racine / ".agents"
    if not dossier_agents.is_dir():
        return []
    exclus = {"__pycache__", ".venv", ".git"}
    fichiers: list[str] = []
    for chemin in dossier_agents.rglob("*.py"):
        if any(partie in exclus for partie in chemin.parts):
            continue
        fichiers.append(chemin.relative_to(racine).as_posix())
    return sorted(fichiers)


def construire_parseur() -> argparse.ArgumentParser:
    """Construit le parseur CLI de la Quality Gate."""
    parseur = argparse.ArgumentParser(
        description="Quality Gate NimzoLM — vérifications d'intégrité avant commit (lecture seule)."
    )
    parseur.add_argument(
        "--ignore-server",
        action="store_true",
        help="Ignore src/tests/test_server.py (utile en sandbox Windows pour éviter WinError 10013).",
    )
    parseur.add_argument(
        "--inclure-agents",
        action="store_true",
        help="Ajoute les vérifications du sous-dépôt .agents/ (ruff, ty, markdownlint, pytest si présent).",
    )
    parseur.add_argument(
        "--rapide",
        action="store_true",
        help="Mode rapide local : omet Rust, la couverture --cov sur Pytest et l'audit CVE réseau.",
    )
    return parseur


def construire_etapes(
    args: argparse.Namespace,
    *,
    a_node: bool,
    a_cargo: bool,
    racine: Path = Path(),
) -> list[EtapeVerification]:
    """Construit la liste ordonnée des étapes de vérification selon les options CLI."""
    cmd_pytest = ["uv", "run", "--no-sync", "pytest", "src/tests/"]
    if args.ignore_server:
        cmd_pytest.append("--ignore=src/tests/test_server.py")
    if not args.rapide:
        cmd_pytest.extend(["--cov", "--cov-report=term-missing:skip-covered"])
        if args.ignore_server:
            cmd_pytest.append("--cov-fail-under=0")

    description_pytest = (
        "Tests unitaires (mode rapide sans couverture)"
        if args.rapide
        else (
            "Intégrité des tests hors test_server.py (seuil couverture différé)"
            if args.ignore_server
            else "Intégrité des tests de régression et couverture >= 85 %"
        )
    )

    etapes: list[EtapeVerification] = [
        EtapeVerification(
            nom="Hooks Sécurité (detect-secrets)",
            commande=["uv", "run", "--no-sync", "pre-commit", "run", "detect-secrets", "--all-files"],
            description="Protection contre les secrets (sans redondance avec les linters)",
        ),
        EtapeVerification(
            nom="Hooks Taille Fichiers (check-large-files)",
            commande=["uv", "run", "--no-sync", "pre-commit", "run", "check-large-files", "--all-files"],
            description="Refuse tout fichier > 5 Mo hors drive/",
        ),
        EtapeVerification(
            nom="Linter Python (Ruff)",
            commande=["uv", "run", "--no-sync", "ruff", "check", "src/"],
            description="Conformité syntaxique et anti-patterns",
        ),
        EtapeVerification(
            nom="Formatage Python (Ruff Format)",
            commande=["uv", "run", "--no-sync", "ruff", "format", "--check", "src/"],
            description="Uniformité du formatage (120 caractères max)",
        ),
        EtapeVerification(
            nom="Dépendances Python (Deptry)",
            commande=["uv", "run", "--no-sync", "deptry", "src"],
            description="Détection des dépendances inutilisées, manquantes ou transitives",
        ),
        EtapeVerification(
            nom="Code Mort Python (Vulture)",
            commande=["uv", "run", "--no-sync", "vulture", "src", "--min-confidence", "70"],
            description="Détection de code mort dans src/ (confiance >= 70 %)",
        ),
        EtapeVerification(
            nom="Typage Statique (ty)",
            commande=["uv", "run", "--no-sync", "ty", "check", "src/"],
            description="Vérification statique Rust (narrowing, intersections, Pydantic natif)",
        ),
    ]

    if not args.rapide:
        etapes.extend(
            [
                EtapeVerification(
                    nom="Build Release Rust (Encodeur)",
                    commande=[
                        "cargo",
                        "build",
                        "--release",
                        "--manifest-path",
                        "tools/rust_binary_encoder/Cargo.toml",
                    ],
                    condition_active=a_cargo,
                    description="Pré-compilation du binaire rust_binary_encoder avant Pytest",
                ),
                EtapeVerification(
                    nom="Build Release Rust (Simulateur)",
                    commande=[
                        "cargo",
                        "build",
                        "--release",
                        "--manifest-path",
                        "tools/rust_board_simulator/Cargo.toml",
                    ],
                    condition_active=a_cargo,
                    description="Pré-compilation de la DLL/lib rust_board_simulator avant Pytest",
                ),
            ]
        )

    etapes.append(
        EtapeVerification(
            nom="Tests Unitaires (Pytest)",
            commande=cmd_pytest,
            description=description_pytest,
        )
    )

    if not args.rapide:
        etapes.extend(
            [
                EtapeVerification(
                    nom="Formatage Rust (Cargo Fmt - Encodeur)",
                    commande=["cargo", "fmt", "--manifest-path", "tools/rust_binary_encoder/Cargo.toml", "--check"],
                    condition_active=a_cargo,
                    description="Conformité rustfmt de l'encodeur binaire",
                ),
                EtapeVerification(
                    nom="Formatage Rust (Cargo Fmt - Simulateur)",
                    commande=["cargo", "fmt", "--manifest-path", "tools/rust_board_simulator/Cargo.toml", "--check"],
                    condition_active=a_cargo,
                    description="Conformité rustfmt du simulateur d'échiquier",
                ),
                EtapeVerification(
                    nom="Linter Rust (Cargo Clippy - Encodeur)",
                    commande=[
                        "cargo",
                        "clippy",
                        "--manifest-path",
                        "tools/rust_binary_encoder/Cargo.toml",
                        "--all-targets",
                        "--",
                        "-D",
                        "warnings",
                    ],
                    condition_active=a_cargo,
                    description="Vérification de l'encodeur binaire natif",
                ),
                EtapeVerification(
                    nom="Linter Rust (Cargo Clippy - Simulateur)",
                    commande=[
                        "cargo",
                        "clippy",
                        "--manifest-path",
                        "tools/rust_board_simulator/Cargo.toml",
                        "--all-targets",
                        "--",
                        "-D",
                        "warnings",
                    ],
                    condition_active=a_cargo,
                    description="Vérification du micro-simulateur d'échiquier natif",
                ),
                EtapeVerification(
                    nom="Tests Rust (Cargo Test - Encodeur)",
                    commande=["cargo", "test", "--manifest-path", "tools/rust_binary_encoder/Cargo.toml"],
                    condition_active=a_cargo,
                    description="Tests unitaires et bout-en-bout de l'encodeur binaire",
                ),
                EtapeVerification(
                    nom="Tests Rust (Cargo Test - Simulateur)",
                    commande=["cargo", "test", "--manifest-path", "tools/rust_board_simulator/Cargo.toml"],
                    condition_active=a_cargo,
                    description="Tests unitaires et FFI du simulateur d'échiquier",
                ),
            ]
        )

    etapes.extend(
        [
            EtapeVerification(
                nom="Formatage Web (Prettier)",
                commande=[
                    "npx",
                    "--no-install",
                    "prettier",
                    "--check",
                    "src/gui/**/*.{js,html,css}",
                    "src/tests/gui/**/*.js",
                    "eslint.config.js",
                    "package.json",
                    ".markdownlint-cli2.jsonc",
                ],
                condition_active=a_node,
                description="Uniformité Prettier (JS, HTML, CSS, tests GUI et configs JSON/ESLint)",
            ),
            EtapeVerification(
                nom="Linters Web (ESLint)",
                commande=[
                    "npx",
                    "--no-install",
                    "eslint",
                    "--max-warnings",
                    "0",
                    "src/gui/**/*.{js,html}",
                    "src/tests/gui/**/*.js",
                    "eslint.config.js",
                ],
                condition_active=a_node,
                description="JavaScript, HTML embarqué, tests GUI et config ESLint",
            ),
            EtapeVerification(
                nom="Linters Web (Stylelint)",
                commande=["npx", "--no-install", "stylelint", "--max-warnings", "0", "src/gui/**/*.css"],
                condition_active=a_node,
                description="CSS de l'interface GUI",
            ),
            EtapeVerification(
                nom="Linters Web (HTMLHint)",
                commande=["npx", "--no-install", "htmlhint", "src/gui/**/*.html"],
                condition_active=a_node,
                description="Structure HTML de l'interface GUI",
            ),
            EtapeVerification(
                nom="Tests Web (node --test)",
                commande=["node", "--test", "src/tests/gui/**/*.test.js"],
                condition_active=a_node,
                description="Tests unitaires natifs de la logique pure GUI",
            ),
            EtapeVerification(
                nom="Linter Markdown (markdownlint-cli2)",
                commande=["npx", "--no-install", "markdownlint-cli2", "**/*.md"],
                condition_active=a_node,
                description="Conformité de la documentation Markdown",
            ),
        ]
    )

    if args.inclure_agents and (racine / ".agents").is_dir():
        etapes.extend(
            [
                EtapeVerification(
                    nom="Linter Python .agents (Ruff)",
                    commande=["uv", "run", "--no-sync", "ruff", "check", ".agents/"],
                    description="Conformité syntaxique et anti-patterns dans .agents/",
                ),
                EtapeVerification(
                    nom="Formatage Python .agents (Ruff Format)",
                    commande=["uv", "run", "--no-sync", "ruff", "format", "--check", ".agents/"],
                    description="Uniformité du formatage dans .agents/ (120 caractères max)",
                ),
            ]
        )
        fichiers_py_agents = _lister_fichiers_python_agents(racine)
        if fichiers_py_agents:
            etapes.append(
                EtapeVerification(
                    nom="Typage Statique .agents (ty)",
                    commande=["uv", "run", "--no-sync", "ty", "check", *fichiers_py_agents],
                    description=f"Vérification statique explicite ({len(fichiers_py_agents)} fichier(s) .py)",
                )
            )
        etapes.append(
            EtapeVerification(
                nom="Linter Markdown .agents (markdownlint-cli2)",
                commande=["npx", "--no-install", "markdownlint-cli2", ".agents/**/*.md"],
                condition_active=a_node,
                description="Conformité Markdown du dépôt .agents/",
            )
        )

    if not args.rapide:
        etapes.append(
            EtapeVerification(
                nom="Audit Dépendances (Informatif)",
                commande=[
                    "uv",
                    "run",
                    "--no-sync",
                    "python",
                    "-m",
                    "nimzolm.utils.audit_dependances",
                    "--non-bloquant",
                    "--signal-alerte",
                ],
                description="Contrôle CVE non bloquant (Python, Rust, Node.js ; ignoré si hors ligne)",
                bloquant=False,
            )
        )

    return etapes


def main(argv: list[str] | None = None) -> None:
    """Point d'entrée principal de la Quality Gate."""
    args = construire_parseur().parse_args(argv)
    options_actives = [
        opt
        for opt, actif in (
            ("--rapide", args.rapide),
            ("--ignore-server", args.ignore_server),
            ("--inclure-agents", args.inclure_agents),
        )
        if actif
    ]
    sous_titre = "Mode strict zéro modification de fichier"
    if options_actives:
        sous_titre = f"{sous_titre} | Options : {', '.join(options_actives)}"

    console.print(
        Panel.fit(f"[bold cyan]Quality Gate — Rituel de Vérification avant Commit[/bold cyan]\n[dim]{sous_titre}[/dim]")
    )

    a_node = shutil.which("npx") is not None
    a_cargo = shutil.which("cargo") is not None
    etapes = construire_etapes(args, a_node=a_node, a_cargo=a_cargo)

    tableau = Table(title="Résultats de la Quality Gate", show_header=True, header_style="bold magenta")
    tableau.add_column("Vérification", style="bold")
    tableau.add_column("Statut", justify="center")
    tableau.add_column("Durée", justify="right")
    tableau.add_column("Détails", style="dim")

    details_erreurs: list[tuple[str, str]] = []
    alertes_non_bloquantes: list[tuple[str, str]] = []

    with console.status("[bold green]Exécution de la suite de vérifications..."):
        for etape in etapes:
            if not etape.condition_active:
                tableau.add_row(etape.nom, "[yellow]IGNORÉ[/yellow]", "-", "Outil non disponible sur le système")
                continue

            code, sortie, duree = executer_commande(etape.commande)
            if code == 0:
                tableau.add_row(etape.nom, "[green]PASSED[/green]", f"{duree:.1f}s", etape.description)
            elif not etape.bloquant:
                if code == 2:
                    tableau.add_row(
                        etape.nom,
                        "[yellow]ALERTE[/yellow]",
                        f"{duree:.1f}s",
                        "Vulnérabilité actionnable (non bloquant — lancer uv run task audit)",
                    )
                    alertes_non_bloquantes.append((etape.nom, sortie))
                else:
                    tableau.add_row(
                        etape.nom,
                        "[yellow]IGNORÉ[/yellow]",
                        f"{duree:.1f}s",
                        "Hors ligne ou outil absent (non bloquant)",
                    )
            else:
                tableau.add_row(etape.nom, "[red]FAILED[/red]", f"{duree:.1f}s", "Erreur détectée")
                details_erreurs.append((etape.nom, sortie))

    console.print(tableau)

    if alertes_non_bloquantes:
        console.print("\n[bold yellow]Alertes informatives (non bloquantes) :[/bold yellow]")
        for nom, sortie in alertes_non_bloquantes:
            console.print(
                Panel(
                    f"{sortie}\n\n[dim]Relancez [bold]uv run task audit[/bold] pour le détail complet et la remédiation.[/dim]",
                    title=f"[yellow]{nom}[/yellow]",
                    border_style="yellow",
                )
            )

    if details_erreurs:
        console.print("\n[bold red]Détails des échecs :[/bold red]")
        for nom, sortie in details_erreurs:
            console.print(Panel(sortie, title=f"[red]{nom}[/red]", border_style="red"))
        sys.exit(1)

    # Inspection Git
    _, git_statut, _ = executer_commande(["git", "status", "-sb"])
    console.print(Panel(git_statut, title="[bold green]État Git Actuel[/bold green]", border_style="green"))

    # Alerte CodeRabbit si le diff dépasse le seuil défini
    resume_diff = mesurer_volume_diff_git()
    if resume_diff is not None:
        detail_diff = (
            f"+{resume_diff.insertions} / -{resume_diff.suppressions} sur {resume_diff.fichiers_suivis_modifies} "
            f"fichier(s) suivi(s), +{resume_diff.lignes_non_suivies} ligne(s) sur {resume_diff.fichiers_non_suivis} "
            f"fichier(s) non suivi(s) = [bold]{resume_diff.total_lignes} ligne(s)[/bold]"
        )
        if resume_diff.total_lignes > SEUIL_DIFF_CODERABBIT:
            console.print(
                Panel(
                    f"{detail_diff}\n\n"
                    f"Seuil de {SEUIL_DIFF_CODERABBIT} lignes dépassé : une revue sémantique locale CodeRabbit "
                    f"est recommandée avant commit (subagent [bold]code-reviewer[/bold] ou [bold]/coderabbit:review[/bold]).\n"
                    "[dim]Pensez à vérifier l'absence de secrets avant d'inclure des fichiers non suivis.[/dim]",
                    title="[bold yellow]Revue CodeRabbit Recommandée (> 300 lignes)[/bold yellow]",
                    border_style="yellow",
                )
            )
        else:
            console.print(
                f"\n[dim]Diff Git total : {resume_diff.total_lignes} ligne(s) "
                f"(<= {SEUIL_DIFF_CODERABBIT}) — Revue CodeRabbit optionnelle.[/dim]"
            )

    if args.ignore_server:
        console.print(
            "\n[bold yellow]Rappel sandbox :[/bold yellow] lancer hors sandbox Windows : "
            "[bold]uv run --no-sync pytest src/tests/test_server.py[/bold]"
        )

    console.print("\n[bold green]Toutes les vérifications sont au vert ! Le code est prêt pour le commit.[/bold green]")


if __name__ == "__main__":
    main()
