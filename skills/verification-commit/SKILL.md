---
name: verification-commit
description: >-
  Exécute le rituel complet de vérification de l'intégrité du code avant commit (linters, tests, Git, DVC)
  en mode strict "Pas de modification". À utiliser lorsque l'utilisateur demande une vérification avant commit,
  "est-ce que tout est bon ?", "dernière vérif avant de commit", "check avant commit", ou prépare un commit.
---

# Rituel de Vérification avant Commit (Quality Gate)

Ce skill applique le protocole strict de vérification avant commit défini pour le projet.

> [!CAUTION]
> **RÈGLE D'OR : MODE « PAS DE MODIFICATION »**
> Dès que l'utilisateur demande une vérification avant commit, **ne modifier aucun fichier sur le disque**.
> Ne pas tenter de reformater, d'éditer ou de corriger automatiquement sans son accord explicite préalable.

---

## 1. Étapes de Vérification Séquentielle

### Option Rapide : Le Runner Automatisé en 1 Clic

Le skill dispose d'un script dédié exécutant l'ensemble de la suite (hooks sécurité sans redondance, Ruff, Deptry, Vulture, ty, Pytest, Rust, Web, Markdown) avec affichage d'un tableau de synthèse Rich :

```powershell
# Suite complète (hors sandbox Windows pour test_server.py) :
uv run --no-sync python .agents/skills/verification-commit/scripts/check_quality_gate.py

# Mode sandbox Windows (isole test_server.py pour éviter WinError 10013) :
uv run --no-sync python .agents/skills/verification-commit/scripts/check_quality_gate.py --ignore-server

# Inclure les vérifications du sous-dépôt .agents/ (ruff, ty, markdownlint, pytest si présent) :
uv run --no-sync python .agents/skills/verification-commit/scripts/check_quality_gate.py --inclure-agents

# Mode rapide local (omet Rust, couverture --cov et audit CVE réseau) :
uv run --no-sync python .agents/skills/verification-commit/scripts/check_quality_gate.py --rapide --ignore-server --inclure-agents
```

### Option Manuelle : Inspection Étape par Étape

### Étape 1.1 : Inspection de l'état Git et DVC

Lancer les commandes d'inspection non destructives :

```powershell
git status -sb
git diff --stat
uv run --no-sync dvc status drive/models.dvc drive/results.dvc
# Uniquement si un dataset a été modifié (évite le hachage complet de ~190 Go) :
# uv run --no-sync dvc status drive/data.dvc
```

Vérifier :

