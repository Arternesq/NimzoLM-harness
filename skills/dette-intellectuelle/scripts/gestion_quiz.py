"""
Moteur CLI de suivi de la dette intellectuelle pour le projet NimzoLM.

Gère la mémoire locale persistante (`.agents/skills/dette-intellectuelle/data/memoire_dette.json`) :
- Répétition espacée par concept (Leitner simplifié : 0 -> J+3, 0.5 -> J+14, 1 -> J+60, 2x1 -> J+180)
- Anti-doublon et historique des angles de questions déjà posés (pour forcer la reformulation)
- Invalidation automatique par empreinte SHA-256 des fichiers sources du dépôt
- Suivi de la validation des niveaux 1 à 10 (seuil >= 7/10), du mode marathon et des 6 axes
- Extraction des fichiers modifiés dans les commits Git récents pour l'audit au fil de l'eau
"""

###### 0 --- AVANT EXÉCUTION --- ######

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

###### 1 --- CONFIGURATION & CONSTANTES --- ######

DOSSIER_SKILL = Path(__file__).resolve().parents[1]
RACINE_PROJET = Path(__file__).resolve().parents[4]
DOSSIER_DATA = DOSSIER_SKILL / "data"
FICHIER_MEMOIRE = DOSSIER_DATA / "memoire_dette.json"

type AxeType = Literal[
    "theorie_llm",
    "architecture_code",
    "data_pipeline",
    "systeme_perf",
    "mlops_qualite",
    "recherche_echecs",
]
type ModeSession = Literal["niveau", "marathon", "lacunes", "axe", "audit_commits"]

AXES_ORDRE: tuple[AxeType, ...] = (
    "theorie_llm",
    "architecture_code",
    "data_pipeline",
    "systeme_perf",
    "mlops_qualite",
    "recherche_echecs",
)

AXES_LIBELLES: dict[AxeType, str] = {
    "theorie_llm": "Théorie DL & Transformers",
    "architecture_code": "Architecture & Code NimzoLM",
    "data_pipeline": "Data, Tokenisation & Prophylaxie",
    "systeme_perf": "Système, GPU, VRAM & Rust",
    "mlops_qualite": "MLOps, Qualité, DVC & Sécurité",
    "recherche_echecs": "Échecs & Défense Scientifique",
}

SEUIL_VALIDATION_SUR_10 = 7.0
DELAI_RATEE_JOURS = 3
DELAI_PARTIELLE_JOURS = 14
DELAI_ACQUISE_JOURS = 60
DELAI_MAITRISEE_JOURS = 180
SCORES_AUTORISES: frozenset[float] = frozenset({0.0, 0.5, 1.0})


###### 2 --- MODÈLES PYDANTIC --- ######


class PassageConcept(BaseModel):
    """Trace unitaire d'une question posée sur un concept."""

    model_config = {"frozen": True}

    date_iso: str
    niveau: int = Field(ge=1, le=10)
    score: float = Field(ge=0.0, le=1.0)
    angle: str
    note_lacune: str = ""


class ConceptSuivi(BaseModel):
    """État de maîtrise et planification Leitner d'un concept du projet."""

    model_config = {"frozen": True}

    concept_id: str
    titre: str
    axe: AxeType
    niveau_min: int = Field(ge=1, le=10)
    niveau_max: int = Field(ge=1, le=10)
    fichiers_sources: tuple[str, ...] = ()
    hashes_fichiers: dict[str, str] = Field(default_factory=dict)
    boite: int = Field(default=0, ge=0, le=3)
    reussites_consecutives: int = Field(default=0, ge=0)
    dernier_score: float = Field(default=0.0, ge=0.0, le=1.0)
    derniere_date: str
    prochaine_revision: str
    nb_passages: int = Field(default=0, ge=0)
    angles_deja_poses: tuple[str, ...] = ()
    note_lacune: str = ""
    historique: tuple[PassageConcept, ...] = ()


class StatsNiveau(BaseModel):
    """Suivi cumulé d'un niveau de difficulté (1 à 10)."""

    model_config = {"frozen": True}

    valide: bool = False
    meilleur_score_sur_10: float = Field(default=0.0, ge=0.0, le=10.0)
    dernier_score_sur_10: float = Field(default=0.0, ge=0.0, le=10.0)
    nb_essais: int = Field(default=0, ge=0)
    derniere_date: str = ""


class EtatMarathon(BaseModel):
    """Progression inter-sessions du mode Marathon (niveaux 1 -> 10)."""

    model_config = {"frozen": True}

    actif: bool = False
    niveau_courant: int = Field(default=1, ge=1, le=10)
    niveaux_completes: tuple[int, ...] = ()
    score_cumule: float = Field(default=0.0, ge=0.0)
    questions_cumulees: int = Field(default=0, ge=0)
    derniere_maj: str = ""


