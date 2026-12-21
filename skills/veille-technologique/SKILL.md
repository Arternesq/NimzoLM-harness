---
name: veille-technologique
description: >-
  Réalise une veille technologique scientifique ciblée autour de NimzoLM (échecs & Transformers sans arbre,
  interprétabilité mécaniste & world models, commentaire de parties & raisonnement CoT/RL, benchmarks NLP/jeux, et
  architecture petits LLMs). Collecte en direct via arXiv, OpenAlex et HuggingFace Daily Papers sur 7 jours, 30 jours,
  1 an, ainsi que les classiques incontournables, rappels espacés et analyse des sections Future Work / Limitations
  de la lignée ChessGPT pour faire émerger des pistes de recherche inédites. À utiliser lorsque l'utilisateur demande
  "fais-moi une veille", "quels nouveaux papiers ?", "veille de la semaine / du mois", "un classique à lire",
  "quoi de neuf en recherche ?", "regarde les future work", "quelles pistes pas encore étudiées ?", ou veut un
  deep-dive / BibTeX sur un papier.
---

# Veille Technologique Scientifique — NimzoLM

Ce skill automatise la veille recherche autour de **NimzoLM** sur 4 fenêtres temporelles (**7 derniers jours**, **30 derniers jours**, **dernière année**, **classiques incontournables**) avec un mécanisme de **répétition espacée** et un module dédié d'**extraction des sections *Future Work / Limitations* de la lignée ChessGPT** pour détecter des pistes de recherche encore vierges pour le projet.

---

## 1. Axes Thématiques & Pondération

Le script de collecte score automatiquement les papiers selon 5 axes (4 principaux + 1 secondaire) :

1. **Échecs, Jeux & Transformers sans arbre** *(poids fort — `echecs_llm`)* : Searchless Chess, LLM-as-player, Maia / modélisation humaine Elo, prophylaxie, moteurs sans MCTS.
2. **Interprétabilité mécaniste & World Models** *(poids fort — `interpretabilite`)* : Othello-GPT, probes linéaires échiquéens, TransformerLens, SAE, *look-ahead* appris, *Auxiliary Board-State Loss*.
3. **Langage naturel, Commentaire de parties & Raisonnement** *(poids fort — `commentaire_raisonnement`)* : génération de commentaires coup par coup, multimodalité jeu+texte, CoT stratégique, GRPO / RLVR.
4. **Benchmarks NLP & Évaluation de LLMs sur jeux** *(poids fort — `benchmarks_eval`)* : ChessBench, GameBench, évaluation du raisonnement séquentiel, légalité, classement Elo / Bradley-Terry / Glicko-2.
5. **Architecture & Efficacité des petits LLMs (< 500M)** *(poids secondaire — `archi_petits_llm`)* : scaling laws, *continual pre-training* / *catastrophic forgetting*, KV-Cache, RoPE, SwiGLU, distillation.

---

## 2. Script Autonome & Commandes

Le script réside dans `.agents/skills/veille-technologique/scripts/veille_papiers.py`. Il interroge **arXiv**, **OpenAlex** et **HuggingFace Daily Papers** (aucune clé API obligatoire).

> [!NOTE]
> **Exécution réseau sous Antigravity (Windows)** : comme ce script effectue des appels HTTPS externes vers arXiv, OpenAlex et HuggingFace, l'exécuter avec `BypassSandbox: true` si la sandbox bloque le réseau, en gardant `--no-sync` pour éviter toute résolution PyPI.

```powershell
# 1. Collecte complète (7j + 30j + 1an + rappels impactants + classiques) :
uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py collecter

# 2. Collecte ciblée sur un axe précis (echecs_llm | interpretabilite | commentaire_raisonnement | benchmarks_eval | archi_petits_llm) :
uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py collecter --axe interpretabilite --limite 5

# 3. Tracer la date de dernière recommandation après avoir présenté des papiers à l'utilisateur :
uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py enregistrer-recommandation arxiv:2402.04494 arxiv:2403.15498

# 4. Marquer un papier (statut : nouveau | a_lire | lu | impactant | ignore | cite_dans_papier, impact 1-5) :
uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py marquer arxiv:2403.15498 --statut impactant --impact 5 --note "Méthode de linear probes à reproduire sur NimzoLM 105M"

# 5. Générer le BibTeX prêt pour le papier LaTeX :
uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py bibtex arxiv:2402.04494 arxiv:2306.09200

# 6. Extraire les sections Future Work / Limitations des papiers les plus liés à ChessGPT (arXiv HTML + fallback ar5iv) :
uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py future-work --limite 6 --citant-chessgpt

# 7. Extraire le Future Work sur des papiers arXiv précis :
uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py future-work arxiv:2306.09200 arxiv:2610.03695 arxiv:2610.25356

# 8. Consulter l'état de la mémoire locale et les prochains rappels :
uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py statut
```

### Mémoire locale & Répétition espacée

- Catalogue curaté des fondateurs : `.agents/skills/veille-technologique/data/classiques.json` (~22 papiers clés).
- Mémoire locale persistante : `.agents/skills/veille-technologique/data/memoire_veille.json` (trace `premiere_vue`, `derniere_recommandation`, `nb_recommandations`, `statut`, `impact`, `note`).
- Un papier déjà recommandé n'est pas reproposé avant **30 jours** (`--delai-rappel 30`). Passé ce délai, les papiers marqués `impactant`, `a_lire`, `impact >= 4` ou classiques remontent automatiquement dans les sections **Rappels impactants** et **Classiques à ne pas louper**.

---

## 3. Protocole de Restitution à l'Utilisateur

Lorsque le skill est déclenché :

