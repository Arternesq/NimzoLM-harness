"""
Script autonome de veille technologique scientifique pour le projet NimzoLM.

Interroge 3 APIs gratuites sans clé obligatoire (arXiv, OpenAlex, HuggingFace Daily Papers),
filtre sur les fenêtres 7 jours / 30 jours / 1 an, score selon les axes de recherche NimzoLM,
dédoublonne et maintient une mémoire locale avec suivi de `derniere_recommandation` pour
les rappels espacés des papiers impactants et des classiques.
"""

###### 0 --- AVANT EXÉCUTION --- ######

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import stat
import sys
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import dotenv
import httpx
from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel, Field, ValidationError

###### 1 --- CONFIGURATION & CONSTANTES --- ######

DOSSIER_SKILL = Path(__file__).resolve().parent.parent
DOSSIER_DATA = DOSSIER_SKILL / "data"
CHEMIN_ENV_AGENTS = Path(__file__).resolve().parents[3] / ".env"
FICHIER_CLASSIQUES = DOSSIER_DATA / "classiques.json"
FICHIER_MEMOIRE = DOSSIER_DATA / "memoire_veille.json"

URL_ARXIV_API = "https://export.arxiv.org/api/query"
URL_ARXIV_HTML = "https://arxiv.org/html"
URL_AR5IV_HTML = "https://ar5iv.labs.arxiv.org/html"
URL_OPENALEX_API = "https://api.openalex.org/works"
URL_HF_DAILY_PAPERS = "https://huggingface.co/api/daily_papers"

ID_ARXIV_CHESSGPT = "arxiv:2306.09200"
DELAI_ARXIV_SECONDES = 3.1
DELAI_HTML_SECONDES = 0.6
DELAI_RAPPEL_DEFAUT_JOURS = 30
TIMEOUT_HTTP_SECONDES = 25.0
MAX_CARACTERES_FUTURE_WORK = 3500

AXES_LIBELLES: dict[str, str] = {
    "echecs_llm": "Échecs, Jeux & Transformers sans arbre",
    "interpretabilite": "Interprétabilité mécaniste & World Models",
    "commentaire_raisonnement": "Langage naturel, Commentaire & Raisonnement (CoT/RL)",
    "benchmarks_eval": "Benchmarks NLP & Évaluation de LLMs sur jeux",
    "archi_petits_llm": "Architecture & Efficacité petits LLMs (secondaire)",
}

### 1.1 Pondération des axes et mots-clés de scoring ###

POIDS_AXES: dict[str, float] = {
    "echecs_llm": 1.5,
    "interpretabilite": 1.35,
    "commentaire_raisonnement": 1.35,
    "benchmarks_eval": 1.25,
    "archi_petits_llm": 0.75,
}

MOTS_CLES_PAR_AXE: dict[str, list[tuple[str, float]]] = {
    "echecs_llm": [
        ("chess", 4.0),
        ("stockfish", 3.5),
        ("searchless", 3.5),
        ("maia", 2.5),
        ("prophylaxis", 3.5),
        ("board game", 2.0),
        ("othello", 2.0),
        ("shogi", 1.8),
        ("lichess", 3.0),
        ("elo", 1.8),
        ("glicko", 2.5),
        ("fen", 1.2),
        ("pgn", 2.0),
    ],
    "interpretabilite": [
        ("world model", 2.8),
        ("mechanistic interpretability", 3.0),
        ("linear probe", 2.8),
        ("probing", 2.0),
        ("sparse autoencoder", 2.5),
        ("transformerlens", 3.0),
        ("look-ahead", 2.5),
        ("lookahead", 2.5),
        ("board state", 3.0),
        ("emergent world", 3.0),
        ("circuit", 1.4),
        ("representation", 0.8),
    ],
    "commentaire_raisonnement": [
        ("chess commentary", 4.5),
        ("game commentary", 3.5),
        ("commentary generation", 3.0),
        ("strategic reasoning", 2.8),
        ("chain-of-thought", 1.8),
        ("grpo", 2.2),
        ("rlvr", 2.5),
        ("verifiable reward", 2.2),
        ("self-play", 2.2),
        ("reasoning model", 1.8),
    ],
    "benchmarks_eval": [
        ("chessbench", 4.5),
        ("gamebench", 4.0),
        ("game benchmark", 3.2),
        ("strategic benchmark", 2.8),
        ("llm benchmark", 1.8),
        ("reasoning benchmark", 2.0),
        ("legal move", 3.0),
        ("bradley-terry", 2.0),
        ("arena", 1.2),
    ],
    "archi_petits_llm": [
        ("small language model", 2.0),
        ("scaling law", 2.0),
        ("continual pre-training", 2.5),
        ("continual learning", 2.0),
        ("catastrophic forgetting", 2.2),
        ("kv cache", 2.2),
        ("kv-cache", 2.2),
        ("rope", 1.5),
        ("swiglu", 1.8),
        ("distillation", 1.5),
    ],
}


def _compiler_pattern_mot_cle(mot: str) -> re.Pattern[str]:
    """Compile un motif de mot-clé avec frontières de mot et pluriel anglais simple."""
    suffixe_pluriel = "" if mot.endswith("s") else "s?"
    return re.compile(rf"(?<!\w){re.escape(mot)}{suffixe_pluriel}(?!\w)", re.IGNORECASE)


MOTS_CLES_REGEX_PAR_AXE: dict[str, list[tuple[re.Pattern[str], float]]] = {
    axe: [(_compiler_pattern_mot_cle(mot), poids) for mot, poids in mots_cles]
    for axe, mots_cles in MOTS_CLES_PAR_AXE.items()
}

CONFERENCES_BIBTEX: tuple[str, ...] = (
    "neurips",
    "iclr",
    "icml",
    "acl",
    "emnlp",
    "naacl",
    "colm",
    "aaai",
    "kdd",
    "ijcai",
    "cvpr",
    "blackboxnlp",
)

### 1.2 Requêtes ciblées par source ###

REQUETES_ARXIV: list[tuple[str, str]] = [
    ("echecs_llm", "(ti:chess OR abs:chess) AND (cat:cs.AI OR cat:cs.LG OR cat:cs.CL OR cat:cs.GT)"),
    (
        "interpretabilite",
        (
            '(ti:"world model" OR ti:probing OR abs:"mechanistic interpretability" OR abs:"board state") '
            'AND (abs:chess OR abs:othello OR abs:"board game" OR abs:"language model") '
            "AND (cat:cs.LG OR cat:cs.CL OR cat:cs.AI)"
        ),
    ),
    (
        "commentaire_raisonnement",
        (
            '(abs:"game commentary" OR abs:"chess commentary" OR (abs:"strategic reasoning" AND abs:"language model")) '
            "AND (cat:cs.CL OR cat:cs.AI OR cat:cs.LG)"
        ),
    ),
    (
        "benchmarks_eval",
        (
            '(ti:benchmark OR ti:evaluating) AND (abs:chess OR abs:"board game" OR abs:"strategic reasoning") '
            'AND (abs:LLM OR abs:"language model") AND (cat:cs.CL OR cat:cs.AI OR cat:cs.LG)'
        ),
    ),
    (
        "archi_petits_llm",
        (
            '(ti:"continual pre-training" OR ti:"small language model" OR ti:"kv cache") '
            "AND (abs:transformer OR abs:scaling) AND (cat:cs.LG OR cat:cs.CL)"
        ),
    ),
]

