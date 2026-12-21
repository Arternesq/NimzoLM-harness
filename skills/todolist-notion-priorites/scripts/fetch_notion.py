"""
Outil de lecture en direct de la To-Do List Notion de NimzoLM.

Ce script se connecte à l'API officielle de Notion en mode LECTURE SEULE
pour récupérer les tâches, leurs statuts, priorités, difficultés et assignations.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import dotenv
import httpx

CHEMIN_ENV_AGENTS = Path(__file__).resolve().parents[3] / ".env"

# Assure l'encodage UTF-8 sous Windows pour l'affichage console
if sys.platform == "win32":
    reconfigurer = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigurer):
        reconfigurer(encoding="utf-8")


class LecteurNotion:
    """Client en lecture seule pour l'API Notion de NimzoLM."""

    URL_BASE = "https://api.notion.com/v1"
    VERSION_NOTION = "2022-06-28"

    def __init__(self, cle_api: str | None = None) -> None:
        """Initialise le lecteur avec la clé API Notion."""
        dotenv.load_dotenv(CHEMIN_ENV_AGENTS)
        dotenv.load_dotenv()
        self.cle_api = cle_api or os.getenv("NOTION_API_KEY", "").strip()
        if not self.cle_api:
            raise ValueError(f"Clé API Notion introuvable. Définir NOTION_API_KEY dans {CHEMIN_ENV_AGENTS}.")
        self.en_tetes = {
            "Authorization": f"Bearer {self.cle_api}",
            "Notion-Version": self.VERSION_NOTION,
            "Content-Type": "application/json",
        }

    def lister_bases_de_donnees(self, client: httpx.Client | None = None) -> list[dict[str, Any]]:
        """Récupère toutes les bases de données accessibles par l'intégration avec pagination."""
        bases: list[dict[str, Any]] = []
        curseur: str | None = None
        gestionnaire = contextlib.nullcontext(client) if client is not None else httpx.Client(timeout=30.0)

        with gestionnaire as http_client:
            while True:
                corps: dict[str, Any] = {"filter": {"value": "database", "property": "object"}}
                if curseur:
                    corps["start_cursor"] = curseur

                reponse = http_client.post(
                    f"{self.URL_BASE}/search",
                    headers=self.en_tetes,
                    json=corps,
                )
                reponse.raise_for_status()
                donnees = reponse.json()
                bases.extend(donnees.get("results", []))

                if not donnees.get("has_more"):
                    break
                curseur = donnees.get("next_cursor")

        return bases

    def recuperer_taches_base(
        self,
        id_base: str,
        filtre: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
    ) -> list[dict[str, Any]]:
        """Interroge une base de données Notion avec pagination automatique."""
        taches: list[dict[str, Any]] = []
        curseur: str | None = None
        gestionnaire = contextlib.nullcontext(client) if client is not None else httpx.Client(timeout=30.0)

        with gestionnaire as http_client:
            while True:
                corps: dict[str, Any] = {}
                if filtre:
                    corps["filter"] = filtre
                if curseur:
                    corps["start_cursor"] = curseur

                reponse = http_client.post(
                    f"{self.URL_BASE}/databases/{id_base}/query",
                    headers=self.en_tetes,
                    json=corps,
                )
                reponse.raise_for_status()
                donnees = reponse.json()
                taches.extend(donnees.get("results", []))

                if not donnees.get("has_more"):
                    break
                curseur = donnees.get("next_cursor")

        return taches

    def extraire_taches_formatees(
        self,
        filtre_statut: str | None = None,
        filtre_priorite: str | None = None,
        filtre_assigne: str | None = None,
    ) -> list[dict[str, Any]]:
        """Extrait l'ensemble des tâches de toutes les bases de données du projet."""
        taches_formatees: list[dict[str, Any]] = []

        with httpx.Client(timeout=30.0) as client:
            bases = self.lister_bases_de_donnees(client=client)
            for base in bases:
                titre_brut = base.get("title", [])
                nom_categorie = "".join(bloc.get("plain_text", "") for bloc in titre_brut).strip() or "Général"
                id_base = base["id"]

                lignes = self.recuperer_taches_base(id_base, client=client)
                for ligne in lignes:
                    proprietes = ligne.get("properties", {})

                    # Extraction du nom complet de la tâche (concaténation de tous les segments rich_text)
                    prop_titre = proprietes.get("Tâche", {}).get("title", [])
                    nom_tache = "".join(bloc.get("plain_text", "") for bloc in prop_titre).strip() or "Sans titre"

                    # Extraction du statut
                    statut_obj = proprietes.get("Statut", {}).get("status")
                    statut = statut_obj.get("name", "Inconnu") if statut_obj else "Inconnu"

                    # Extraction de la priorité
                    prio_obj = proprietes.get("Priorité", {}).get("select")
                    priorite = prio_obj.get("name", "Non définie") if prio_obj else "Non définie"

                    # Extraction de la difficulté
                    diff_obj = proprietes.get("Difficulté", {}).get("select")
                    difficulte = diff_obj.get("name", "Non définie") if diff_obj else "Non définie"

                    # Extraction des personnes assignées
                    assignes_obj = proprietes.get("Assigné à", {}).get("multi_select", [])
                    assignes = [a.get("name", "") for a in assignes_obj]

                    # Extraction date limite
                    date_obj = proprietes.get("Date limite", {}).get("date")
                    date_limite = date_obj.get("start") if date_obj else None

                    # Filtrages optionnels
                    if filtre_statut and filtre_statut.lower() not in statut.lower():
                        continue
                    if filtre_priorite and filtre_priorite.lower() not in priorite.lower():
                        continue
                    if filtre_assigne and not any(filtre_assigne.lower() in ass.lower() for ass in assignes):
                        continue

                    taches_formatees.append(
                        {
                            "categorie": nom_categorie,
                            "tache": nom_tache,
                            "statut": statut,
                            "priorite": priorite,
                            "difficulte": difficulte,
                            "assignes": assignes,
                            "date_limite": date_limite,
                            "derniere_modification": ligne.get("last_edited_time"),
                            "url": ligne.get("url", ""),
                        }
                    )

        return taches_formatees


