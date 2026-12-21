# Templates LaTeX — Conférences ML/IA

Ce dossier regroupe les 6 templates LaTeX officiels prêts à copier pour rédiger et formater le papier **NimzoLM**.

---

## Templates disponibles

| Conférence | Dossier | Fichier `.tex` d'entrée | Bascule anonymisation (double-blind) |
| :--- | :--- | :--- | :--- |
| **NeurIPS 2025** | `neurips2025/` | `main.tex` | Option par défaut de `neurips.sty` (`[final]` pour camera-ready) |
| **ICLR 2026** | `iclr2026/` | `iclr2026_conference.tex` | Par défaut anonyme (`\iclrfinalcopy` pour camera-ready) |
| **ICML 2026** | `icml2026/` | `example_paper.tex` | `\usepackage{icml2026}` (`[accepted]` pour camera-ready) |
| **COLM 2025** | `colm2025/` | `colm2025_conference.tex` | `\usepackage[submission]{colm2025_conference}` (`[final]` pour camera-ready) |
| **ACL** | `acl/` | `acl_latex.tex` (ou `acl_lualatex.tex`) | `\usepackage[review]{acl}` (sans option pour camera-ready) |
| **AAAI 2026** | `aaai2026/` | `aaai2026-unified-template.tex` | Décommenter `\def\aaaianonymous{true}` en tête de fichier |

---

## Compilation rapide

- **En local (Windows / TeX Live + VS Code LaTeX Workshop)** : copier le dossier complet du template choisi, puis compiler dans ce dossier :

  ```powershell
  latexmk -pdf main.tex
  # ou manuellement si latexmk est absent :
  pdflatex main.tex; bibtex main; pdflatex main.tex; pdflatex main.tex
  ```

- **Sur Overleaf** : compresser le dossier complet du template en `.zip` → *New Project → Upload Project*.

---

## Règles strictes

- **Copier le dossier complet** (`.sty`, `.bst`, macros) et tester une compilation vierge avant de rédiger.
- **Ne jamais modifier les fichiers `.sty`** (risque de *desk reject*, particulièrement strict sur AAAI et ACL).
- Lors d'un changement de conférence, **ne jamais copier le préambule** d'un template vers un autre : migrer uniquement le corps des sections et le `.bib`.
