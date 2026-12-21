---
name: redaction-papier-ml
description: >-
  Guide la rédaction d'articles scientifiques ML/IA en LaTeX pour NimzoLM (arXiv, NeurIPS, ICML, ICLR, COLM, ACL,
  AAAI) : structuration narrative, rigueur expérimentale, vérification anti-hallucination des citations BibTeX et
  utilisation des templates LaTeX. À utiliser lorsque l'utilisateur rédige, structure, relit ou formate le papier NimzoLM.
---

# Rédaction d'Article Scientifique ML — NimzoLM

Ce skill cadre la rédaction d'un papier ML/IA publiable (arXiv, NeurIPS, ICLR, ICML, COLM, ACL, AAAI) à partir du dépôt **NimzoLM**. Le code, les expériences et les chiffres restent la seule source de vérité ; l'agent rédige des brouillons complets et concrets sur lesquels l'utilisateur itère.

---

## 1. Règle d'Or : Zéro Citation Hallucinée

**Ne jamais écrire d'entrée BibTeX de mémoire.** Les références inventées ou approximatives (mauvais auteurs, année ou DOI) exposent à un *desk reject*.

1. **Récupérer et vérifier par outil** avant toute citation :
   - Utiliser en priorité le script local du projet :

     ```powershell
     uv run --no-sync python .agents/skills/veille-technologique/scripts/veille_papiers.py bibtex arxiv:2402.04494 arxiv:2306.09200
     ```

   - Compléter si besoin via les skills `literature-search-arxiv` et `literature-search-openalex` (vérifier l'existence et la correspondance exacte du claim attribué au papier).
2. **En cas d'impossibilité de vérifier**, insérer un marqueur explicite et prévenir l'utilisateur :

   ```latex
   \cite{PLACEHOLDER_auteur2024_a_verifier} % TODO: Vérifier existence et BibTeX
   ```

---

## 2. Architecture Narrative (Principe « What / Why / So What »)

Un papier n'est pas un catalogue d'expériences : c'est **une contribution centrale prouvée par des ablations**.

- **Test en 1 phrase** : verrouiller la contribution principale avec l'utilisateur avant de rédiger.
- **Allocation de l'effort** : les reviewers lisent d'abord *Titre → Abstract → Introduction → Figures* (Figure 1 critique), puis seulement *Methods*. Soigner ces 4 blocs en priorité.

### Structure type

1. **Abstract (formule en 5 phrases — Farquhar)** :
   - *(1)* Ce qu'on introduit/démontre. *(2)* Pourquoi c'est difficile et important. *(3)* Comment on le fait (mots-clés techniques). *(4)* Quelles preuves/ablations on apporte. *(5)* Le résultat chiffré le plus marquant.
   - Banalités interdites (*« Large language models have achieved remarkable success... »*).
2. **Introduction (1–1,5 page max)** : problème précis, intuition, aperçu de l'approche, liste de 2–4 contributions chiffrées (1–2 lignes par puce). La section *Methods* doit démarrer avant la page 3.
3. **Figure 1** : graphique vectoriel (`PDF`), légende autonome compréhensible sans le texte, lisible en niveaux de gris / daltonisme.
4. **Methods** : reproductible sans ambiguïté (architecture, format de tokens `<m>/<n>`, masquage de loss, hyperparamètres, compute GPU/heures, seeds). Garder les ablations pour *Experiments*.
5. **Experiments** : pour chaque expérience, annoncer quel claim elle teste, comparer à **iso-FLOPs / iso-tokens** (et iso-parties si pertinent), indiquer barres d'erreur / intervalles de confiance (ex. Glicko-2 RD) et matériel exact (GPU et VRAM exacts du poste).
6. **Related Work** : structuré par **axes méthodologiques** (ex. *Searchless Chess*, *World Models & Probes*, *Commentaire multimodal*), jamais comme une liste chronologique papier par papier.
7. **Limitations (obligatoire)** : honnête et chirurgicale (taille de modèle, absence de recherche arborescente en finale/zugzwang, bruit du Null Move en positions calmes) en expliquant pourquoi elles n'invalident pas la contribution centrale.

### Protocole expérimental arrêté (Papier n°1 NimzoLM)

- **Étape 1 (Pré-entraînement 2×2 sur `105M`)** : `<n>` Null Moves × tête auxiliaire plateau (+ 1 contrôle *pause tokens* pour isoler l'effet *extra compute*).
- **Étape 2 (Lois d'échelle 1×4)** : recette gagnante entraînée sur `14.5M`, `55M`, `105M` (déjà fait) et `228M`.
- **Étape 3 (Post-training cumulatif sur la meilleure taille, cible `228M`)** : `+Stage 3 QA → +DPO prophylaxie/commentaires → +réfutations Stage 4`, avec la baseline `(0,0)` portée en témoin jusqu'au Stage 4 + interprétabilité (`TransformerLens` / steering).
- **Hors scope Papier n°1 (reporté en V3 / Papier n°2)** : `LLM-JEPA + SIGReg`, `CoT <c>/<e>/<pv>`, `RAG`, sweeps W&B.

---

## 3. Style Scientifique (Clarté & Précision)

- **Une unité = une idée** : 1 paragraphe = 1 point précis ; placer l'information nouvelle / le chiffre clé en fin de phrase.
- **Verbes d'action, zéro remplissage** : supprimer *actually, very, really, basically, quite* ; préférer *« We analyzed »* à *« We performed an analysis »*.
- **Vocabulaire précis et constant** : dire *accuracy*, *Elo Glicko-2* ou *latence* plutôt que *performance* ; garder exactement le même terme pour un même concept du début à la fin ; éviter le hedging inutile (*may*, *might*, *can*).
- **Langue du manuscrit** : rédiger le papier en **anglais académique** (standard conférences / arXiv), tout en échangeant et en justifiant les choix **en français** avec l'utilisateur.

---

## 4. Templates LaTeX & Règles de Soumission

Les templates officiels prêts à copier se trouvent dans `.agents/skills/redaction-papier-ml/templates/` :

| Conférence | Limite pages | Dossier template | Exigence spécifique clé |
| :--- | :--- | :--- | :--- |
| **NeurIPS** | 9 pages | `templates/neurips2025/` | Paper checklist obligatoire |
| **ICLR** | 9 pages | `templates/iclr2026/` | Déclaration d'usage LLM |
| **ICML** | 8 pages | `templates/icml2026/` | Broader Impact Statement |
| **COLM** | 9 pages | `templates/colm2025/` | Focus modèles de langage |
| **ACL** | 8 pages | `templates/acl/` | Section Limitations obligatoire |
| **AAAI** | 7 pages | `templates/aaai2026/` | Respect strict du `.sty` |

### Bonnes pratiques LaTeX

- **Toujours copier le dossier complet** du template (`.sty`, `.bst`, macros) et vérifier la compilation vierge (`latexmk -pdf main.tex` ou `pdflatex` + `bibtex`) avant toute édition (voir `templates/README.md` pour les points d'entrée `.tex` et bascules double-blind).
- **Ne jamais modifier les fichiers `.sty`** ni copier de préambule d'un template vers un autre lors d'une conversion de conférence (migrer uniquement le contenu des sections).
- **Double-blind** : anonymiser auteurs, liens GitHub/HuggingFace et auto-citations avant soumission.
- **Checklist finale avant soumission** : dérouler `references/checklist-soumission.md` (cohérence 100 % chiffres texte ↔ tableaux ↔ figures, 0 citation `PLACEHOLDER`, limites de pages, reproductibilité et auto-relecture Reviewer #2).