REQUETES_OPENALEX: list[tuple[str, str]] = [
    ("echecs_llm", "chess language model transformer"),
    ("interpretabilite", "mechanistic interpretability world model board game"),
    ("commentaire_raisonnement", "chess commentary strategic reasoning LLM"),
    ("benchmarks_eval", "LLM benchmark strategic games chess"),
]

### 1.3 Configuration Future Work (lignée ChessGPT / NimzoLM) ###

MOTS_CLES_LIGNEE_CHESSGPT: list[tuple[str, float]] = [
    ("chessgpt", 6.0),
    ("chess", 3.0),
    ("commentary", 3.0),
    ("explain", 2.5),
    ("language model", 2.0),
    ("policy", 2.0),
    ("searchless", 2.5),
    ("world model", 2.0),
    ("look-ahead", 2.0),
    ("maia", 2.0),
    ("style", 1.5),
    ("skill", 1.5),
    ("prophylaxis", 3.0),
]

TITRES_SECTIONS_FUTURE_WORK_FORTS: tuple[str, ...] = (
    "future work",
    "future direction",
    "future research",
    "research direction",
    "further direction",
    "limitation",
    "open problem",
    "open question",
    "open challenge",
    "outlook",
    "further work",
)

TITRES_SECTIONS_FUTURE_WORK_ELARGIS: tuple[str, ...] = (
    *TITRES_SECTIONS_FUTURE_WORK_FORTS,
    "discussion",
    "conclusion",
    "broader impact",
)

MOTS_CLES_PHRASES_FUTURE_WORK: tuple[str, ...] = (
    "future work",
    "future direction",
    "future research",
    "for future",
    "in the future",
    "open question",
    "open problem",
    "limitation",
    "remain",
    "unexplored",
    "promising direction",
    "further investigation",
    "next step",
    "yet to be",
    "not yet",
    "would be interesting",
    "beyond the scope",
    "extending this",
    "left to future",
    "leave to future",
)

###### 2 --- MODÈLES PYDANTIC --- ######

StatutPapier = Literal["nouveau", "a_lire", "lu", "impactant", "ignore", "cite_dans_papier"]


class Papier(BaseModel):
    """Représentation normalisée d'un papier scientifique."""

    model_config = {"frozen": False}

    id: str = Field(..., description="Identifiant unique (ex: arxiv:2402.04494 ou openalex:W123)")
    titre: str
    auteurs: list[str] = Field(default_factory=list)
    date_publication: str = Field(..., description="Format YYYY-MM-DD")
    source: str
    url: str
    pdf_url: str | None = None
    resume: str = ""
    axe_principal: str = "echecs_llm"
    axes_detectes: list[str] = Field(default_factory=list)
    citations: int = 0
    upvotes_hf: int = 0
    score_pertinence: float = 0.0
    venue: str = ""
    est_classique: bool = False
    pourquoi_classique: str = ""


class EntreeMemoire(BaseModel):
    """Suivi persistant d'un papier dans la mémoire locale de veille."""

    model_config = {"frozen": False}

    id: str
    titre: str
    surnom: str = ""
    auteurs: list[str] = Field(default_factory=list)
    date_publication: str = ""
    url: str = ""
    axe_principal: str = "echecs_llm"
    statut: StatutPapier = "nouveau"
    impact: int = Field(default=3, ge=1, le=5)
    premiere_vue: str
    derniere_recommandation: str | None = None
    nb_recommandations: int = 0
    venue: str = ""
    est_classique: bool = False
    note: str = ""


class MemoireVeille(BaseModel):
    """Conteneur racine de la mémoire locale sérialisée en JSON."""

    model_config = {"frozen": False}

    version: int = 1
    derniere_mise_a_jour: str = ""
    papiers: dict[str, EntreeMemoire] = Field(default_factory=dict)


###### 3 --- UTILITAIRES DE NORMALISATION & PERSISTANCE ATOMIQUE --- ######


def aujourdhui_iso() -> str:
    """Retourne la date UTC courante au format YYYY-MM-DD."""
    return datetime.now(tz=UTC).strftime("%Y-%m-%d")


def nettoyer_texte(texte: str) -> str:
    """Compacte les espaces et sauts de ligne."""
    return re.sub(r"\s+", " ", texte or "").strip()


def normaliser_id_arxiv(brut: str) -> str:
    """Extrait l'identifiant arXiv sans suffixe de version (ex: 2402.04494v2 -> arxiv:2402.04494)."""
    correspondance = re.search(r"(\d{4}\.\d{4,5})(?:v\d+)?", brut)
    if correspondance:
        return f"arxiv:{correspondance.group(1)}"
    ancien = re.search(r"([a-z\-]+/\d{7})(?:v\d+)?", brut, flags=re.IGNORECASE)
    if ancien:
        return f"arxiv:{ancien.group(1).lower()}"
    return brut.strip()


def cle_titre(titre: str) -> str:
    """Clé normalisée pour dédoublonner deux papiers au titre identique."""
    return re.sub(r"[^a-z0-9]+", "", titre.lower())


