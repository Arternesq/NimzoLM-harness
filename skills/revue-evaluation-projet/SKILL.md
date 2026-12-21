---
name: revue-evaluation-projet
description: >-
  Réalise une revue de projet périodique synthétique (bilan des 7 derniers jours, prise de recul,
  état d'avancement vs démonstration externe et papier de recherche, santé technique et dette, prochaines étapes).
  À utiliser lorsque l'utilisateur demande de faire le point, un bilan, un bilan ou résumé de la semaine,
  "où en est-on ?", ou une revue stratégique du projet.
---

# Revue de Projet Périodique & Prise de Recul Stratégique

Ce skill est activé périodiquement (à la fin d'un jalon lourd, avant de lancer un cycle d'entraînement majeur ou à la demande de l'utilisateur) pour quitter le « nez dans le guidon » et évaluer la trajectoire globale du projet NimzoLM.

---

## Bilan des 7 Derniers Jours (Ouverture)

Ouvrir systématiquement la revue par un encadré court posant les faits récents avant la prise de recul. La fenêtre est de **7 jours glissants par défaut**, surchargeable si l'utilisateur précise une autre période (ex. « sur 14 jours », « depuis 30 jours »). En cas de semaine calme sans commit ni run, le signaler sobrement et rappeler le dernier jalon marquant.

### Collecte des 3 sources de vérité

1. **Historique Git** :

   ```powershell
   git log --since="7 days ago" --no-merges --format="%h %ad %s" --date=short --shortstat
   ```

2. **Artefacts hors-Git** (entraînements nocturnes, checkpoints, benchmarks, runs W&B sans commit) :

   ```powershell
   $seuil = (Get-Date).AddDays(-7)
   Get-ChildItem -Path drive/models, drive/results, drive/data -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -ge $seuil } | Sort-Object LastWriteTime -Descending | Select-Object -First 25 LastWriteTime, Length, FullName | Format-Table -AutoSize
   Get-ChildItem -Path wandb -Directory -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -ge $seuil } | Sort-Object LastWriteTime -Descending | Select-Object LastWriteTime, Name | Format-Table -AutoSize
   ```

3. **To-Do Notion en direct** :
   - Interroger `.agents/skills/todolist-notion-priorites/scripts/fetch_notion.py --json` (le même appel sert ensuite pour l'Axe 3) et filtrer les tâches dont `derniere_modification` tombe dans les 7 derniers jours, en priorité celles au statut `Terminé` ou `En cours`.
   - Croiser avec Git et les runs avant de conclure qu'une tâche a été complétée cette semaine (`last_edited_time` change aussi lors d'un simple tri ou changement de propriété).

### Format de restitution (concis & orienté signal)

- **Chantiers accomplis (3 à 6 puces thématiques)** : regrouper les commits, runs et tâches closes par chantier cohérent (jamais un dump commit par commit).
- **Chiffres clés (1 ligne)** : nombre de commits, runs W&B / checkpoints / benchmarks récents, tâches Notion closes ou avancées.
- **Signal « Science / Modèle vs Plomberie / Outillage » (1 ligne)** : estimation franche de la répartition de l'effort sur la période (ex. `~30 % modèle/benchmarks vs ~70 % infra/UX`), en écho direct au garde-fou anti-dispersion de l'Axe 2.

---

## Les 3 Axes d'Évaluation Obligatoires

Structurer la restitution selon 3 axes limpides et orientés **résultats tangibles & démarcation** (en s'appuyant sur l'historique Git récent, la To-Do Notion en direct via `.agents/skills/todolist-notion-priorites/scripts/fetch_notion.py --json` et l'état réel des benchmarks/poids) :

### Axe 1 : Avancement vs Objectifs Globaux (Preuve & Démarcation)

Évaluer la maturité du projet sur le triptyque fondamental :

1. **Dataset & Préparation** :
   - Volume de données tokenisées et nettoyées sur les 4 stages (`chess`, `english`, `qa`, `commentary` / multimodal).
   - Qualité du tokenizer BPE et intégration du signal prophylactique (menaces adverses par null-move Stockfish `<n>`).
   - Couverture des sources curées (Lichess Studies, GameKnot, Chessable, YouTube, etc.).
2. **Entraînement & Modélisation (MLOps)** :
   - Avancement des entraînements complets V2 (`stage 1-2-3-4`) et de l'**ablation centrale** (avec vs sans `<n>`).
   - Convergence des courbes W&B (Loss, Perplexité, Learning Rate schedule) et lois d'échelle (`14.5M`, `55M`, `105M` cible, `228M`).
   - Efficacité système (KV Cache adaptatif, `torch.compile`, encodeur & simulateur d'échiquier Rust).
3. **Évaluation, Interprétabilité & Diffusion Externe** :
   - Benchmarks objectifs : Elo Glicko-2, matchs vs **MaiaChess**, Puzzles Lichess + latence/VRAM, métriques **FNMR/NMR**, hallucinations sur plateau, ChessQA/MATE.
   - Interprétabilité mécaniste (**TransformerLens**, sondes / steering).
   - Vitrine externe : démonstrateur Web fluide pour **démonstration externe / soutenance**, poids publiés sur **HuggingFace**, Bot **Lichess**, papier / rapport technique LaTeX.

### Axe 2 : Santé Technique & Dette du Code

Faire un état des lieux sans complaisance de la qualité logicielle (tout en signalant si le temps investi en plomberie/outillage dépasse le temps investi en expériences scientifiques) :

- **Stabilité de l'architecture** : Présence ou non de monolithes à risque (`app.js`, `dataset_hybride.py`) ou de dette critique bloquante.
- **Couverture des tests** : Statut des suites `pytest` (couverture >= 85 %), `node --test` (GUI) et `cargo test` (Rust).
- **Conformité des linters & sécurité** : État de la quality gate (`ruff`, `ty`, `deptry`, `vulture`, `cargo clippy`, linters Web/Markdown) et `uv run task audit`.
- **Intégrité des données & VCS** : Synchronisation DVC / Google Drive et propreté de l'historique Git.

### Axe 3 : Prochaines Étapes Recommandées (Arbitrage ROI)

Sélectionner et ordonner les 2 à 3 chantiers prioritaires à plus fort **score ROI ($V^{1.5}/T$ avec IA)** en s'appuyant sur la To-Do Notion en direct (`fetch_notion.py --json`), en distinguant explicitement :

- le **chemin critique** vers la preuve externe (modèle entraîné, ablations, benchmarks, diffusion) ;
- les tâches de confort ou d'optimisation prématurée à **geler** pour éviter la dispersion.