class ScoreAxeSession(BaseModel):
    """Points obtenus sur un axe au cours d'une session."""

    model_config = {"frozen": True}

    points: float = Field(ge=0.0)
    total: float = Field(ge=0.0)


class SessionEnregistree(BaseModel):
    """Archive synthétique d'une session terminée."""

    model_config = {"frozen": True}

    session_id: str
    date_iso: str
    mode: ModeSession
    niveau: int | None = Field(default=None, ge=1, le=10)
    axe_cible: AxeType | None = None
    score_total: float = Field(ge=0.0)
    nb_questions: int = Field(ge=1)
    score_sur_10: float = Field(ge=0.0, le=10.0)
    validee: bool
    scores_par_axe: dict[str, ScoreAxeSession] = Field(default_factory=dict)
    concepts_ids: tuple[str, ...] = ()


class ReponseQuestionEntree(BaseModel):
    """Charge utile validée pour enregistrer une question évaluée."""

    model_config = {"frozen": True}

    concept_id: str
    titre: str
    axe: AxeType
    niveau: int = Field(ge=1, le=10)
    score: float = Field(ge=0.0, le=1.0)
    angle: str
    fichiers_sources: tuple[str, ...] = ()
    note_lacune: str = ""


class SessionEntree(BaseModel):
    """Charge utile validée pour enregistrer une session complète."""

    model_config = {"frozen": True}

    mode: ModeSession = "niveau"
    niveau: int | None = Field(default=None, ge=1, le=10)
    axe_cible: AxeType | None = None
    questions: tuple[ReponseQuestionEntree, ...] = Field(min_length=1)


class MemoireDette(BaseModel):
    """Racine sérialisée de la mémoire locale du skill."""

    model_config = {"frozen": True}

    version: int = 1
    derniere_maj: str = ""
    niveaux: dict[str, StatsNiveau] = Field(default_factory=dict)
    marathon: EtatMarathon = Field(default_factory=EtatMarathon)
    concepts: dict[str, ConceptSuivi] = Field(default_factory=dict)
    sessions: tuple[SessionEnregistree, ...] = ()


###### 3 --- UTILITAIRES TEMPS, HASH & PERSISTANCE ATOMIQUE --- ######


def maintenant_utc() -> datetime:
    """Retourne l'horodatage courant en UTC."""
    return datetime.now(UTC)


def formater_iso(dt: datetime) -> str:
    """Formate un datetime UTC en chaîne ISO-8601 compacte."""
    return dt.astimezone(UTC).replace(microsecond=0).isoformat()


def parser_iso(texte: str) -> datetime:
    """Parse une date ISO-8601 en datetime UTC."""
    dt = datetime.fromisoformat(texte)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def normaliser_slug(brut: str) -> str:
    """Normalise un identifiant de concept en slug stable minuscule."""
    propre = re.sub(r"[^a-z0-9]+", "-", brut.strip().lower()).strip("-")
    if not propre:
        raise ValueError("L'identifiant de concept ne peut pas être vide.")
    return propre


def normaliser_chemin_relatif(chemin: str) -> str:
    """Normalise un chemin source en chemin relatif POSIX vis-à-vis de la racine du dépôt."""
    p = Path(chemin.strip())
    if p.is_absolute():
        try:
            p = p.resolve().relative_to(RACINE_PROJET.resolve())
        except ValueError:
            return p.as_posix()
    return p.as_posix().lstrip("./")


def valider_score(score: float) -> float:
    """Vérifie que le score appartient strictement au barème {0.0, 0.5, 1.0}."""
    arrondi = round(float(score), 1)
    if arrondi not in SCORES_AUTORISES:
        raise ValueError(f"Score invalide ({score}) : valeurs autorisées 0, 0.5 ou 1.")
    return arrondi


def calculer_hash_fichier(chemin_relatif: str, racine: Path = RACINE_PROJET) -> str | None:
    """Calcule l'empreinte SHA-256 d'un fichier du dépôt (None s'il n'existe pas)."""
    cible = (racine / chemin_relatif).resolve()
    # Check : empêcher toute lecture hors du dépôt si un chemin remonte via '..'
    try:
        cible.relative_to(racine.resolve())
    except ValueError:
        return None
    if not cible.is_file():
        return None
    hasher = hashlib.sha256()
    try:
        with cible.open("rb") as f:
            while bloc := f.read(65536):
                hasher.update(bloc)
    except OSError:
        return None
    return hasher.hexdigest()


