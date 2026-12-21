---
name: todolist-notion-priorites
description: >-
  Consulte et analyse la To-Do list Notion du projet pour recommander la prochaine étape stratégique
  selon la matrice Priorité x Difficulté ("Eat the Frog") et le scoring ROI (V^1.5 / T avec IA).
  À utiliser lorsque l'utilisateur demande "par quoi on continue ?", "qu'est-ce qu'on fait maintenant ?",
  "c'est quoi la suite sur Notion ?", "trie la todolist par ROI", "audit ROI", ou cherche une priorité.
---

# Pilotage Stratégique par la To-Do List Notion

Ce skill formalise le processus de sélection et de priorisation des tâches lorsque l'utilisateur demande une orientation sur la suite des développements du projet NimzoLM.

---

## 1. Principes Fondamentaux de Consultation

- **Lecture Seule Stricte** : Ne jamais tenter d'écrire, modifier ou supprimer quoi que ce soit sur les bases de données Notion. L'outil agit exclusivement en consultation.
- **Évaluation Dynamique à la Volée** : Aucun cache local de scores ROI. Chaque analyse repart de l'état en direct de Notion et du contexte actuel du projet afin que les scores reflètent toujours l'avancement réel.
- **Script Autonome Intégré** : L'accès à l'API Notion s'effectue via le script dédié du skill :

  ```powershell
  # Récupération complète au format JSON (recommandée pour compteur + scoring ROI) :
  uv run --no-sync python .agents/skills/todolist-notion-priorites/scripts/fetch_notion.py --json

  # Consultation filtrée (priorités P1 ou tâches en cours) :
  uv run --no-sync python .agents/skills/todolist-notion-priorites/scripts/fetch_notion.py --priorite p1
  uv run --no-sync python .agents/skills/todolist-notion-priorites/scripts/fetch_notion.py --statut cours
  ```

> [!NOTE]
> **Exécution réseau sous Antigravity (Windows)** : comme ce script effectue des appels HTTPS externes vers `api.notion.com`, l'exécuter avec `BypassSandbox: true` si la sandbox bloque le réseau, en conservant `--no-sync`.

- **Sécurité des secrets** : `.agents/` est versionné dans son propre dépôt (`NimzoLM-harness`), mais `.agents/.env` (contenant `NOTION_API_KEY`) est ignoré par `.agents/.gitignore` et protégé contre toute écriture par le hook `pre_edit_guard.py`.

---

## 2. Les Deux Grilles de Lecture

Les tâches sont réparties sur 6 bases de données clés (*Architecture / Entraînement*, *Benchmark / Évaluation*, *Data / Datasets / Préparation*, *DevOps / MLOps*, *Produit / GUI / Diffusion*, *Recherche / Innovation*).

### 2.1. Matrice Notion (Priorité × Difficulté)

- **Priorité** :
  - `P1 Eat the Frog` : Tâches capitales débloquant la suite du projet.
  - `P2 Urgent` : Bloquants techniques ou régressions à traiter rapidement.
  - `P3 Important` : Améliorations de confort, optimisations secondaires.
  - `P4 Accessoire` : Nice-to-have, idées exploratoires à long terme.
- **Difficulté** :
  - `D1 Extrême` / `D2 Difficile` / `D3 Moyen` / `D4 Facile`.

### 2.2. Scoring ROI « Démarcation / Temps avec IA »

$$\text{Score ROI} = \frac{V^{1.5}}{T}$$

À égalité de score, la tâche ayant la valeur $V$ la plus élevée passe devant.

