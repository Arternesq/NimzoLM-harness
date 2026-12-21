---
name: dette-intellectuelle
description: >-
  Évalue et réduit la dette intellectuelle de l'utilisateur sur l'ensemble du projet NimzoLM via des sessions structurées de
  10 questions (niveaux 1 à 10, jusqu'à 100 questions en marathon) couvrant théorie DL/LLM, architecture & code, data
  & prophylaxie, système/GPU/Rust, MLOps/qualité et défense scientifique (soutenance / jury / papier). Maintient un cache local
  avec répétition espacée par concept (Leitner), invalidation automatique si un fichier source change et reformulation
  obligatoire. À utiliser lorsque l'utilisateur demande "teste-moi", "dette intellectuelle", "quiz niveau X", "interroge-moi
  sur le projet", "marathon 1 à 10", "révision de mes lacunes", "audit mes derniers commits" ou "où en est ma maîtrise".
---

# Audit de Dette Intellectuelle — NimzoLM

Ce skill transforme l'état réel du dépôt **NimzoLM** en banc d'entraînement technique et scientifique (niveaux **1 à 10**, **10 questions par niveau**). L'objectif n'est jamais le « par cœur » de noms de variables, mais la maîtrise active de la **théorie**, des **invariants système**, des **compromis (trade-offs)**, des **modes de défaillance** et de la **défense orale** (soutenance / jury & papier LaTeX).

---

## 1. Principes Non Négociables

1. **Ancrage 100 % réel** : avant de formuler des questions sur le code, la config, Rust, les données ou le pipeline, **lire les fichiers courants du dépôt** (`src/nimzolm/`, `tools/rust_binary_encoder/`, `tools/rust_board_simulator/`, `src/gui/`, `pyproject.toml`, `docs/`, `.agents/rules/AGENTS.md`) afin de ne jamais évaluer sur une implémentation obsolète ou supposée.
2. **Zéro complaisance, zéro indice** :
   - Ne jamais glisser la réponse ou un indice évident dans l'énoncé.
   - Barème strict : **`1`** (complet, exact, raisonnement solide), **`0,5`** (intuition juste mais incomplète, imprécision mathématique/technique ou oubli d'un invariant clé), **`0`** (faux, hors-sujet ou réponse trop vague).
3. **Une question à la fois** : poser **exactement 1 question**, attendre la réponse de l'utilisateur, corriger brièvement avec **score + justification sourcée (liens `file:///` vers les lignes exactes)**, puis enchaîner sur la suivante.
4. **Anti-doublon & Reformulation obligatoire** :
   - Interdiction de reposer un concept présent dans `concepts_verrouilles_interdits` (sauf demande explicite de l'utilisateur).
   - Quand un concept revient depuis `concepts_dus_a_reformuler` ou `concepts_obsoletes_code`, **consulter `angles_deja_poses`** et formuler une question sous un **angle différent** (ex. passer d'une question de définition à un scénario de panne ou un arbitrage).

---

## 2. Les 6 Axes Thématiques Équilibrés

Une session standard de **10 questions** couvre les 6 axes de manière équilibrée (**1 à 2 questions par axe**, répartition fournie par `preparer`) :

| Clé CLI | Libellé | Zones du dépôt à inspecter |
| :--- | :--- | :--- |
| `theorie_llm` | Théorie DL & Transformers | RoPE, SwiGLU, RMSNorm, attention causale, `compute_loss_mask`, scaling laws, *continual pre-training*, KV cache. |
| `architecture_code` | Architecture & Code NimzoLM | `src/nimzolm/model/`, `src/nimzolm/model/server.py`, `src/gui/`, `src/nimzolm/utils/`, Pydantic `frozen`, FastAPI verrous async. |
| `data_pipeline` | Data, Tokenisation & Prophylaxie | `src/nimzolm/corpus/`, stages 1 à 4 (`chess`/`english`/`qa`/`commentary`), Null Move Stockfish depth 4–7, `<game>/<m>/<n>`, `memmap`, `.npz`, BPE. |
| `systeme_perf` | Système, GPU, VRAM & Rust | `tools/rust_binary_encoder/`, `tools/rust_board_simulator/`, contraintes GPU/VRAM, RAM et L3 du poste (`rules/USER.md`), `torch.compile`, TF32, `AsyncBatchPrefetcher`, `spawn`, `.part`+`fsync`. |
| `mlops_qualite` | MLOps, Qualité, DVC & Sécurité | W&B, Glicko-2, DVC/hardlinks NTFS, `pyproject.toml`, `audit_dependances.py`, Ruff/ty/tests, night-run safe. |
| `recherche_echecs` | Échecs & Défense Scientifique | Biais tactiques/zugzwang sans arbre, validité Elo, ablations (`<n>`, Auxiliary Board-State Loss), TransformerLens, défense orale & papier LaTeX. |

---

## 3. Échelle de Difficulté (Niveaux 1 à 10)

| Niveaux | Palier cognitif | Format de passation | Exigences attendues |
| :--- | :--- | :--- | :--- |
| **1 – 3** | **Fondations & Cartographie** | **QCM exigeants** (via `ask_question` ou texte, 4 options crédibles sans piège lexical grossier) + demande d'une **justification courte (1–2 lignes)** dans le chat. | Architecture globale, pipeline multi-stages (1 à 4), format tokens, rôles des modules, outils (`uv`, DVC, Rust, W&B), grands ordres de grandeur. |
| **4 – 6** | **Mécanique & Implémentation** | **Réponses courtes** & **lecture d'extraits réels** du dépôt (5–20 lignes anonymisées ou ciblées) + petits calculs d'ordres de grandeur (VRAM, complexité, dimensions de tenseurs). | Fonctionnement exact de RoPE/SwiGLU/RMSNorm, masquage de loss, `memmap`, KV cache, Glicko-2, écritures atomiques, encodage Rust. |
| **7 – 8** | **Diagnostic, Bugs & Trade-offs** | **Questions ouvertes** : scénarios de panne réels, analyse de régressions, arbitrages techniques (« pourquoi X plutôt que Y ? », « que casse Z ? »). | Swap RAM / L3, `torch.compile` + `_orig_mod.`, `WinError 10013`, hardlinks DVC en lecture seule, biais Null Move sur zugzwang/finales, data leakage. |
| **9 – 10** | **Défense Jury & Reviewer** | **Mise en situation orale / critique scientifique** : objection de reviewer ou membre de jury + **1 relance piégeuse** possible sur la réponse initiale avant d'attribuer la note finale. | Limites fondamentales d'un décodeur sans arbre, plan d'ablations rigoureux pour le papier, validité statistique des benchmarks, scalabilité `14.5M → 228M`, interprétabilité. |

> [!TIP]
> Pour les niveaux **1–3**, utiliser `ask_question` uniquement pour le choix QCM **ou** poser le QCM directement en texte (A/B/C/D) afin que l'utilisateur puisse répondre en un seul message `B — parce que ...` (plus fluide pour la justification courte).

---

## 4. Les 5 Modes de Lancement

1. **Mode Niveau (`niveau`)** *(défaut)* : accès libre à n'importe quel niveau `1` à `10` (10 questions équilibrées sur les 6 axes). Seuil de validation du niveau : **≥ 7 / 10**.
2. **Mode Marathon (`marathon`)** : enchaînement progressif **Niveau 1 → 10** (100 questions au total), joué **1 niveau par session** avec reprise automatique entre sessions via `marathon.niveau_courant`.
3. **Mode Révision Lacunes (`lacunes`)** : session ciblée sur les concepts arrivés à échéance (`concepts_dus_a_reformuler`) et les concepts invalidés par modification de code (`concepts_obsoletes_code`). Si moins de 10 concepts sont dus, compléter avec de nouveaux concepts sur les axes les plus faibles.
4. **Mode Ciblé par Axe (`axe`)** : 10 questions concentrées sur un seul des 6 axes (niveau libre ou progressif).
5. **Mode Audit des Derniers Commits (`audit_commits`)** : interroge l'utilisateur uniquement sur les fichiers modifiés récemment (`audit-commits --nb-commits N`) pour rembourser la dette intellectuelle au fil de l'eau avant qu'elle ne s'accumule.

---

## 5. Script CLI & Cache Local (Répétition Espacée)

Le script déterministe réside dans `.agents/skills/dette-intellectuelle/scripts/gestion_quiz.py` et stocke la mémoire locale dans `.agents/skills/dette-intellectuelle/data/memoire_dette.json` (dossier `.agents/` déjà gitignoré).

### Règle Leitner & Invalidation par Code

- **`0` (ratée)** → boîte `0`, `reussites_consecutives = 0`, rappel à **J+3**.
- **`0,5` (partielle)** → boîte `1`, `reussites_consecutives = 0`, rappel à **J+14**.
- **`1` (réussie 1×)** → boîte `2`, `reussites_consecutives = 1`, rappel à **J+60**.
- **`1` (réussie 2× de suite)** → boîte `3` (**maîtrisée**), rappel à **J+180**.
- **Invalidation automatique** : chaque passage enregistre le **SHA-256** de chaque fichier source lié (`fichiers_sources`). Si l'un de ces fichiers est modifié sur disque, le concept passe automatiquement en statut `obsolete_code` et redevient éligible immédiatement.

### Commandes CLI (toujours avec `uv run --no-sync`)

```powershell
# 1. Consulter le tableau de bord global (niveaux validés, scores par axe, lacunes dues) :
uv run --no-sync python .agents/skills/dette-intellectuelle/scripts/gestion_quiz.py statut

# 2. Préparer une session (récupère concepts dus, obsolètes, verrouillés et répartition des 6 axes) :
uv run --no-sync python .agents/skills/dette-intellectuelle/scripts/gestion_quiz.py preparer --mode niveau --niveau 5 --nb-questions 10

# 3. Auditer les N derniers commits Git (mode audit_commits) :
uv run --no-sync python .agents/skills/dette-intellectuelle/scripts/gestion_quiz.py audit-commits --nb-commits 5

# 4. Vérifier les concepts devenus obsolètes suite à des changements de code :
uv run --no-sync python .agents/skills/dette-intellectuelle/scripts/gestion_quiz.py verifier-obsolescence

# 5. Sauvegarder une question au fil de l'eau (utile en cas d'arrêt anticipé avant Q10) :
uv run --no-sync python .agents/skills/dette-intellectuelle/scripts/gestion_quiz.py enregistrer-question --concept-id kv-cache-seuil-500 --titre "Seuil adaptatif du KV Cache" --axe systeme_perf --niveau 5 --score 1 --angle "Arbitrage prefill+decode vs causal direct sous 500 tokens" --fichiers src/nimzolm/model/architecture.py

# 6. Enregistrer une session complète en fin de série (via fichier temporaire JSON dans scratch/ ou --stdin) :
uv run --no-sync python .agents/skills/dette-intellectuelle/scripts/gestion_quiz.py enregistrer-session --json-file <chemin_session.json>
```

Format JSON attendu par `enregistrer-session` :

```json
{
  "mode": "niveau",
  "niveau": 5,
  "axe_cible": null,
  "questions": [
    {
      "concept_id": "kv-cache-seuil-500",
      "titre": "Seuil adaptatif du KV Cache (500 tokens)",
      "axe": "systeme_perf",
      "niveau": 5,
      "score": 1.0,
      "angle": "Justification du seuil 500 tokens vs batch B >= 5",
      "fichiers_sources": ["src/nimzolm/model/architecture.py"],
      "note_lacune": ""
    }
  ]
}
```

---

## 6. Protocole d'Exécution d'une Session

### Phase A — Initialisation

1. Si l'utilisateur ne précise pas de niveau ni de mode, lancer `statut` pour lui montrer où il en est et lui proposer le mode/niveau le plus pertinent (ou lancer directement le niveau demandé).
2. Exécuter `preparer` (et `audit-commits` si mode `audit_commits`).
3. Lire les fichiers sources pertinents du dépôt afin d'ancrer les 10 questions sur le code actuel.
4. Planifier mentalement les **10 questions** en respectant :
   - La répartition cible sur les 6 axes (`repartition_axes_cible`).
   - Priorité aux `concepts_obsoletes_code` et `concepts_dus_a_reformuler` (en variant l'angle par rapport à `angles_deja_poses`).
   - Exclusion stricte des `concepts_verrouilles_interdits`.
   - Aucun spoiler du plan des 10 questions à l'utilisateur.

### Phase B — Boucle Question par Question (`1/10` → `10/10`)

1. Afficher l'en-tête compact : **`Question X/10 · Niveau N · <Axe>`** (indiquer discrètement `[Rappel espacé]` ou `[Code modifié]` si applicable, sans dévoiler la réponse).
2. Poser la question de façon nette, précise et sans indice.
3. À réception de la réponse :
   - Pour les **niveaux 9–10**, si la réponse est globalement solide mais laisse une faille méthodologique ou un angle mort, poser **1 relance piégeuse** courte avant de noter définitivement.
   - Attribuer le score **`1`**, **`0,5`** ou **`0`**.
   - Donner un **corrigé concis (3–6 lignes max)** avec lien cliquable `file:///` vers les fichiers/lignes concernés.
   - Si l'utilisateur demande d'arrêter avant la fin (`stop`, `pause`), sauvegarder immédiatement les questions déjà jouées via `enregistrer-question` afin de ne rien perdre.
4. Enchaîner directement sur la question suivante dans le même message (sauf après `10/10`).

### Phase C — Clôture, Persistance & Bilan Visuel

1. À la fin de la 10e question, écrire le JSON de session dans `<appDataDir>/brain/<conversation-id>/scratch/session_dette.json` puis appeler `enregistrer-session --json-file ...`.
2. Lire la sortie JSON (`session` + `tableau_de_bord`) et générer un **widget visuel inline** (conforme au skill `generative_ui`) dans le dossier d'artefacts (`bilan_dette_<session_id>.html`, `UserFacing: true`, `RequestFeedback: false`), puis l'intégrer avec `<agent-embed src="file:///..."></agent-embed>` :
   - **Contraintes visuelles** : `<body class="bg-transparent text-[var(--foreground)] antialiased p-0 m-0">`, hauteur compacte **`< 450px`** (zéro `h-screen` / `height: 100%`), couleurs sémantiques (`--primary`, `--success`, `--warning`, `--error`, `--card-border`, `--muted-foreground`, `--chart-1..6`).
   - **Contenu du widget** :
     - Bandeau synthèse : score de la session (`/10`), statut (`Validé` / `À consolider`), état du marathon ou nombre de niveaux validés (`X/10`).
     - **Radar SVG (6 axes)** ou **barres horizontales de maîtrise** sur les 6 axes (`session` vs `global`).
     - **Frise compacte des 10 paliers (`1` à `10`)** montrant les niveaux validés, le niveau courant et les meilleurs scores.
3. Sous le widget, afficher un **court plan de remédiation** en Markdown (uniquement les concepts notés `0` ou `0,5`, avec leur prochaine date de rappel `J+3` / `J+14` et les fichiers exacts à relire), puis proposer la suite (niveau suivant, pause, ou révision ciblée).