def _fichier_source_confirme_absent(chemin_relatif: str, racine: Path = RACINE_PROJET) -> bool:
    """Retourne True uniquement si un fichier source est hors dépôt ou confirmé absent."""
    cible = (racine / chemin_relatif).resolve()
    try:
        cible.relative_to(racine.resolve())
    except ValueError:
        return True
    try:
        info = cible.stat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        # Erreur transitoire (ex. verrou Windows, permission temporaire) : ne pas purger
        return False
    return not stat.S_ISREG(info.st_mode)


def capturer_hashes(fichiers_sources: tuple[str, ...], racine: Path = RACINE_PROJET) -> dict[str, str]:
    """Capture les empreintes SHA-256 actuelles pour une liste de fichiers sources."""
    hashes: dict[str, str] = {}
    for brut in fichiers_sources:
        rel = normaliser_chemin_relatif(brut)
        empreinte = calculer_hash_fichier(rel, racine=racine)
        if empreinte is not None:
            hashes[rel] = empreinte
    return hashes


def charger_memoire(chemin: Path = FICHIER_MEMOIRE) -> MemoireDette:
    """Charge la mémoire JSON existante ou initialise une mémoire vierge."""
    if not chemin.exists():
        return MemoireDette()
    try:
        contenu = chemin.read_text(encoding="utf-8")
        return MemoireDette.model_validate_json(contenu)
    except (OSError, ValidationError, ValueError) as exc:
        raise RuntimeError(f"Impossible de charger la mémoire ({chemin}) : {exc}") from exc