1. **Lancer `collecter`** (ou `statut` si l'utilisateur demande uniquement ses rappels / classiques).
2. **Sélectionner et synthétiser** dans le chat (en français, niveau technique senior sans vulgarisation naïve) selon les 5 blocs :
   - **Ces 7 derniers jours** (2 à 4 papiers max ; indiquer clairement s'il n'y a rien de notable cette semaine plutôt que de meubler avec du hors-sujet).
   - **Le dernier mois** (2 à 4 papiers).
   - **La dernière année (les plus cités / marquants)** (2 à 4 papiers, avec compteur de citations OpenAlex si disponible).
   - **Rappel de papiers impactants à relire** (1 à 2 papiers issus de la mémoire dont `derniere_recommandation` > 30 jours, en mentionnant la date de dernière recommandation).
   - **Classique à ne pas louper** (1 à 2 papiers issus du catalogue curaté).
   - **Piste Future Work inédite (lignée ChessGPT)** *(optionnel en veille standard, obligatoire en mode pistes)* : 1 direction de recherche non encore couverte par NimzoLM, extraite des *Future Work / Limitations* via `future-work`.
3. **Format obligatoire par papier** :
   - **Titre** (lien cliquable arXiv/URL) — *Auteurs principaux (date) · Source · Citations/Upvotes si dispo*
   - **Idée clé** : 2 à 3 lignes denses sur la méthode et les résultats chiffrés.
   - **Implication pour NimzoLM** : lien concret avec l'architecture (RoPE/SwiGLU/KV-Cache), les données (`<n>` prophylaxie, stages 2–4), l'évaluation (Glicko-2, légalité, TransformerLens) ou la section *Related Work* du papier LaTeX.
4. **Tracer automatiquement les recommandations** : juste avant ou en parallèle de la réponse finale, exécuter `enregistrer-recommandation <ids...>` pour tous les papiers présentés afin de maintenir `derniere_recommandation` à jour.
5. **Proposer les actions de suite en fin de réponse** :
   - **Pistes Future Work (lignée ChessGPT)** : lancer une analyse dédiée des *Future Work / Limitations* pour identifier des directions de recherche vierges.
   - **Deep-Dive PDF** : télécharger le PDF complet d'un papier (via le skill `literature-search-arxiv`) et rédiger une fiche de lecture critique orientée NimzoLM.
   - **Export BibTeX** : générer les entrées `.bib` prêtes pour le papier LaTeX (`veille_papiers.py bibtex ...`).
   - **Mise à jour mémoire** : marquer un papier comme `impactant`, `lu`, `a_lire`, `cite_dans_papier` ou `ignore`.

### 3.1. Mode dédié « Pistes de Recherche (Future Work lignée ChessGPT) »

Lorsque l'utilisateur demande les **pistes de recherche inédites**, les **trous dans la littérature** ou les **Future Work liés à ChessGPT** :

1. **Collecter les extraits bruts** : exécuter `veille_papiers.py future-work --limite 6 --citant-chessgpt` (avec `BypassSandbox: true` si la sandbox bloque HTTPS). Si un papier clé a `source_texte == "indisponible"`, compléter ponctuellement via `literature-search-arxiv`.
2. **Filtrage anti-redondance obligatoire** (*ne jamais proposer ce que NimzoLM fait ou prévoit déjà*) :
   - Croiser chaque piste avec **ce qui est déjà implémenté** (`.agents/rules/AGENTS.md` et codebase : RoPE/SwiGLU, `<n>` prophylaxie Null Move, `<welo>/<belo>`, Trie SAN, multi-stage, etc.).
   - Croiser chaque piste avec la **To-Do Notion** (via `.agents/skills/todolist-notion-priorites/scripts/fetch_notion.py --json`) pour écarter ce qui est déjà au backlog (ex. TransformerLens, DPO prophylaxie, CoT `<c>/<e>/<pv>`, JEPA+SIGReg, Queen+Maia, lois d'échelle, probes/steering, etc.).
   - Regrouper brièvement en fin de réponse les pistes écartées (*« Déjà couvert / déjà dans Notion »*, 1 ligne par piste) afin de prouver que le filtrage a été fait.
3. **Restituer 3 à 5 pistes véritablement inédites**, classées par pertinence pour NimzoLM, selon ce format :
   - **Piste & Origine** : nom clair de la direction + papier(s) source(s) et verrou exact cité en *Future Work / Limitations*.
   - **Pourquoi ça reste ouvert** : limite technique, donnée ou méthodologique non résolue par les auteurs.
   - **Avantage asymétrique pour NimzoLM** : en quoi un petit décodeur unifié (55M–228M), le token prophylactique `<n>` ou le pipeline multi-stage permet d'attaquer ce problème proprement sur un GPU mono-carte grand public (cf. `rules/USER.md`).
   - **Estimation ROI ($V^{1.5}/T$ avec IA) & Horizon** : `À tester post-V2`, `Thèse / Papier n°2`, ou `Hors portée GPU solo`.

---

## 4. Clés API Optionnelles (Aucune requise par défaut)

Les 3 sources fonctionnent **sans aucune clé API** par défaut. Si le volume de requêtes augmente, des variables optionnelles peuvent être ajoutées dans `.agents/.env` (jamais commitées) :

- `OPENALEX_EMAIL` : adresse e-mail pour entrer dans le *polite pool* OpenAlex (débit plus rapide, gratuit).
- `OPENALEX_API_KEY` : clé OpenAlex optionnelle (gratuite sur [openalex.org](https://openalex.org)).
- `HF_TOKEN` : jeton HuggingFace en lecture seule (`Read`, gratuit sur [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens)) pour éviter les limites anonymes.