- **Valeur de Démarcation ($V \in [0.5, 10]$)** — grille fixe orientée preuve et différenciation réelle :
  - `9–10` : **Preuve scientifique centrale** (ablation prophylaxie, entraînement V2 complet, interprétabilité mécaniste TransformerLens / sondes, papier de recherche) ou **vitrine/validation externe majeure** (poids HuggingFace, Bot Lichess live, présentation / démonstration externe, benchmark vs MaiaChess).
  - `7–8` : **Benchmarks et démonstrateurs tangibles** (Puzzles Lichess + latence/VRAM, FNMR/NMR, comparatif Stages 1→4, Hallucinations, ChessQA/MATE, suite prophylactique dédiée, UX démo fluide / échiquier mental).
  - `5–6` : **Enrichissement ciblé modèle/données ou déblocage concret** (auto-jeu/DPO/données V3, FlexAttention, vérif licences/autorisations, mobilisation communauté / bêta-testeurs, hygiène DVC avant publication).
  - `3–4` : **Amélioration incrémentale ou confort MLOps/produit** (Docker, API standardisée, modularité interne, sweep W&B, `dvc repro`, tests additionnels).
  - `1–2` : **Plomberie commoditisée, cosmétique ou optimisation prématurée** sans goulot prouvé (linting plus strict, sections multi-langages, migration Github Projects, DuckDB/Polars, DDP sur mono-GPU, Triton kernels, PEFT sur petit modèle).
- **Temps Humain Actif avec IA ($T$, en heures)** :
  - Mesure uniquement le **temps actif de l'utilisateur** (design, décisions, review, debug réel, lancement, analyse), en tenant compte de l'accélération IA sur le code et la rédaction.
  - Le temps machine autonome (runs GPU nocturnes, pipelines vidéo passifs) est **exclu de $T$** et mentionné à part (`+ GPU`, `+ passif`).
- **Balisage des Dépendances** :
  - Toute tâche qui en débloque plusieurs autres (ex. entraînement V2) reçoit le badge explicite `[Prérequis]` pour ne jamais être occultée par une tâche aval au score élevé.

---

## 3. Protocole de Réponse à l'Utilisateur

### 3.1. Mode Quotidien — Hybride Systématique (par défaut)

Lorsque l'utilisateur demande *« Par quoi on continue ? »*, *« Quelles sont les prochaines tâches ? »* ou sollicite les priorités :

1. **Compteur Global des Tâches Restantes (Systématique en en-tête)** :
   - Interroger Notion en direct (`--json`) pour obtenir le décompte exact de **toutes les tâches restantes** (hors statut `Terminé`).
   - Afficher le volume total ainsi que la ventilation (`en cours` / `à faire` + répartition sur les 6 bases).

2. **Mini Top 5 ROI (Systématique)** :
   - Calculer $V^{1.5}/T$ à la volée sur les tâches restantes et afficher un tableau concis du **Top 5 ROI** (`Rang`, `Tâche`, `V/10`, `T (IA)`, `Score`, et badge `[Prérequis]` si applicable).
   - Signaler en 1 ligne si une tâche du Top 5 dépend d'un `[Prérequis]` encore non terminé.

3. **Choix Stratégique Ciblé entre 3 Options (sans déverser toute la liste)** :
   - **Option 1 : La tâche « En cours »** : Rappeler l'élément actuellement entamé s'il reste des étapes de consolidation ou de validation à mener.
   - **Option 2 : Un « Gros Crapaud » structurant (`P1 Eat the Frog` + `D1/D2`)** : La tâche à fort impact d'ingénierie ou de recherche (en indiquant son score ROI).
   - **Option 3 : Un « Quick Win » gratifiant (`P1` + `D4 Facile` ou très fort ROI court)** : Une tâche rapide, circonscrite et à fort levier, idéale pour clôturer une session sur un commit vert.

### 3.2. Mode Audit / Tri ROI Complet (sur demande explicite)

Lorsque l'utilisateur demande un classement complet (*« trie toute la todolist par ROI »*, *« audit ROI complet »*, *« classe toutes les tâches »*) :

1. Afficher le **compteur global exact** en direct.
2. Produire un **artefact Markdown** classant **100 % des tâches restantes** (aucun oubli) par score $V^{1.5}/T$ décroissant, regroupées en 5 tiers (`Tier S` à `Tier D`), avec les colonnes : `#`, `Tâche`, `Catégorie`, `V /10`, `T (IA)`, `Score`, `Verdict (1 ligne)` et les badges `[Prérequis]`.
3. Clore l'artefact par une section courte **« Ce que ce tri révèle »** : chemin critique court (les ~10–15 tâches à plus fort levier) et liste des tâches à geler sans remords.