def sauvegarder_memoire_atomique(memoire: MemoireDette, chemin: Path = FICHIER_MEMOIRE) -> None:
    """Écrit la mémoire de façon atomique (.part + flush + fsync + chmod + replace)."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_suffix(f"{chemin.suffix}.part")
    donnees = memoire.model_dump_json(indent=2) + "\n"
    try:
        with temporaire.open("w", encoding="utf-8", newline="\n") as f:
            f.write(donnees)
            f.flush()
            os.fsync(f.fileno())
        if chemin.exists():
            chemin.chmod(stat.S_IWRITE)
        temporaire.replace(chemin)
    except BaseException:
        if temporaire.exists():
            with contextlib.suppress(OSError):
                temporaire.unlink()
        raise


###### 4 --- MOTEUR LEITNER & OBSOLESCENCE PAR CODE --- ######


def calculer_planification_leitner(
    score: float,
    reussites_precedentes: int,
    maintenant: datetime,
) -> tuple[int, int, datetime]:
    """Calcule (boite, reussites_consecutives, prochaine_revision) selon la règle Leitner."""
    score_valide = valider_score(score)
    if score_valide == 0.0:
        return 0, 0, maintenant + timedelta(days=DELAI_RATEE_JOURS)
    if score_valide == 0.5:
        return 1, 0, maintenant + timedelta(days=DELAI_PARTIELLE_JOURS)
    nouvelles_reussites = reussites_precedentes + 1
    if nouvelles_reussites >= 2:
        return 3, nouvelles_reussites, maintenant + timedelta(days=DELAI_MAITRISEE_JOURS)
    return 2, nouvelles_reussites, maintenant + timedelta(days=DELAI_ACQUISE_JOURS)


def detecter_fichiers_modifies(concept: ConceptSuivi, racine: Path = RACINE_PROJET) -> list[str]:
    """Retourne les fichiers sources du concept modifiés ou supprimés depuis le dernier passage."""
    modifies: list[str] = []
    for rel, ancien_hash in concept.hashes_fichiers.items():
        hash_actuel = calculer_hash_fichier(rel, racine=racine)
        if hash_actuel != ancien_hash:
            modifies.append(rel)
    return modifies


def evaluer_statut_concept(
    concept: ConceptSuivi,
    maintenant: datetime,
    racine: Path = RACINE_PROJET,
) -> dict[str, Any]:
    """Détermine si un concept est dû, invalidé par le code ou verrouillé en cooldown."""
    fichiers_modifies = detecter_fichiers_modifies(concept, racine=racine)
    prochaine = parser_iso(concept.prochaine_revision)
    delta_jours = (prochaine - maintenant).total_seconds() / 86400.0

    if fichiers_modifies:
        etat = "obsolete_code"
    elif maintenant >= prochaine:
        etat = "du"
    else:
        etat = "verrouille"

    return {
        "concept_id": concept.concept_id,
        "titre": concept.titre,
        "axe": concept.axe,
        "niveau_min": concept.niveau_min,
        "niveau_max": concept.niveau_max,
        "etat": etat,
        "boite": concept.boite,
        "reussites_consecutives": concept.reussites_consecutives,
        "dernier_score": concept.dernier_score,
        "derniere_date": concept.derniere_date,
        "prochaine_revision": concept.prochaine_revision,
        "jours_avant_revision": round(delta_jours, 1),
        "fichiers_sources": list(concept.fichiers_sources),
        "fichiers_modifies": fichiers_modifies,
        "angles_deja_poses": list(concept.angles_deja_poses),
        "note_lacune": concept.note_lacune,
    }


def appliquer_reponse_concept(
    memoire: MemoireDette,
    reponse: ReponseQuestionEntree,
    maintenant: datetime,
    racine: Path = RACINE_PROJET,
) -> tuple[MemoireDette, ConceptSuivi]:
    """Intègre une question évaluée dans la mémoire (mise à jour Leitner + hash + angle)."""
    slug = normaliser_slug(reponse.concept_id)
    score_valide = valider_score(reponse.score)
    date_iso = formater_iso(maintenant)
    existant = memoire.concepts.get(slug)

    reussites_avant = existant.reussites_consecutives if existant is not None else 0
    boite, nouvelles_reussites, prochaine_dt = calculer_planification_leitner(
        score=score_valide,
        reussites_precedentes=reussites_avant,
        maintenant=maintenant,
    )

    fichiers_candidats = tuple(
        dict.fromkeys(
            [
                *(existant.fichiers_sources if existant is not None else ()),
                *(normaliser_chemin_relatif(f) for f in reponse.fichiers_sources if f.strip()),
            ]
        )
    )
    hashes_actuels = capturer_hashes(fichiers_candidats, racine=racine)
    anciens_hashes = existant.hashes_fichiers if existant is not None else {}
    # Check : purger uniquement les chemins confirmés absents ; préserver ceux en erreur de lecture temporaire
    fichiers_conserves: list[str] = []
    for chemin in fichiers_candidats:
        if chemin in hashes_actuels:
            fichiers_conserves.append(chemin)
        elif not _fichier_source_confirme_absent(chemin, racine=racine):
            fichiers_conserves.append(chemin)
            if chemin in anciens_hashes:
                hashes_actuels[chemin] = anciens_hashes[chemin]
    fichiers_normalises = tuple(fichiers_conserves)

    angles_existants = list(existant.angles_deja_poses) if existant is not None else []
    angle_propre = reponse.angle.strip()
    if angle_propre and angle_propre not in angles_existants:
        angles_existants.append(angle_propre)

    nouveau_passage = PassageConcept(
        date_iso=date_iso,
        niveau=reponse.niveau,
        score=score_valide,
        angle=angle_propre,
        note_lacune=reponse.note_lacune.strip(),
    )
    historique_maj = (*(existant.historique if existant is not None else ()), nouveau_passage)

    # Check : effacer la note de lacune dès qu'une maîtrise pleine (1.0) est atteinte sans nouvelle remarque
    if score_valide == 1.0 and not reponse.note_lacune.strip():
        note_finale = ""
    elif reponse.note_lacune.strip():
        note_finale = reponse.note_lacune.strip()
    else:
        note_finale = existant.note_lacune if existant is not None else ""

    concept_maj = ConceptSuivi(
        concept_id=slug,
        titre=reponse.titre.strip() or (existant.titre if existant is not None else slug),
        axe=reponse.axe,
        niveau_min=min(existant.niveau_min, reponse.niveau) if existant is not None else reponse.niveau,
        niveau_max=max(existant.niveau_max, reponse.niveau) if existant is not None else reponse.niveau,
        fichiers_sources=fichiers_normalises,
        hashes_fichiers=hashes_actuels,
        boite=boite,
        reussites_consecutives=nouvelles_reussites,
        dernier_score=score_valide,
        derniere_date=date_iso,
        prochaine_revision=formater_iso(prochaine_dt),
        nb_passages=(existant.nb_passages if existant is not None else 0) + 1,
        angles_deja_poses=tuple(angles_existants),
        note_lacune=note_finale,
        historique=historique_maj,
    )

    nouveaux_concepts = dict(memoire.concepts)
    nouveaux_concepts[slug] = concept_maj
    memoire_maj = memoire.model_copy(update={"concepts": nouveaux_concepts, "derniere_maj": date_iso})
    return memoire_maj, concept_maj


###### 5 --- STATISTIQUES, PRÉPARATION & AUDIT GIT --- ######


def calculer_stats_axes(memoire: MemoireDette) -> dict[str, dict[str, Any]]:
    """Agrège les performances et la maîtrise par axe thématique."""
    stats: dict[str, dict[str, Any]] = {}
    for axe in AXES_ORDRE:
        concepts_axe = [c for c in memoire.concepts.values() if c.axe == axe]
        nb_concepts = len(concepts_axe)
        nb_maitrises = sum(1 for c in concepts_axe if c.boite >= 2)
        nb_boite_3 = sum(1 for c in concepts_axe if c.boite == 3)
        moyenne_score = (
            round(sum(c.dernier_score for c in concepts_axe) / nb_concepts * 100.0, 1) if nb_concepts > 0 else 0.0
        )
        stats[axe] = {
            "libelle": AXES_LIBELLES[axe],
            "nb_concepts": nb_concepts,
            "nb_acquis_ou_maitrises": nb_maitrises,
            "nb_maitrises": nb_boite_3,
            "maitrise_pct": moyenne_score,
        }
    return stats


def calculer_repartition_axes(
    nb_questions: int,
    axe_cible: AxeType | None = None,
    memoire: MemoireDette | None = None,
) -> dict[str, int]:
    """Calcule la répartition équilibrée des questions sur les 6 axes (1–2 par axe sur 10)."""
    if axe_cible is not None:
        return {axe_cible: nb_questions}
    base = nb_questions // len(AXES_ORDRE)
    reste = nb_questions % len(AXES_ORDRE)
    if memoire is not None:
        stats = calculer_stats_axes(memoire)
        decalage = len(memoire.sessions) % len(AXES_ORDRE)
        axes_tries = sorted(
            AXES_ORDRE,
            key=lambda axe: (
                stats[axe]["nb_concepts"],
                stats[axe]["maitrise_pct"],
                (AXES_ORDRE.index(axe) - decalage) % len(AXES_ORDRE),
            ),
        )
        axes_bonus = set(axes_tries[:reste])
    else:
        axes_bonus = set(AXES_ORDRE[:reste])
    return {axe: base + (1 if axe in axes_bonus else 0) for axe in AXES_ORDRE}


def construire_statut(memoire: MemoireDette, maintenant: datetime, racine: Path = RACINE_PROJET) -> dict[str, Any]:
    """Construit le tableau de bord complet pour l'agent et le widget de synthèse."""
    evaluations = [evaluer_statut_concept(c, maintenant, racine=racine) for c in memoire.concepts.values()]
    dus = [e for e in evaluations if e["etat"] == "du"]
    obsoletes = [e for e in evaluations if e["etat"] == "obsolete_code"]
    verrouilles = [e for e in evaluations if e["etat"] == "verrouille"]

    # Tri des concepts à revoir par urgence : boîte la plus basse, puis retard le plus ancien
    a_revoir = sorted(
        [*obsoletes, *dus],
        key=lambda e: (0 if e["etat"] == "obsolete_code" else 1, e["boite"], e["jours_avant_revision"]),
    )

    niveaux_resume: dict[str, dict[str, Any]] = {}
    for niv in range(1, 11):
        cle = str(niv)
        st = memoire.niveaux.get(cle, StatsNiveau())
        niveaux_resume[cle] = st.model_dump()

    return {
        "derniere_maj": memoire.derniere_maj,
        "seuil_validation_sur_10": SEUIL_VALIDATION_SUR_10,
        "compteurs": {
            "total_concepts": len(evaluations),
            "dus": len(dus),
            "obsoletes_code": len(obsoletes),
            "verrouilles": len(verrouilles),
            "maitrises_boite_3": sum(1 for c in memoire.concepts.values() if c.boite == 3),
            "niveaux_valides": sum(1 for st in memoire.niveaux.values() if st.valide),
            "total_sessions": len(memoire.sessions),
        },
        "marathon": memoire.marathon.model_dump(),
        "niveaux": niveaux_resume,
        "axes": calculer_stats_axes(memoire),
        "priorites_revision": a_revoir[:15],
        "dernieres_sessions": [s.model_dump() for s in memoire.sessions[-5:]],
    }