- Qu'aucun fichier indésirable n'est non suivi (notamment clés d'API, secrets, `.env`, caches locaux, fichiers `.part` orphelins).
- Que les fichiers modifiés correspondent exactement aux objectifs de la session.
- Que les gros fichiers de données ou de modèles sous `drive/` sont bien pris en charge par DVC et non par Git.

### Étape 1.2 : Exécution de la Quality Gate (Linters & Tests)

Lancer la suite de validation par domaine (`uv run --no-sync task check-docs | check-web | check-rust | check-python`) ou étape par étape :

```powershell
uv run --no-sync ruff check src/
uv run --no-sync ruff format --check src/
uv run --no-sync deptry src/
uv run --no-sync vulture src/ --min-confidence 70
uv run --no-sync ty check src/
uv run --no-sync pytest --ignore=src/tests/test_server.py
# Lancer src/tests/test_server.py hors sandbox sous Windows (WinError 10013 sinon) :
uv run --no-sync pytest src/tests/test_server.py
```

Si des modifications concernent les crates Rust (`tools/rust_binary_encoder/` ou `tools/rust_board_simulator/`) :

```powershell
cargo fmt --manifest-path tools/rust_binary_encoder/Cargo.toml --check
cargo fmt --manifest-path tools/rust_board_simulator/Cargo.toml --check
cargo clippy --manifest-path tools/rust_binary_encoder/Cargo.toml --all-targets -- -D warnings
cargo clippy --manifest-path tools/rust_board_simulator/Cargo.toml --all-targets -- -D warnings
cargo test --manifest-path tools/rust_binary_encoder/Cargo.toml
cargo test --manifest-path tools/rust_board_simulator/Cargo.toml
```

Si des modifications concernent l'interface Web (`src/gui/`, `src/tests/gui/`) ou la documentation Markdown :

```powershell
npx prettier --check "src/gui/**/*.{js,html,css}" "src/tests/gui/**/*.js" eslint.config.js package.json .markdownlint-cli2.jsonc
npx eslint --max-warnings 0 "src/gui/**/*.{js,html}" "src/tests/gui/**/*.js" eslint.config.js
npx stylelint --max-warnings 0 "src/gui/**/*.css"
npx htmlhint "src/gui/**/*.html"
node --test "src/tests/gui/**/*.test.js"
npx markdownlint-cli2 "**/*.md"
```

Si des scripts internes ou skills sous `.agents/` ont été modifiés, passer également `ruff check`, `ruff format --check`, `ty check` et `markdownlint-cli2` dessus pour éviter tout faux positif en local.

Vérifier :

- **0 erreur** et **0 avertissement**.
- 100 % des tests unitaires `pytest` et `node --test` au vert.

### Étape 1.3 : Seuil CodeRabbit (Diff Git total > 300 lignes)

Le script `check_quality_gate.py` mesure automatiquement le volume total du diff Git (insertions + suppressions sur fichiers suivis + lignes des nouveaux fichiers non suivis non ignorés, en lecture seule) :

- **Si `diff_total <= 300` lignes** : la Quality Gate locale suffit ; ne pas lancer CodeRabbit sauf demande explicite.
- **Si `diff_total > 300` lignes** :
  - Respecter la règle d'or « Pas de modification » : ne modifier aucun fichier automatiquement.
  - **Prévenir explicitement l'utilisateur** avant le commit (comme pour le rappel `Ctrl+N` après commit) et proposer de lancer la revue sémantique locale via le subagent `code-reviewer` (`coderabbit review --agent`) ou via `/coderabbit:review`.
  - Avant tout envoi incluant des fichiers non suivis (`--include-untracked`), vérifier l'absence de secrets (`.env`, clés API) ou de données lourdes (`drive/`, `scratch/`).

### Étape 1.4 : Audit d'écart consignes ↔ pratique (mini-`/learn`, silencieux par défaut)

Avant de conclure, vérifier mentalement s'il existe dans la session un **écart à forte valeur ajoutée** entre la pratique réelle de l'utilisateur et les consignes (`.agents/rules/AGENTS.md` ou `.agents/skills/*/SKILL.md`) :

- **Filtre strict** — ne rien proposer sauf dans l'un de ces 3 cas :
  1. L'utilisateur a explicitement corrigé l'agent sur une préférence, une convention ou un choix de workflow.
  2. Un piège technique ou d'environnement récurrent a été découvert durant la session.
  3. Une consigne existante dans `.agents/rules/AGENTS.md` ou un skill est devenue obsolète ou contradictoire avec la pratique.
- **Interdit** : ne jamais proposer un résumé ou une description de la tâche venant d'être effectuée.
- **Silencieux par défaut** : si aucun des 3 cas n'est avéré, **omettre totalement** la section 5 de la restitution.
- **Mode lecture seule strict** : ne rien modifier sur le disque tant que l'utilisateur n'a pas validé explicitement.

---

## 2. Protocole de Restitution

Fournir une réponse synthétique et rigoureusement structurée en 4 parties (plus une 5e partie optionnelle uniquement si l'étape 1.4 a déclenché) :

1. **Bilan de santé technique** :
   - État des tests : `X / X tests passés`.
   - État des linters : `Ruff : 0 erreur`, `Clippy / GUI : OK`.
   - État Git & DVC : confirmation des fichiers stagés / unstagés et statut du seuil CodeRabbit (`<= 300 lignes` ou `> 300 lignes — revue recommandée / effectuée`).

2. **Carte des changements (synthèse par fichier)** :
   - Objectif : maintenir la carte mentale du dépôt (quel fichier porte quelle responsabilité) et éviter la dette cognitive sur les diffs lus en diagonale. Si certains fichiers modifiés ne sont pas déjà en contexte, inspecter leur diff en lecture seule (`git diff -- <fichier>`) ou lire les nouveaux fichiers avant de synthétiser.
   - Format scannable et borné : **1 puce par fichier** (regrouper par domaine si > 6 fichiers : `src/`, `src/tests/`, `tools/`, `docs/`, `.agents/`) au format `` `chemin/fichier` (`+créé` | `~modifié` | `-supprimé`) `` -> rôle du fichier (si nouveau ou changement de responsabilité) + symboles clés ajoutés, modifiés ou supprimés (classes, fonctions, endpoints, suites de tests) + le *pourquoi* en quelques mots.
   - Omettre les changements purement cosmétiques (imports, formatage, renommages triviaux).
   - **Points d'attention** (1 à 2 lignes max, uniquement si applicable) : signaler tout choix d'implémentation non trivial introduit par le diff (nouveau couplage, compromis perf/mémoire, hypothèse structurante, edge case).

3. **Proposition de Message de Commit** :
   - Respecter le style de commit du projet :
     - Toujours commencer par une **Majuscule** après le préfixe de type.
     - Structure descriptive et dense, séparée par des virgules ou points-virgules, centrée uniquement sur ce qui est nouveau ou corrigé (fonctionnalités, architecture, gains mesurés).
     - Ne jamais mentionner la couverture de tests, le nombre de tests, les linters, la CI ou les revues CodeRabbit dans le message de commit.
     - Avant de proposer ou reproposer un message de commit, vérifier `git status -sb` et `git log -n 3 --oneline` pour ne jamais rappeler un commit déjà effectué ou obsolète.
     - Choisir le bon type selon les alias du projet :
       - `feat:` Nouvelle fonctionnalité, nouveau modèle, nouvelle capacité.
       - `fix:` Correction de bug.
       - `refactor:` Restructuration de code sans changement de comportement.
       - `docs:` Documentation, tutoriels.
       - `deps:` Dépendances (`pyproject.toml`, uv).
       - `data:` Modification de pipelines de données ou de datasets.

4. **Bloc de commandes prêt à copier-coller (PowerShell)** :
   - Fournir les commandes exactes utilisant les alias du projet :

   ```powershell
   git a1 chemin/vers/fichier1 chemin/vers/fichier2
   git cfeat "Message descriptif avec Majuscule"
   ```

   *(ou `git a2` si tous les fichiers du repo doivent être ajoutés après reset propre).*

5. **Proposition de mise à jour des consignes (optionnelle — uniquement si étape 1.4 déclenchée)** :
   - Préciser explicitement qu'**aucun fichier n'a été modifié sur disque**.
   - Indiquer le fichier ciblé (`.agents/rules/AGENTS.md` ou `.agents/skills/.../SKILL.md`), la raison en 1 ligne (l'écart constaté) et l'extrait court proposé (avant/après ou puce à ajouter).
   - Demander validation à l'utilisateur ; s'il accepte, appliquer la modification, passer `markdownlint-cli2` et fournir le bloc PowerShell mis à jour pour l'inclure dans le commit courant.