def afficher_tableau(taches: list[dict[str, Any]]) -> None:
    """Affiche les tâches regroupées par catégorie dans un format console lisible."""
    if not taches:
        sys.stdout.write("\nAucune tâche trouvée pour les critères spécifiés.\n")
        return

    # Tri par priorité puis catégorie
    ordre_prio = {
        "P1 Eat the Frog": 1,
        "P2 Urgent": 2,
        "P3 Important": 3,
        "P4 Accessoire": 4,
        "Non définie": 5,
    }

    taches_triees = sorted(
        taches,
        key=lambda x: (
            ordre_prio.get(x["priorite"], 99),
            x["categorie"],
            x["statut"],
        ),
    )

    categories: dict[str, list[dict[str, Any]]] = {}
    for t in taches_triees:
        categories.setdefault(t["categorie"], []).append(t)

    lignes_sortie = [
        f"\n{'=' * 90}",
        f"  TO-DO LIST NIMZOLM (Notion en direct - {len(taches)} tâche(s))",
        f"{'=' * 90}\n",
    ]

    for cat, items in categories.items():
        lignes_sortie.append(f"{cat.upper()} ({len(items)} tâche(s))")
        lignes_sortie.append("-" * 90)
        for it in items:
            statut_marqueur = {
                "À faire": "[ ]",
                "En cours": "[~]",
                "Terminé": "[x]",
            }.get(it["statut"], "[?]")

            prio = it["priorite"]
            assign = ", ".join(it["assignes"]) if it["assignes"] else "Non assigné"
            diff = it["difficulte"]
            lignes_sortie.append(
                f"  {statut_marqueur} ({it['statut']}) {it['tache']}\n"
                f"     Priorité: {prio} | Difficulté: {diff} | Assigné: {assign}"
            )
        lignes_sortie.append("")

    sys.stdout.write("\n".join(lignes_sortie) + "\n")


def main() -> None:
    """Point d'entrée CLI pour la commande notion."""
    parser = argparse.ArgumentParser(description="Consulter la To-Do List Notion de NimzoLM en lecture seule.")
    parser.add_argument(
        "--statut",
        choices=["faire", "cours", "termine", "tous"],
        default="tous",
        help="Filtrer par statut ('faire', 'cours', 'termine', 'tous')",
    )
    parser.add_argument(
        "--priorite",
        choices=["p1", "p2", "p3", "p4"],
        help="Filtrer par niveau de priorité (ex: p1, p2)",
    )
    parser.add_argument(
        "--assigne",
        help="Filtrer par personne assignée (ex: Alice, Bob)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Afficher le résultat au format JSON brut",
    )

    args = parser.parse_args()

    filtre_statut_map = {
        "faire": "À faire",
        "cours": "En cours",
        "termine": "Terminé",
        "tous": None,
    }

    filtre_priorite_map = {
        "p1": "P1",
        "p2": "P2",
        "p3": "P3",
        "p4": "P4",
    }

    try:
        lecteur = LecteurNotion()
        taches = lecteur.extraire_taches_formatees(
            filtre_statut=filtre_statut_map[args.statut],
            filtre_priorite=filtre_priorite_map.get(args.priorite) if args.priorite else None,
            filtre_assigne=args.assigne,
        )

        if args.json:
            sys.stdout.write(json.dumps(taches, ensure_ascii=False, indent=2) + "\n")
        else:
            afficher_tableau(taches)

    except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as err:
        sys.stderr.write(f"Erreur lors de la lecture Notion : {err}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