def preparer_session(
    memoire: MemoireDette,
    mode: ModeSession,
    niveau: int | None,
    axe_cible: AxeType | None,
    nb_questions: int,
    maintenant: datetime,
    racine: Path = RACINE_PROJET,
) -> dict[str, Any]:
    """Prépare le plan d'une session (concepts prioritaires à reformuler + concepts interdits en cooldown)."""
    evaluations = [evaluer_statut_concept(c, maintenant, racine=racine) for c in memoire.concepts.values()]

    def correspond_filtre(item: dict[str, Any]) -> bool:
        if axe_cible is not None and item["axe"] != axe_cible:
            return False
        if mode in {"niveau", "marathon"} and niveau is not None:
            # Inclure les concepts proches (+/- 1 niveau) pour garder une continuité pédagogique
            return bool(item["niveau_min"] <= niveau + 1 and item["niveau_max"] >= niveau - 1)
        return True

    filtres = [e for e in evaluations if correspond_filtre(e)]
    obsoletes = [e for e in filtres if e["etat"] == "obsolete_code"]
    dus = sorted(
        [e for e in filtres if e["etat"] == "du"],
        key=lambda e: (e["boite"], e["jours_avant_revision"]),
    )
    verrouilles = [
        {
            "concept_id": e["concept_id"],
            "titre": e["titre"],
            "axe": e["axe"],
            "jours_avant_revision": e["jours_avant_revision"],
            "boite": e["boite"],
        }
        for e in evaluations
        if e["etat"] == "verrouille"
    ]

    niveau_effectif = niveau
    if mode == "marathon" and niveau_effectif is None:
        niveau_effectif = memoire.marathon.niveau_courant

    return {
        "mode": mode,
        "niveau_cible": niveau_effectif,
        "axe_cible": axe_cible,
        "nb_questions": nb_questions,
        "repartition_axes_cible": calculer_repartition_axes(nb_questions, axe_cible=axe_cible, memoire=memoire),
        "concepts_obsoletes_code": obsoletes,
        "concepts_dus_a_reformuler": dus,
        "concepts_verrouilles_interdits": verrouilles,
        "stats_axes": calculer_stats_axes(memoire),
        "marathon": memoire.marathon.model_dump(),
    }