def _cle_date_desc(date_iso: str) -> tuple[int, int, int]:
    """Retourne une clé de tri décroissante (-année, -mois, -jour) pour une date ISO."""
    correspondance = re.match(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", (date_iso or "").strip())
    if not correspondance:
        return (0, 0, 0)
    annee = int(correspondance.group(1))
    mois = int(correspondance.group(2) or 0)
    jour = int(correspondance.group(3) or 0)
    return (-annee, -mois, -jour)


def ecrire_json_atomique(cible: Path, contenu: dict[str, Any]) -> None:
    """Écriture atomique (.part -> flush + fsync -> chmod -> replace) sûre sur Windows."""
    cible.parent.mkdir(parents=True, exist_ok=True)
    temporaire = cible.with_suffix(cible.suffix + ".part")
    donnees = json.dumps(contenu, ensure_ascii=False, indent=2)
    try:
        with temporaire.open("w", encoding="utf-8") as f:
            f.write(donnees)
            f.flush()
            os.fsync(f.fileno())
        # Check : déverrouiller la cible si elle est en lecture seule avant remplacement
        if cible.exists():
            cible.chmod(stat.S_IWRITE)
        temporaire.replace(cible)
    except BaseException:
        if temporaire.exists():
            with contextlib.suppress(OSError):
                temporaire.unlink()
        raise


def charger_classiques() -> list[dict[str, Any]]:
    """Charge le catalogue des classiques curatés."""
    if not FICHIER_CLASSIQUES.exists():
        return []
    try:
        brut = json.loads(FICHIER_CLASSIQUES.read_text(encoding="utf-8"))
        return brut if isinstance(brut, list) else []
    except (OSError, ValueError):
        return []


def charger_memoire() -> MemoireVeille:
    """Charge ou initialise la mémoire locale en y injectant les classiques."""
    if FICHIER_MEMOIRE.exists():
        try:
            memoire = MemoireVeille.model_validate_json(FICHIER_MEMOIRE.read_text(encoding="utf-8"))
        except (OSError, ValidationError, ValueError) as exc:
            raise RuntimeError(
                f"Impossible de charger la mémoire de veille ({FICHIER_MEMOIRE}) : {exc}. "
                "Corriger ou archiver le fichier avant de relancer pour éviter toute perte d'historique."
            ) from exc
    else:
        memoire = MemoireVeille(derniere_mise_a_jour=aujourdhui_iso())

    # Synchronisation non destructive des classiques dans la mémoire
    date_jour = aujourdhui_iso()
    for classique in charger_classiques():
        pid = str(classique["id"])
        if pid not in memoire.papiers:
            memoire.papiers[pid] = EntreeMemoire(
                id=pid,
                titre=str(classique["titre"]),
                surnom=str(classique.get("surnom", "")),
                auteurs=list(classique.get("auteurs", [])),
                date_publication=f"{classique.get('annee', 2020)}-01-01",
                url=str(classique.get("url", "")),
                axe_principal=str(classique.get("axe", "echecs_llm")),
                statut="impactant",
                impact=int(classique.get("impact", 5)),
                premiere_vue=date_jour,
                venue=str(classique.get("venue", "")),
                est_classique=True,
                note=str(classique.get("pourquoi_classique", "")),
            )
        else:
            entree = memoire.papiers[pid]
            # Resynchronisation canonique des métadonnées sans écraser le suivi utilisateur
            entree.titre = str(classique["titre"])
            entree.surnom = str(classique.get("surnom", ""))
            entree.auteurs = list(classique.get("auteurs", []))
            entree.date_publication = f"{classique.get('annee', 2020)}-01-01"
            entree.url = str(classique.get("url", ""))
            entree.axe_principal = str(classique.get("axe", entree.axe_principal))
            entree.venue = str(classique.get("venue", ""))
            if not entree.est_classique:
                entree.est_classique = True
                entree.impact = max(entree.impact, int(classique.get("impact", 5)))
                if entree.statut == "nouveau":
                    entree.statut = "impactant"
                if not entree.note:
                    entree.note = str(classique.get("pourquoi_classique", ""))
    return memoire


def sauvegarder_memoire(memoire: MemoireVeille) -> None:
    """Sauvegarde atomiquement la mémoire sur disque."""
    memoire.derniere_mise_a_jour = aujourdhui_iso()
    ecrire_json_atomique(FICHIER_MEMOIRE, memoire.model_dump())


###### 4 --- COLLECTEURS API (ARXIV, OPENALEX, HUGGINGFACE) --- ######


def construire_headers_http() -> dict[str, str]:
    """Construit les en-têtes HTTP communs avec politesse OpenAlex/arXiv."""
    email = os.environ.get("OPENALEX_EMAIL", "").strip()
    user_agent = "NimzoLM-Veille/1.0"
    if email:
        user_agent = f"{user_agent} (mailto:{email})"
    return {"User-Agent": user_agent}


def construire_headers_hf() -> dict[str, str]:
    """Construit l'en-tête d'authentification HuggingFace à n'envoyer qu'à HuggingFace."""
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if hf_token:
        return {"Authorization": f"Bearer {hf_token}"}
    return {}


def collecter_arxiv(
    client: httpx.Client,
    axes_actifs: set[str],
    max_par_requete: int = 25,
) -> list[Papier]:
    """Interroge l'API Atom d'arXiv en respectant le délai de 3s entre requêtes."""
    resultats: list[Papier] = []
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    requetes = [(axe, q) for axe, q in REQUETES_ARXIV if axe in axes_actifs]

    for idx, (axe, requete) in enumerate(requetes):
        if idx > 0:
            time.sleep(DELAI_ARXIV_SECONDES)
        params: dict[str, str | int] = {
            "search_query": requete,
            "start": 0,
            "max_results": max_par_requete,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        try:
            reponse = client.get(URL_ARXIV_API, params=params, timeout=TIMEOUT_HTTP_SECONDES)
            reponse.raise_for_status()
            racine = ET.fromstring(reponse.text)  # noqa: S314
        except (httpx.HTTPError, ET.ParseError) as err:
            sys.stderr.write(f"[avertissement] arXiv ({axe}) indisponible : {err}\n")
            continue

        for entree in racine.findall("atom:entry", ns):
            id_brut = entree.findtext("atom:id", default="", namespaces=ns)
            titre = nettoyer_texte(entree.findtext("atom:title", default="", namespaces=ns))
            resume = nettoyer_texte(entree.findtext("atom:summary", default="", namespaces=ns))
            publie = entree.findtext("atom:published", default="", namespaces=ns)[:10]
            if not id_brut or not titre or not publie:
                continue

            pid = normaliser_id_arxiv(id_brut)
            auteurs = [
                nettoyer_texte(a.findtext("atom:name", default="", namespaces=ns))
                for a in entree.findall("atom:author", ns)
            ]
            arxiv_num = pid.removeprefix("arxiv:")
            resultats.append(
                Papier(
                    id=pid,
                    titre=titre,
                    auteurs=[a for a in auteurs if a],
                    date_publication=publie,
                    source="arXiv",
                    url=f"https://arxiv.org/abs/{arxiv_num}",
                    pdf_url=f"https://arxiv.org/pdf/{arxiv_num}.pdf",
                    resume=resume,
                    axe_principal=axe,
                )
            )
    return resultats


def reconstruire_abstract_openalex(index_inverse: dict[str, list[int]] | None) -> str:
    """Reconstruit le texte d'un abstract à partir de l'index inversé OpenAlex."""
    if not index_inverse:
        return ""
    mots_par_pos: dict[int, str] = {}
    for mot, positions in index_inverse.items():
        for pos in positions:
            mots_par_pos[pos] = mot
    return nettoyer_texte(" ".join(mots_par_pos[i] for i in sorted(mots_par_pos)))


def collecter_openalex(
    client: httpx.Client,
    axes_actifs: set[str],
    date_debut_an: str,
    max_par_requete: int = 15,
) -> list[Papier]:
    """Interroge OpenAlex sur la dernière année, trié par nombre de citations."""
    resultats: list[Papier] = []
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    email = os.environ.get("OPENALEX_EMAIL", "").strip()
    requetes = [(axe, q) for axe, q in REQUETES_OPENALEX if axe in axes_actifs]

    for axe, requete in requetes:
        params: dict[str, str | int] = {
            "search": requete,
            "filter": f"from_publication_date:{date_debut_an}",
            "sort": "cited_by_count:desc",
            "per-page": max_par_requete,
        }
        if email:
            params["mailto"] = email
        if api_key:
            params["api_key"] = api_key
        try:
            reponse = client.get(URL_OPENALEX_API, params=params, timeout=TIMEOUT_HTTP_SECONDES)
            reponse.raise_for_status()
            donnees = reponse.json()
        except (httpx.HTTPError, ValueError) as err:
            sys.stderr.write(f"[avertissement] OpenAlex ({axe}) indisponible : {err}\n")
            continue

        for item in donnees.get("results", []):
            titre = nettoyer_texte(str(item.get("title") or ""))
            date_pub = str(item.get("publication_date") or "")[:10]
            if not titre or not date_pub:
                continue

            # Extraire un ID arXiv si présent dans les emplacements/identifiants
            pid = f"openalex:{str(item.get('id', '')).rstrip('/').split('/')[-1]}"
            url_cible = str(item.get("doi") or item.get("id") or "")
            for loc in item.get("locations", []) or []:
                landing = str(loc.get("landing_page_url") or "")
                if "arxiv.org" in landing:
                    pid = normaliser_id_arxiv(landing)
                    url_cible = f"https://arxiv.org/abs/{pid.removeprefix('arxiv:')}"
                    break

            auteurs = [str(a.get("author", {}).get("display_name") or "") for a in (item.get("authorships") or [])[:12]]
            resume = reconstruire_abstract_openalex(item.get("abstract_inverted_index"))
            resultats.append(
                Papier(
                    id=pid,
                    titre=titre,
                    auteurs=[a for a in auteurs if a],
                    date_publication=date_pub,
                    source="OpenAlex",
                    url=url_cible,
                    resume=resume,
                    axe_principal=axe,
                    citations=int(item.get("cited_by_count") or 0),
                )
            )
    return resultats


def collecter_huggingface_daily(client: httpx.Client) -> list[Papier]:
    """Récupère les papiers tendance sur HuggingFace Daily Papers (sans clé obligatoire)."""
    resultats: list[Papier] = []
    try:
        reponse = client.get(
            URL_HF_DAILY_PAPERS,
            params={"limit": 60},
            headers=construire_headers_hf(),
            timeout=TIMEOUT_HTTP_SECONDES,
        )
        reponse.raise_for_status()
        elements = reponse.json()
    except (httpx.HTTPError, ValueError) as err:
        sys.stderr.write(f"[avertissement] HuggingFace Daily Papers indisponible : {err}\n")
        return resultats

    if not isinstance(elements, list):
        return resultats

    for item in elements:
        bloc = item.get("paper") if isinstance(item, dict) else None
        if not isinstance(bloc, dict):
            continue
        pid_brut = str(bloc.get("id") or "")
        titre = nettoyer_texte(str(bloc.get("title") or ""))
        resume = nettoyer_texte(str(bloc.get("summary") or ""))
        publie = str(bloc.get("publishedAt") or item.get("publishedAt") or "")[:10]
        if not pid_brut or not titre or not publie:
            continue

        pid = normaliser_id_arxiv(pid_brut)
        arxiv_num = pid.removeprefix("arxiv:")
        auteurs = [str(a.get("name") or "") for a in (bloc.get("authors") or []) if isinstance(a, dict)]
        resultats.append(
            Papier(
                id=pid,
                titre=titre,
                auteurs=[a for a in auteurs if a],
                date_publication=publie,
                source="HuggingFace Daily",
                url=f"https://arxiv.org/abs/{arxiv_num}",
                pdf_url=f"https://arxiv.org/pdf/{arxiv_num}.pdf",
                resume=resume,
                upvotes_hf=int(bloc.get("upvotes") or 0),
            )
        )
    return resultats


###### 5 --- SCORING, DÉDOUBLONNAGE & RAPPELS ESPACÉS --- ######


def scorer_papier(papier: Papier) -> Papier:
    """Calcule la pertinence thématique NimzoLM et identifie l'axe principal."""
    scores_par_axe: dict[str, float] = {}

    for axe, patterns in MOTS_CLES_REGEX_PAR_AXE.items():
        score_axe = 0.0
        for pattern, poids in patterns:
            if pattern.search(papier.titre):
                score_axe += poids * 2.0
            elif pattern.search(papier.resume):
                score_axe += poids
        if score_axe > 0.0:
            scores_par_axe[axe] = score_axe * POIDS_AXES[axe]

    if not scores_par_axe:
        papier.score_pertinence = 0.0
        return papier

    axe_gagnant = max(scores_par_axe, key=lambda k: scores_par_axe[k])
    papier.axe_principal = axe_gagnant
    papier.axes_detectes = [axe for axe, val in sorted(scores_par_axe.items(), key=lambda kv: -kv[1]) if val >= 2.0]

    # Bonus modéré pour citations OpenAlex et upvotes HuggingFace (sans écraser la pertinence)
    bonus_citations = min(5.0, (papier.citations**0.5) * 0.4) if papier.citations > 0 else 0.0
    bonus_hf = min(4.0, (papier.upvotes_hf**0.5) * 0.45) if papier.upvotes_hf > 0 else 0.0
    papier.score_pertinence = round(scores_par_axe[axe_gagnant] + bonus_citations + bonus_hf, 2)
    return papier


def dedoublonner_papiers(papiers: list[Papier]) -> list[Papier]:
    """Fusionne les doublons par ID puis par titre normalisé en conservant le meilleur signal."""
    par_id: dict[str, Papier] = {}
    par_titre: dict[str, str] = {}

    for p in papiers:
        cle_t = cle_titre(p.titre)
        id_existant = p.id if p.id in par_id else par_titre.get(cle_t)
        if id_existant and id_existant in par_id:
            existant = par_id[id_existant]
            existant.citations = max(existant.citations, p.citations)
            existant.upvotes_hf = max(existant.upvotes_hf, p.upvotes_hf)
            if len(p.resume) > len(existant.resume):
                existant.resume = p.resume
            if not existant.pdf_url and p.pdf_url:
                existant.pdf_url = p.pdf_url
            if not existant.venue and p.venue:
                existant.venue = p.venue
            if p.source not in existant.source:
                existant.source = f"{existant.source} + {p.source}"
            # Préférer l'ID arXiv si on fusionne OpenAlex + arXiv
            if existant.id.startswith("openalex:") and p.id.startswith("arxiv:"):
                del par_id[id_existant]
                existant.id = p.id
                existant.url = p.url
                par_id[existant.id] = existant
                par_titre[cle_t] = existant.id
        else:
            par_id[p.id] = p
            if cle_t:
                par_titre[cle_t] = p.id

    return [scorer_papier(p) for p in par_id.values()]


def jours_depuis(date_iso: str | None, reference: datetime) -> int | None:
    """Calcule le nombre de jours écoulés depuis une date ISO YYYY-MM-DD."""
    if not date_iso:
        return None
    try:
        dt = datetime.strptime(date_iso[:10], "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        return None
    return max(0, (reference - dt).days)


def selectionner_rappels_et_classiques(
    memoire: MemoireVeille,
    reference: datetime,
    delai_rappel_jours: int,
    nb_classiques: int = 2,
    nb_rappels: int = 2,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Sélectionne les classiques à découvrir/revoir et les papiers impactants à relire."""
    classiques_candidats: list[tuple[int, int, EntreeMemoire]] = []
    rappels_candidats: list[tuple[int, int, EntreeMemoire]] = []

    for entree in memoire.papiers.values():
        if entree.statut == "ignore":
            continue
        ecoule = jours_depuis(entree.derniere_recommandation, reference)
        # Jamais recommandé (ecoule is None) ou délai dépassé
        if ecoule is not None and ecoule < delai_rappel_jours:
            continue
        priorite_anciennete = 99999 if ecoule is None else ecoule
        if entree.est_classique:
            classiques_candidats.append((entree.impact, priorite_anciennete, entree))
        elif ecoule is not None and (entree.statut in ("impactant", "a_lire") or entree.impact >= 4):
            rappels_candidats.append((entree.impact, priorite_anciennete, entree))

    classiques_candidats.sort(key=lambda t: (-t[0], -t[1]))
    rappels_candidats.sort(key=lambda t: (-t[0], -t[1]))

    classiques_sel = [
        {
            **e.model_dump(),
            "jours_depuis_recommandation": jours_depuis(e.derniere_recommandation, reference),
        }
        for _, _, e in classiques_candidats[:nb_classiques]
    ]
    rappels_sel = [
        {
            **e.model_dump(),
            "jours_depuis_recommandation": jours_depuis(e.derniere_recommandation, reference),
        }
        for _, _, e in rappels_candidats[:nb_rappels]
    ]
    return classiques_sel, rappels_sel


###### 6 --- EXTRACTION FUTURE WORK (LIGNÉE CHESSGPT) --- ######


def scorer_proximite_chessgpt(entree: EntreeMemoire) -> float:
    """Évalue la proximité d'un papier avec ChessGPT et la trajectoire NimzoLM."""
    if not entree.id.startswith("arxiv:") or entree.statut == "ignore":
        return 0.0

    texte_titre = entree.titre.lower()
    texte_note = entree.note.lower()
    score = 20.0 if entree.id == ID_ARXIV_CHESSGPT else 0.0

    for mot, poids in MOTS_CLES_LIGNEE_CHESSGPT:
        if mot in texte_titre:
            score += poids * 2.0
        elif mot in texte_note:
            score += poids

    # Bonus pour les axes cœurs (échecs + commentaire + interprétabilité) et l'impact
    if entree.axe_principal in ("echecs_llm", "commentaire_raisonnement", "interpretabilite"):
        score *= 1.25
    if entree.est_classique:
        score += 3.0
    score += entree.impact * 0.8
    return round(score, 2)


def collecter_citants_chessgpt(client: httpx.Client, max_resultats: int = 12) -> list[Papier]:
    """Récupère via OpenAlex les papiers arXiv qui citent directement ChessGPT (2306.09200)."""
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    email = os.environ.get("OPENALEX_EMAIL", "").strip()
    params_base: dict[str, str | int] = {}
    if email:
        params_base["mailto"] = email
    if api_key:
        params_base["api_key"] = api_key

    try:
        rep_seed = client.get(
            URL_OPENALEX_API,
            params={
                **params_base,
                "search": "ChessGPT Bridging Policy Learning and Language Modeling",
                "per-page": 5,
            },
            timeout=TIMEOUT_HTTP_SECONDES,
        )
        rep_seed.raise_for_status()
        candidats = rep_seed.json().get("results", [])
    except (httpx.HTTPError, ValueError) as err:
        sys.stderr.write(f"[avertissement] Résolution OpenAlex de ChessGPT échouée : {err}\n")
        return []

    id_openalex_chessgpt = ""
    for item in candidats:
        titre = str(item.get("title") or "").lower()
        if "chessgpt" in titre:
            id_openalex_chessgpt = str(item.get("id") or "").rstrip("/").split("/")[-1]
            break
    if not id_openalex_chessgpt:
        return []

    try:
        rep_cites = client.get(
            URL_OPENALEX_API,
            params={
                **params_base,
                "filter": f"cites:{id_openalex_chessgpt}",
                "sort": "publication_date:desc",
                "per-page": max_resultats * 2,
            },
            timeout=TIMEOUT_HTTP_SECONDES,
        )
        rep_cites.raise_for_status()
        items = rep_cites.json().get("results", [])
    except (httpx.HTTPError, ValueError) as err:
        sys.stderr.write(f"[avertissement] Collecte des citants ChessGPT échouée : {err}\n")
        return []

    resultats: list[Papier] = []
    for item in items:
        titre = nettoyer_texte(str(item.get("title") or ""))
        date_pub = str(item.get("publication_date") or "")[:10]
        if not titre or not date_pub:
            continue

        pid_arxiv = ""
        for loc in item.get("locations", []) or []:
            landing = str(loc.get("landing_page_url") or "")
            pdf_loc = str(loc.get("pdf_url") or "")
            if "arxiv.org" in landing:
                pid_arxiv = normaliser_id_arxiv(landing)
                break
            if "arxiv.org" in pdf_loc:
                pid_arxiv = normaliser_id_arxiv(pdf_loc)
                break
        if not pid_arxiv.startswith("arxiv:"):
            continue

        arxiv_num = pid_arxiv.removeprefix("arxiv:")
        auteurs = [str(a.get("author", {}).get("display_name") or "") for a in (item.get("authorships") or [])[:10]]
        resume = reconstruire_abstract_openalex(item.get("abstract_inverted_index"))
        papier = scorer_papier(
            Papier(
                id=pid_arxiv,
                titre=titre,
                auteurs=[a for a in auteurs if a],
                date_publication=date_pub,
                source="OpenAlex (cite ChessGPT)",
                url=f"https://arxiv.org/abs/{arxiv_num}",
                pdf_url=f"https://arxiv.org/pdf/{arxiv_num}.pdf",
                resume=resume,
                citations=int(item.get("cited_by_count") or 0),
            )
        )
        resultats.append(papier)
        if len(resultats) >= max_resultats:
            break

    return resultats


def _filtrer_paragraphes_future_work(paragraphes: list[str], *, section_forte: bool) -> list[str]:
    """Conserve les paragraphes pertinents pour le Future Work / Limitations."""
    retenus: list[str] = []
    for brut in paragraphes:
        propre = nettoyer_texte(brut)
        if len(propre) < 40:
            continue
        bas = propre.lower()
        if section_forte or any(mot in bas for mot in MOTS_CLES_PHRASES_FUTURE_WORK):
            retenus.append(propre)
    return retenus


def extraire_sections_future_work_html(html: str) -> list[dict[str, str]]:
    """Extrait les sections Future Work, Limitations, Discussion et Conclusion depuis arXiv/ar5iv HTML."""
    soupe = BeautifulSoup(html, "html.parser")
    sections_trouvees: list[tuple[int, str, str]] = []
    titres_vus: set[str] = set()

    for section in soupe.find_all("section"):
        entete = section.find(["h1", "h2", "h3", "h4", "h5"])
        if not isinstance(entete, Tag):
            continue
        titre_sec = nettoyer_texte(entete.get_text(" ", strip=True))
        titre_bas = titre_sec.lower()
        if not titre_sec or titre_bas in titres_vus:
            continue
        if not any(cle in titre_bas for cle in TITRES_SECTIONS_FUTURE_WORK_ELARGIS):
            continue

        est_forte = any(cle in titre_bas for cle in TITRES_SECTIONS_FUTURE_WORK_FORTS)
        paragraphes_bruts = [p.get_text(" ", strip=True) for p in section.find_all("p", recursive=False)]
        if not paragraphes_bruts:
            paragraphes_bruts = [p.get_text(" ", strip=True) for p in section.find_all("p")]
        paragraphes = _filtrer_paragraphes_future_work(paragraphes_bruts, section_forte=est_forte)
        if not paragraphes:
            continue

        titres_vus.add(titre_bas)
        priorite = 0 if est_forte else 1
        sections_trouvees.append((priorite, titre_sec, "\n\n".join(paragraphes)))

    # Fallback si le document n'utilise pas de balises <section> standards : fin de document
    if not sections_trouvees:
        tous_p = [p.get_text(" ", strip=True) for p in soupe.find_all("p")]
        fin_doc = _filtrer_paragraphes_future_work(tous_p[-25:], section_forte=False)
        if fin_doc:
            sections_trouvees.append((2, "Extraits fin d'article (Future Work / Limitations)", "\n\n".join(fin_doc)))

    sections_trouvees.sort(key=lambda item: item[0])

    extraits: list[dict[str, str]] = []
    budget = MAX_CARACTERES_FUTURE_WORK
    for _, titre_sec, contenu in sections_trouvees:
        if budget <= 120:
            break
        extrait = contenu[:budget].rstrip()
        if len(contenu) > budget:
            extrait = f"{extrait} [...]"
        extraits.append({"section": titre_sec, "texte": extrait})
        budget -= len(extrait)

    return extraits


def recuperer_future_work_papier(client: httpx.Client, arxiv_id: str) -> tuple[str, list[dict[str, str]]]:
    """Télécharge la version HTML arXiv (avec fallback ar5iv) et en extrait le Future Work."""
    num = arxiv_id.removeprefix("arxiv:")
    sources = [
        ("arxiv_html", f"{URL_ARXIV_HTML}/{num}"),
        ("ar5iv", f"{URL_AR5IV_HTML}/{num}"),
    ]
    for nom_source, url in sources:
        try:
            reponse = client.get(url, timeout=TIMEOUT_HTTP_SECONDES)
            if reponse.status_code != 200 or "text/html" not in reponse.headers.get("content-type", ""):
                continue
            sections = extraire_sections_future_work_html(reponse.text)
            if sections:
                return nom_source, sections
        except httpx.HTTPError:
            continue
    return "indisponible", []


###### 7 --- GÉNÉRATION BIBTEX --- ######


_PATTERN_TOKEN_BIBTEX = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")


def _proteger_titre_bibtex(titre: str) -> str:
    """Protège par accolades les sigles et noms en CamelCase d'un titre BibTeX."""

    def _remplacer(correspondance: re.Match[str]) -> str:
        token = correspondance.group(0)
        if sum(1 for c in token if c.isupper()) >= 2 or any(c.isupper() for c in token[1:]):
            return f"{{{token}}}"
        return token

    resultat: list[str] = []
    tampon: list[str] = []
    profondeur = 0
    for car in titre:
        if car == "{":
            if profondeur == 0 and tampon:
                resultat.append(_PATTERN_TOKEN_BIBTEX.sub(_remplacer, "".join(tampon)))
                tampon.clear()
            profondeur += 1
            resultat.append(car)
        elif car == "}" and profondeur > 0:
            profondeur -= 1
            resultat.append(car)
        elif profondeur == 0:
            tampon.append(car)
        else:
            resultat.append(car)
    if tampon:
        resultat.append(_PATTERN_TOKEN_BIBTEX.sub(_remplacer, "".join(tampon)))
    return "".join(resultat)


def generer_bibtex_entree(entree: EntreeMemoire, cles_utilisees: set[str] | None = None) -> str:
    """Formate une entrée BibTeX prête à coller dans un papier LaTeX."""
    premier_auteur = entree.auteurs[0].split()[-1].lower() if entree.auteurs else "inconnu"
    premier_auteur = re.sub(r"[^a-z]", "", premier_auteur) or "auteur"
    annee = entree.date_publication[:4] if len(entree.date_publication) >= 4 else "2026"
    mot_titre = next((m.lower() for m in re.findall(r"[A-Za-z]{4,}", entree.titre)), "paper")
    cle_base = f"{premier_auteur}{annee}{mot_titre}"
    cle = cle_base
    if cles_utilisees is not None:
        if cle in cles_utilisees:
            cle_trouvee: str | None = None
            for code in range(ord("b"), ord("z") + 1):
                candidate = f"{cle_base}{chr(code)}"
                if candidate not in cles_utilisees:
                    cle_trouvee = candidate
                    break
            if cle_trouvee is None:
                indice = 2
                while f"{cle_base}_{indice}" in cles_utilisees:
                    indice += 1
                cle_trouvee = f"{cle_base}_{indice}"
            cle = cle_trouvee
        cles_utilisees.add(cle)

    auteurs_str = " and ".join(entree.auteurs) if entree.auteurs else "Unknown"
    titre_protege = _proteger_titre_bibtex(entree.titre)

    venue_propre = entree.venue.strip()
    est_conference = bool(venue_propre) and any(c in venue_propre.lower() for c in CONFERENCES_BIBTEX)
    type_entree = "inproceedings" if est_conference else "article"

    lignes = [
        f"@{type_entree}{{{cle},",
        f"  title = {{{titre_protege}}},",
        f"  author = {{{auteurs_str}}},",
        f"  year = {{{annee}}},",
    ]
    if est_conference:
        lignes.append(f"  booktitle = {{{venue_propre}}},")
    elif venue_propre and not venue_propre.lower().startswith("arxiv"):
        lignes.append(f"  journal = {{{venue_propre}}},")
    if entree.id.startswith("arxiv:"):
        arxiv_id = entree.id.removeprefix("arxiv:")
        lignes.append(f"  eprint = {{{arxiv_id}}},")
        lignes.append("  archivePrefix = {arXiv},")
    if entree.url:
        lignes.append(f"  url = {{{entree.url}}},")
    lignes.append("}")
    return "\n".join(lignes)


def resoudre_papier_arxiv(client: httpx.Client, arxiv_id: str) -> EntreeMemoire | None:
    """Résout les métadonnées d'un identifiant arXiv via l'API Atom sans modifier la mémoire."""
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    num = arxiv_id.removeprefix("arxiv:")
    try:
        reponse = client.get(URL_ARXIV_API, params={"id_list": num}, timeout=TIMEOUT_HTTP_SECONDES)
        reponse.raise_for_status()
        racine = ET.fromstring(reponse.text)  # noqa: S314
    except (httpx.HTTPError, ET.ParseError) as err:
        sys.stderr.write(f"[avertissement] Résolution arXiv ({arxiv_id}) échouée : {err}\n")
        return None

    entree_xml = racine.find("atom:entry", ns)
    if entree_xml is None:
        return None
    titre = nettoyer_texte(entree_xml.findtext("atom:title", default="", namespaces=ns))
    if not titre:
        return None
    publie = entree_xml.findtext("atom:published", default="", namespaces=ns)[:10]
    auteurs = [
        nettoyer_texte(a.findtext("atom:name", default="", namespaces=ns))
        for a in entree_xml.findall("atom:author", ns)
    ]
    return EntreeMemoire(
        id=f"arxiv:{num}",
        titre=titre,
        auteurs=[a for a in auteurs if a],
        date_publication=publie,
        url=f"https://arxiv.org/abs/{num}",
        premiere_vue=aujourdhui_iso(),
    )


###### 8 --- COMMANDES CLI --- ######


def cmd_collecter(args: argparse.Namespace) -> int:
    """Exécute la collecte multi-sources, filtre par fenêtre et renvoie le JSON structuré."""
    maintenant = datetime.now(tz=UTC)
    date_7j = (maintenant - timedelta(days=7)).strftime("%Y-%m-%d")
    date_30j = (maintenant - timedelta(days=30)).strftime("%Y-%m-%d")
    date_1an = (maintenant - timedelta(days=365)).strftime("%Y-%m-%d")

    axes_actifs = set(AXES_LIBELLES.keys()) if args.axe == "tous" else {args.axe}
    memoire = charger_memoire()

    papiers_bruts: list[Papier] = []
    with httpx.Client(headers=construire_headers_http(), follow_redirects=True) as client:
        if not args.sans_arxiv:
            papiers_bruts.extend(collecter_arxiv(client, axes_actifs, max_par_requete=args.max_par_requete))
        if not args.sans_openalex:
            papiers_bruts.extend(collecter_openalex(client, axes_actifs, date_debut_an=date_1an, max_par_requete=15))
        if not args.sans_hf:
            papiers_bruts.extend(collecter_huggingface_daily(client))

    papiers_uniques = dedoublonner_papiers(papiers_bruts)

    # Filtrer les papiers hors-sujet (score minimal plus strict pour l'axe secondaire)
    pertinents: list[Papier] = []
    for p in papiers_uniques:
        seuil = 3.5 if p.axe_principal == "archi_petits_llm" else 2.5
        if p.score_pertinence < seuil:
            continue
        entree_mem = memoire.papiers.get(p.id)
        if entree_mem and entree_mem.statut == "ignore":
            continue
        pertinents.append(p)

    # Enregistrer les nouveaux papiers vus dans la mémoire (sans encore marquer derniere_recommandation)
    date_jour = aujourdhui_iso()
    for p in pertinents:
        if p.id not in memoire.papiers:
            memoire.papiers[p.id] = EntreeMemoire(
                id=p.id,
                titre=p.titre,
                auteurs=p.auteurs[:8],
                date_publication=p.date_publication,
                url=p.url,
                axe_principal=p.axe_principal,
                statut="nouveau",
                impact=4 if p.score_pertinence >= 8.0 or p.citations >= 30 else 3,
                premiere_vue=date_jour,
                venue=p.venue,
            )
    sauvegarder_memoire(memoire)

    def trier_et_couper(liste: list[Papier], limite: int) -> list[dict[str, Any]]:
        liste_triee = sorted(
            liste, key=lambda x: (-x.score_pertinence, -x.citations, _cle_date_desc(x.date_publication))
        )
        sortie: list[dict[str, Any]] = []
        for p in liste_triee[:limite]:
            entree_m = memoire.papiers.get(p.id)
            sortie.append(
                {
                    **p.model_dump(),
                    "statut_memoire": entree_m.statut if entree_m else "nouveau",
                    "derniere_recommandation": entree_m.derniere_recommandation if entree_m else None,
                }
            )
        return sortie

    fenetre_7j = [p for p in pertinents if p.date_publication >= date_7j]
    fenetre_30j = [p for p in pertinents if date_30j <= p.date_publication < date_7j]
    fenetre_1an = [p for p in pertinents if date_1an <= p.date_publication < date_30j]

    classiques_sel, rappels_sel = selectionner_rappels_et_classiques(
        memoire,
        reference=maintenant,
        delai_rappel_jours=args.delai_rappel,
    )

    rapport = {
        "date_collecte": date_jour,
        "fenetres": {"7j": date_7j, "30j": date_30j, "1an": date_1an},
        "compteurs": {
            "bruts": len(papiers_bruts),
            "pertinents": len(pertinents),
            "7j": len(fenetre_7j),
            "30j": len(fenetre_30j),
            "1an": len(fenetre_1an),
            "total_memoire": len(memoire.papiers),
        },
        "derniers_7_jours": trier_et_couper(fenetre_7j, args.limite),
        "dernier_mois": trier_et_couper(fenetre_30j, args.limite),
        "derniere_annee": trier_et_couper(fenetre_1an, args.limite),
        "rappels_impactants": rappels_sel,
        "classiques_a_ne_pas_louper": classiques_sel,
    }

    sys.stdout.write(json.dumps(rapport, ensure_ascii=False, indent=2) + "\n")
    return 0


def cmd_enregistrer_recommandation(args: argparse.Namespace) -> int:
    """Enregistre la date du jour comme derniere_recommandation pour les IDs fournis."""
    memoire = charger_memoire()
    date_jour = aujourdhui_iso()
    maj: list[str] = []
    inconnus: list[str] = []

    for pid in args.ids:
        pid_norm = normaliser_id_arxiv(pid) if "arxiv" in pid.lower() or re.match(r"^\d{4}\.\d{4,5}", pid) else pid
        entree = memoire.papiers.get(pid_norm) or memoire.papiers.get(pid)
        if entree:
            entree.derniere_recommandation = date_jour
            entree.nb_recommandations += 1
            maj.append(entree.id)
        else:
            inconnus.append(pid)

    sauvegarder_memoire(memoire)
    sys.stdout.write(
        json.dumps({"date": date_jour, "mis_a_jour": maj, "inconnus": inconnus}, ensure_ascii=False, indent=2) + "\n"
    )
    return 0


def cmd_marquer(args: argparse.Namespace) -> int:
    """Met à jour le statut, la note d'impact et un commentaire pour un papier."""
    memoire = charger_memoire()
    pid = normaliser_id_arxiv(args.id) if re.match(r"^(arxiv:)?\d{4}\.\d{4,5}", args.id) else args.id
    entree = memoire.papiers.get(pid)
    if not entree:
        sys.stdout.write(
            json.dumps({"erreur": f"Papier introuvable dans la mémoire : {pid}"}, ensure_ascii=False) + "\n"
        )
        return 1

    if args.statut:
        entree.statut = args.statut
    if args.impact is not None:
        entree.impact = args.impact
    if args.note is not None:
        entree.note = args.note

    sauvegarder_memoire(memoire)
    sys.stdout.write(json.dumps({"ok": True, "papier": entree.model_dump()}, ensure_ascii=False, indent=2) + "\n")
    return 0


def cmd_bibtex(args: argparse.Namespace) -> int:
    """Affiche le bloc BibTeX pour un ou plusieurs identifiants."""
    memoire = charger_memoire()
    blocs: list[str] = []
    introuvables = 0
    client_arxiv: httpx.Client | None = None
    nb_appels_arxiv = 0
    cles_utilisees: set[str] = set()

    try:
        for pid in args.ids:
            est_arxiv = bool(re.match(r"^(arxiv:)?(?:\d{4}\.\d{4,5}|[a-z\-]+/\d{7})", pid, flags=re.IGNORECASE))
            pid_norm = normaliser_id_arxiv(pid) if est_arxiv else pid
            entree = memoire.papiers.get(pid_norm)
            if entree is None and pid_norm.startswith("arxiv:"):
                if client_arxiv is None:
                    client_arxiv = httpx.Client(headers=construire_headers_http(), follow_redirects=True)
                if nb_appels_arxiv > 0:
                    time.sleep(DELAI_ARXIV_SECONDES)
                nb_appels_arxiv += 1
                entree = resoudre_papier_arxiv(client_arxiv, pid_norm)
            if entree is not None:
                blocs.append(generer_bibtex_entree(entree, cles_utilisees=cles_utilisees))
            else:
                introuvables += 1
                sys.stderr.write(f"% Introuvable : {pid}\n")
    finally:
        if client_arxiv is not None:
            client_arxiv.close()

    if blocs:
        sys.stdout.write("\n\n".join(blocs) + "\n")
    return 1 if introuvables else 0


def cmd_future_work(args: argparse.Namespace) -> int:
    """Extrait les sections Future Work / Limitations des papiers les plus liés à ChessGPT."""
    memoire = charger_memoire()
    cibles: list[tuple[float, EntreeMemoire]] = []

    with httpx.Client(headers=construire_headers_http(), follow_redirects=True) as client:
        if args.citant_chessgpt:
            citants = collecter_citants_chessgpt(client, max_resultats=max(8, args.limite))
            date_jour = aujourdhui_iso()
            for p in citants:
                if p.id not in memoire.papiers:
                    memoire.papiers[p.id] = EntreeMemoire(
                        id=p.id,
                        titre=p.titre,
                        auteurs=p.auteurs[:8],
                        date_publication=p.date_publication,
                        url=p.url,
                        axe_principal=p.axe_principal,
                        statut="nouveau",
                        impact=4 if p.score_pertinence >= 7.0 or p.citations >= 15 else 3,
                        premiere_vue=date_jour,
                        note="Citant direct de ChessGPT (collecté via OpenAlex).",
                    )
            sauvegarder_memoire(memoire)

        if args.ids:
            for pid in args.ids:
                pid_norm = (
                    normaliser_id_arxiv(pid) if "arxiv" in pid.lower() or re.match(r"^\d{4}\.\d{4,5}", pid) else pid
                )
                entree = memoire.papiers.get(pid_norm)
                if entree:
                    cibles.append((scorer_proximite_chessgpt(entree), entree))
                elif pid_norm.startswith("arxiv:"):
                    arxiv_num = pid_norm.removeprefix("arxiv:")
                    cibles.append(
                        (
                            10.0,
                            EntreeMemoire(
                                id=pid_norm,
                                titre=f"Papier {pid_norm}",
                                url=f"https://arxiv.org/abs/{arxiv_num}",
                                premiere_vue=aujourdhui_iso(),
                            ),
                        )
                    )
        else:
            for entree in memoire.papiers.values():
                if args.sans_chessgpt and entree.id == ID_ARXIV_CHESSGPT:
                    continue
                score = scorer_proximite_chessgpt(entree)
                if score >= 8.0:
                    cibles.append((score, entree))
            cibles.sort(key=lambda t: (-t[0], -t[1].impact, _cle_date_desc(t[1].date_publication)))
            cibles = cibles[: args.limite]

        analyses: list[dict[str, Any]] = []
        nb_reussis = 0
        for idx, (score_prox, entree) in enumerate(cibles):
            if idx > 0:
                time.sleep(DELAI_HTML_SECONDES)
            source_texte, extraits = recuperer_future_work_papier(client, entree.id)
            if extraits:
                nb_reussis += 1
            analyses.append(
                {
                    "id": entree.id,
                    "titre": entree.titre,
                    "auteurs": entree.auteurs[:6],
                    "date_publication": entree.date_publication,
                    "url": entree.url,
                    "axe_principal": entree.axe_principal,
                    "score_proximite_chessgpt": score_prox,
                    "source_texte": source_texte,
                    "extraits_future_work": extraits,
                }
            )

    rapport = {
        "date_analyse": aujourdhui_iso(),
        "nb_papiers_analyses": len(analyses),
        "nb_extraits_reussis": nb_reussis,
        "papiers": analyses,
    }
    sys.stdout.write(json.dumps(rapport, ensure_ascii=False, indent=2) + "\n")
    return 0


def cmd_statut(args: argparse.Namespace) -> int:
    """Affiche l'état synthétique de la mémoire de veille et les prochains rappels."""
    memoire = charger_memoire()
    maintenant = datetime.now(tz=UTC)
    repartition: dict[str, int] = {}
    for entree in memoire.papiers.values():
        repartition[entree.statut] = repartition.get(entree.statut, 0) + 1

    classiques_sel, rappels_sel = selectionner_rappels_et_classiques(
        memoire,
        reference=maintenant,
        delai_rappel_jours=args.delai_rappel,
        nb_classiques=5,
        nb_rappels=5,
    )
    resume = {
        "fichier_memoire": str(FICHIER_MEMOIRE),
        "total_papiers": len(memoire.papiers),
        "repartition_statuts": repartition,
        "prochains_classiques": [{"id": c["id"], "titre": c["titre"], "impact": c["impact"]} for c in classiques_sel],
        "prochains_rappels": [{"id": r["id"], "titre": r["titre"], "impact": r["impact"]} for r in rappels_sel],
    }
    sys.stdout.write(json.dumps(resume, ensure_ascii=False, indent=2) + "\n")
    return 0


def construire_parseur() -> argparse.ArgumentParser:
    """Construit l'interface en ligne de commande du script de veille."""
    parseur = argparse.ArgumentParser(description="Veille technologique scientifique pour NimzoLM")
    sous = parseur.add_subparsers(dest="commande", required=True)

    p_col = sous.add_parser("collecter", help="Collecte les papiers (7j, 30j, 1an, rappels, classiques)")
    p_col.add_argument("--axe", choices=["tous", *AXES_LIBELLES.keys()], default="tous")
    p_col.add_argument("--limite", type=int, default=6, help="Nombre max de papiers retournés par fenêtre")
    p_col.add_argument("--max-par-requete", type=int, default=20, help="Nombre max de résultats par requête arXiv")
    p_col.add_argument("--delai-rappel", type=int, default=DELAI_RAPPEL_DEFAUT_JOURS)
    p_col.add_argument("--sans-arxiv", action="store_true")
    p_col.add_argument("--sans-openalex", action="store_true")
    p_col.add_argument("--sans-hf", action="store_true")
    p_col.set_defaults(fonction=cmd_collecter)

    p_rec = sous.add_parser("enregistrer-recommandation", help="Trace la date de dernière recommandation")
    p_rec.add_argument("ids", nargs="+", help="IDs des papiers recommandés (ex: arxiv:2402.04494)")
    p_rec.set_defaults(fonction=cmd_enregistrer_recommandation)

    p_marq = sous.add_parser("marquer", help="Met à jour le statut ou l'impact d'un papier")
    p_marq.add_argument("id", help="ID du papier (ex: arxiv:2402.04494)")
    p_marq.add_argument("--statut", choices=["nouveau", "a_lire", "lu", "impactant", "ignore", "cite_dans_papier"])
    p_marq.add_argument("--impact", type=int, choices=[1, 2, 3, 4, 5])
    p_marq.add_argument("--note", type=str)
    p_marq.set_defaults(fonction=cmd_marquer)

    p_bib = sous.add_parser("bibtex", help="Génère le bloc BibTeX pour un ou plusieurs IDs")
    p_bib.add_argument("ids", nargs="+")
    p_bib.set_defaults(fonction=cmd_bibtex)

    p_fw = sous.add_parser(
        "future-work",
        help="Extrait les sections Future Work / Limitations des papiers les plus liés à ChessGPT",
    )
    p_fw.add_argument("ids", nargs="*", help="IDs arXiv optionnels (sinon sélection auto lignée ChessGPT)")
    p_fw.add_argument("--limite", type=int, default=6, help="Nombre max de papiers analysés")
    p_fw.add_argument(
        "--citant-chessgpt",
        action="store_true",
        help="Inclut les papiers arXiv citant directement ChessGPT via OpenAlex",
    )
    p_fw.add_argument("--sans-chessgpt", action="store_true", help="Exclut ChessGPT (2306.09200) de la sélection auto")
    p_fw.set_defaults(fonction=cmd_future_work)

    p_stat = sous.add_parser("statut", help="Affiche l'état de la mémoire locale et les prochains rappels")
    p_stat.add_argument("--delai-rappel", type=int, default=DELAI_RAPPEL_DEFAUT_JOURS)
    p_stat.set_defaults(fonction=cmd_statut)

    return parseur


def main() -> int:
    """Point d'entrée CLI."""
    parseur = construire_parseur()
    args = parseur.parse_args()
    dotenv.load_dotenv(CHEMIN_ENV_AGENTS)
    dotenv.load_dotenv()
    try:
        return int(args.fonction(args))
    except RuntimeError as exc:
        sys.stderr.write(json.dumps({"erreur": str(exc)}, ensure_ascii=False) + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
