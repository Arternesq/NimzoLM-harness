# Checklist Pré-Soumission & Auto-Relecture « Reviewer #2 » — NimzoLM

Référence opérationnelle à dérouler avant toute mise en ligne arXiv ou soumission conférence (NeurIPS, ICLR, ICML, COLM, ACL, AAAI).

---

## 1. Checklist Universelle & Reproductibilité

### Claims, rigueur expérimentale & chiffres

- [ ] Chaque claim de l'Abstract et de l'Introduction correspond exactement aux résultats chiffrés des tableaux et figures (zéro sur-vente).
- [ ] Cohérence à 100 % des nombres entre le texte, les tableaux, les figures et les logs W&B / `drive/results/`.
- [ ] Comparaisons d'ablations réalisées à **iso-FLOPs / iso-tokens** (et iso-parties si pertinent), avec contrôle *pause tokens* pour isoler l'effet *extra compute* des tokens `<n>`.
- [ ] Incertitudes systématiquement rapportées : écart-type multi-seeds ou intervalles de confiance (ex. RD Glicko-2, IC binomial sur puzzles).
- [ ] Détails complets de reproductibilité (corps ou annexe) : splits train/val/test sans fuite de données, hyperparamètres, schedule LR, taille exacte du vocabulaire BPE, format `<m>/<n>`, masquage de perte.
- [ ] Budget de calcul documenté : GPU exact (modèle GPU et VRAM exacts), temps par run et coût compute total du projet.

### Citations, licences & conformité

- [ ] **Zéro citation `PLACEHOLDER`** et 100 % des entrées `.bib` vérifiées via `veille_papiers.py bibtex`, `literature-search-arxiv` ou `literature-search-openalex`.
- [ ] Licences et sources citées proprement : `GPL-3.0-or-later` (`python-chess`, `Stockfish`), licences des corpus (Lichess, GameKnot, YouTube, Arxiv, StackExchange) et versions exactes.
- [ ] Section **Limitations** honnête et dédiée (taille des modèles, absence de recherche arborescente en finale/zugzwang, bruit du Null Move Stockfish en positions calmes).
- [ ] **Anonymisation double-blind** vérifiée (auteurs, dépôts GitHub/HuggingFace, chemins locaux, auto-citations, métadonnées PDF).
- [ ] Exigence spécifique de la conférence cible intégrée :
  - **NeurIPS** : Paper Checklist (16 items) complétée après les références (hors limite de pages).
  - **ICLR** : déclaration d'usage des LLM si requis par l'appel.
  - **ICML** : *Broader Impact Statement*.
  - **ACL** : section *Limitations* obligatoire (hors limite de pages).

---

## 2. Grille d'Auto-Relecture « Reviewer #2 »

Avant soumission, évaluer le manuscrit sur les **4 critères standards** (Quality, Clarity, Significance, Originality) et préparer une réponse béton aux objections prévisibles sur NimzoLM :

| Objection prévisible de Reviewer #2 | Preuve / garde-fou attendu dans le papier |
| :--- | :--- |
| *« Le gain des tokens `<n>` vient juste du compute supplémentaire par coup (2× plus de tokens). »* | Contrôle **pause tokens** à iso-FLOPs / iso-tokens dans la grille 2×2 sur `105M`. |
| *« Le Null Move Stockfish (depth 4–7) est bruité en zugzwang ou positions calmes. »* | Quantification du bruit/taux de `<n>none`, discussion transparente dans *Limitations* et analyse d'erreurs. |
| *« Risque de data leakage entre le corpus Lichess et les puzzles/parties d'évaluation. »* | Vérification explicite de déduplication FEN / parties entre train et eval (puzzles, Elo, ChessQA/MATE). |
| *« Les modèles 14.5M–228M sont petits face aux LLMs généralistes. »* | Comparaison ciblée à taille/compute comparables (lignée Searchless Chess / MaiaChess) + lois d'échelle `1×4` + interprétabilité mécaniste (`TransformerLens`). |
| *« Un seul modèle pour jouer et commenter ne nuit-il pas au niveau de jeu ? »* | Tableau comparatif Stages `1 → 4` sur Elo Glicko-2, CPL, légalité des coups et métriques FNMR/NMR. |