def enregistrer_session_complete(
    memoire: MemoireDette,
    entree: SessionEntree,
    maintenant: datetime,
    racine: Path = RACINE_PROJET,
) -> tuple[MemoireDette, SessionEnregistree]:
    """Enregistre atomiquement une session complète (tous concepts + stats niveau + marathon)."""
    memoire_courante = memoire
    scores_par_axe_brut: dict[str, list[float]] = {}
    concepts_ids: list[str] = []
    score_total = 0.0

    for question in entree.questions:
        memoire_courante, concept_maj = appliquer_reponse_concept(
            memoire_courante,
            question,
            maintenant=maintenant,
            racine=racine,
        )
        score_valide = valider_score(question.score)
        score_total += score_valide
        concepts_ids.append(concept_maj.concept_id)
        scores_par_axe_brut.setdefault(question.axe, []).append(score_valide)

    nb_questions = len(entree.questions)
    score_sur_10 = round((score_total / nb_questions) * 10.0, 2)
    validee = score_sur_10 >= SEUIL_VALIDATION_SUR_10
    date_iso = formater_iso(maintenant)

    scores_par_axe = {
        axe: ScoreAxeSession(points=round(sum(vals), 2), total=float(len(vals)))
        for axe, vals in scores_par_axe_brut.items()
    }

    session = SessionEnregistree(
        session_id=f"sess_{maintenant.strftime('%Y%m%dT%H%M%SZ')}",
        date_iso=date_iso,
        mode=entree.mode,
        niveau=entree.niveau,
        axe_cible=entree.axe_cible,
        score_total=round(score_total, 2),
        nb_questions=nb_questions,
        score_sur_10=score_sur_10,
        validee=validee,
        scores_par_axe=scores_par_axe,
        concepts_ids=tuple(concepts_ids),
    )

    niveaux_maj = dict(memoire_courante.niveaux)
    if entree.niveau is not None and entree.mode in {"niveau", "marathon"}:
        cle_niv = str(entree.niveau)
        precedent = niveaux_maj.get(cle_niv, StatsNiveau())
        niveaux_maj[cle_niv] = StatsNiveau(
            valide=precedent.valide or validee,
            meilleur_score_sur_10=max(precedent.meilleur_score_sur_10, score_sur_10),
            dernier_score_sur_10=score_sur_10,
            nb_essais=precedent.nb_essais + 1,
            derniere_date=date_iso,
        )

    marathon_maj = memoire_courante.marathon
    if entree.mode == "marathon" and entree.niveau is not None:
        if validee:
            completes = tuple(sorted({*marathon_maj.niveaux_completes, entree.niveau}))
            est_termine = len(completes) >= 10
            prochain_niveau = 10 if est_termine else next((n for n in range(1, 11) if n not in completes), 10)
        else:
            completes = marathon_maj.niveaux_completes
            est_termine = len(completes) >= 10
            prochain_niveau = 10 if est_termine else entree.niveau
        marathon_maj = EtatMarathon(
            actif=not est_termine,
            niveau_courant=10 if est_termine else prochain_niveau,
            niveaux_completes=completes,
            score_cumule=round(marathon_maj.score_cumule + score_total, 2),
            questions_cumulees=marathon_maj.questions_cumulees + nb_questions,
            derniere_maj=date_iso,
        )

    memoire_finale = memoire_courante.model_copy(
        update={
            "derniere_maj": date_iso,
            "niveaux": niveaux_maj,
            "marathon": marathon_maj,
            "sessions": (*memoire_courante.sessions, session),
        }
    )
    return memoire_finale, session


def auditer_commits_recents(
    memoire: MemoireDette,
    nb_commits: int = 5,
    racine: Path = RACINE_PROJET,
) -> dict[str, Any]:
    """Extrait les commits Git récents, les fichiers touchés et les concepts impactés."""
    try:
        res_log = subprocess.run(
            ["git", "log", f"-n{nb_commits}", "--pretty=format:%h|%ad|%s", "--date=short"],
            cwd=racine,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        res_fichiers = subprocess.run(
            ["git", "log", f"-n{nb_commits}", "--name-only", "--pretty=format:"],
            cwd=racine,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f"Échec de lecture de l'historique Git : {exc}") from exc

    commits: list[dict[str, str]] = []
    for ligne in res_log.stdout.splitlines():
        if "|" in ligne:
            sha, date_c, msg = ligne.split("|", 2)
            commits.append({"sha": sha, "date": date_c, "message": msg})

    fichiers_uniques = sorted(
        {
            normaliser_chemin_relatif(ligne)
            for ligne in res_fichiers.stdout.splitlines()
            if ligne.strip() and (racine / ligne.strip()).exists()
        }
    )

    ensemble_fichiers = set(fichiers_uniques)
    concepts_impactes = [
        {
            "concept_id": c.concept_id,
            "titre": c.titre,
            "axe": c.axe,
            "boite": c.boite,
            "fichiers_communs": sorted(ensemble_fichiers.intersection(c.fichiers_sources)),
        }
        for c in memoire.concepts.values()
        if ensemble_fichiers.intersection(c.fichiers_sources)
    ]

    return {
        "nb_commits_analyses": len(commits),
        "commits": commits,
        "fichiers_modifies": fichiers_uniques,
        "concepts_deja_suivis_impactes": concepts_impactes,
    }


###### 6 --- INTERFACE CLI --- ######


def emettre_json(donnees: dict[str, Any]) -> None:
    """Sérialise un dictionnaire en JSON UTF-8 indenté sur stdout."""
    sys.stdout.write(json.dumps(donnees, ensure_ascii=False, indent=2) + "\n")


def construire_parseur() -> argparse.ArgumentParser:
    """Construit le parseur CLI pour toutes les commandes du skill."""
    parseur = argparse.ArgumentParser(description="Gestionnaire de cache et répétition espacée (dette-intellectuelle).")
    parseur.add_argument(
        "--fichier-memoire",
        type=Path,
        default=FICHIER_MEMOIRE,
        help="Chemin personnalisé vers le fichier JSON de mémoire (utile pour les tests).",
    )
    sous = parseur.add_subparsers(dest="commande", required=True)

    sous.add_parser("statut", help="Affiche le tableau de bord global (niveaux, axes, lacunes dues).")

    p_prep = sous.add_parser("preparer", help="Prépare une session (concepts dus, obsolètes et verrouillés).")
    p_prep.add_argument(
        "--mode",
        choices=["niveau", "marathon", "lacunes", "axe", "audit_commits"],
        default="niveau",
    )
    p_prep.add_argument("--niveau", type=int, choices=range(1, 11), default=None)
    p_prep.add_argument("--axe", choices=list(AXES_ORDRE), default=None)
    p_prep.add_argument("--nb-questions", type=int, default=10)

    p_q = sous.add_parser("enregistrer-question", help="Enregistre une question unitaire au fil de l'eau.")
    p_q.add_argument("--concept-id", required=True)
    p_q.add_argument("--titre", required=True)
    p_q.add_argument("--axe", choices=list(AXES_ORDRE), required=True)
    p_q.add_argument("--niveau", type=int, choices=range(1, 11), required=True)
    p_q.add_argument("--score", type=float, required=True)
    p_q.add_argument("--angle", required=True)
    p_q.add_argument("--fichiers", nargs="*", default=[])
    p_q.add_argument("--note-lacune", default="")

    p_sess = sous.add_parser("enregistrer-session", help="Enregistre une session complète depuis JSON ou stdin.")
    groupe_source = p_sess.add_mutually_exclusive_group(required=True)
    groupe_source.add_argument("--json-file", type=Path, help="Fichier JSON conforme à SessionEntree.")
    groupe_source.add_argument("--payload", type=str, help="Chaîne JSON conforme à SessionEntree.")
    groupe_source.add_argument("--stdin", action="store_true", help="Lire le JSON sur stdin.")

    p_audit = sous.add_parser("audit-commits", help="Liste les fichiers des N derniers commits Git.")
    p_audit.add_argument("--nb-commits", type=int, default=5)

    sous.add_parser("verifier-obsolescence", help="Détecte les concepts dont un fichier source a changé.")

    p_reset = sous.add_parser("reinitialiser", help="Réinitialise un concept, le marathon ou toute la mémoire.")
    p_reset.add_argument("--concept-id", type=str, default=None)
    p_reset.add_argument("--marathon", action="store_true")
    p_reset.add_argument("--tout", action="store_true")
    p_reset.add_argument("--confirmer", action="store_true")

    return parseur


def executer_cli(argv: list[str] | None = None) -> int:
    """Point d'entrée exécutable du script CLI."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    parseur = construire_parseur()
    args = parseur.parse_args(argv)
    chemin_memoire: Path = args.fichier_memoire
    maintenant = maintenant_utc()

    try:
        memoire = charger_memoire(chemin_memoire)

        if args.commande == "statut":
            emettre_json(construire_statut(memoire, maintenant))
            return 0

        if args.commande == "preparer":
            emettre_json(
                preparer_session(
                    memoire=memoire,
                    mode=args.mode,
                    niveau=args.niveau,
                    axe_cible=args.axe,
                    nb_questions=args.nb_questions,
                    maintenant=maintenant,
                )
            )
            return 0

        if args.commande == "enregistrer-question":
            entree_q = ReponseQuestionEntree(
                concept_id=args.concept_id,
                titre=args.titre,
                axe=args.axe,
                niveau=args.niveau,
                score=valider_score(args.score),
                angle=args.angle,
                fichiers_sources=tuple(args.fichiers),
                note_lacune=args.note_lacune,
            )
            memoire_maj, concept_maj = appliquer_reponse_concept(memoire, entree_q, maintenant=maintenant)
            sauvegarder_memoire_atomique(memoire_maj, chemin_memoire)
            emettre_json({"statut": "ok", "concept": concept_maj.model_dump()})
            return 0

        if args.commande == "enregistrer-session":
            if args.stdin:
                brut = sys.stdin.read()
            elif args.json_file is not None:
                brut = args.json_file.read_text(encoding="utf-8")
            else:
                brut = args.payload
            entree_sess = SessionEntree.model_validate_json(brut)
            memoire_maj, session = enregistrer_session_complete(memoire, entree_sess, maintenant=maintenant)
            sauvegarder_memoire_atomique(memoire_maj, chemin_memoire)
            emettre_json(
                {
                    "statut": "ok",
                    "session": session.model_dump(),
                    "tableau_de_bord": construire_statut(memoire_maj, maintenant),
                }
            )
            return 0

        if args.commande == "audit-commits":
            emettre_json(auditer_commits_recents(memoire, nb_commits=args.nb_commits))
            return 0

        if args.commande == "verifier-obsolescence":
            obsoletes = [
                evaluer_statut_concept(c, maintenant)
                for c in memoire.concepts.values()
                if detecter_fichiers_modifies(c)
            ]
            emettre_json({"nb_obsoletes": len(obsoletes), "concepts_obsoletes": obsoletes})
            return 0

        if args.commande == "reinitialiser":
            if args.concept_id:
                slug = normaliser_slug(args.concept_id)
                if slug not in memoire.concepts:
                    raise ValueError(f"Concept introuvable : {slug}")
                nouveaux = {k: v for k, v in memoire.concepts.items() if k != slug}
                memoire_maj = memoire.model_copy(
                    update={"concepts": nouveaux, "derniere_maj": formater_iso(maintenant)}
                )
                sauvegarder_memoire_atomique(memoire_maj, chemin_memoire)
                emettre_json({"statut": "ok", "concept_supprime": slug})
                return 0
            if args.marathon:
                memoire_maj = memoire.model_copy(
                    update={"marathon": EtatMarathon(), "derniere_maj": formater_iso(maintenant)}
                )
                sauvegarder_memoire_atomique(memoire_maj, chemin_memoire)
                emettre_json({"statut": "ok", "marathon_reinitialise": True})
                return 0
            if args.tout:
                if not args.confirmer:
                    raise ValueError("Ajouter --confirmer pour réinitialiser toute la mémoire.")
                sauvegarder_memoire_atomique(MemoireDette(derniere_maj=formater_iso(maintenant)), chemin_memoire)
                emettre_json({"statut": "ok", "memoire_reinitialisee": True})
                return 0
            raise ValueError("Préciser --concept-id, --marathon ou --tout --confirmer.")

    except (ValueError, RuntimeError, ValidationError, OSError) as exc:
        sys.stderr.write(json.dumps({"statut": "erreur", "message": str(exc)}, ensure_ascii=False) + "\n")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(executer_cli())
