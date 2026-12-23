# NimzoLM-harness — Configuration Google Antigravity pour NimzoLM

Règles, skills et hooks déterministes conçus pour **Google Antigravity**, utilisés sur le projet [**NimzoLM**](https://github.com/Arternesq/NimzoLM). Versionné à part pour garder l'historique Git de NimzoLM dédié au code et à la recherche.

```bash
git clone https://github.com/Arternesq/NimzoLM-harness.git .agents
```

## Contenu

- **`rules/AGENTS.md`** (`always_on`) : directives d'architecture, pipeline et standards qualité (dépouillées de toute donnée personnelle).
- **`rules/USER.md.example`** : modèle à copier en `rules/USER.md` (gitignoré, chargé automatiquement en `always_on`) pour renseigner identité, niveau d'expertise, habitudes et matériel hôte.
- **`hooks.json` & `hooks/`** : `pre_command_guard.py` (blocage/confirmation commandes destructrices), `pre_edit_guard.py` (protection `.env`, `.dvc/config.local`, `LICENSE`, `.git/`, `.bin`, et confirmation sur `tokenizer.py`/`vocab.json`) et `post_edit_linter.py` (Ruff, Ruff Format, `ty`, Prettier, ESLint, HTMLHint, Stylelint, Markdownlint).
- **`skills/`** :

| Skill | Rôle | Script |
| :--- | :--- | :--- |
| **`dette-intellectuelle`** | Quiz niveaux 1–10, répétition espacée Leitner, invalidation SHA-256 | `gestion_quiz.py` |
| **`veille-technologique`** | Veille arXiv/OpenAlex/HF, *Future Work* et export BibTeX vérifié | `veille_papiers.py` |
| **`todolist-notion-priorites`** | Pilotage Notion en lecture seule avec scoring ROI ($V^{1.5}/T$) | `fetch_notion.py` |
| **`verification-commit`** | Quality gate pré-commit en lecture seule (Python, Rust, Web, DVC) | `check_quality_gate.py` |
| **`revue-evaluation-projet`** | Bilan stratégique périodique & chemin critique | — |
| **`redaction-papier-ml`** | Guide LaTeX ML/IA anti-hallucination BibTeX + templates | — |

## Installation & Prérequis

Cloner ce dépôt dans `.agents/` à la racine de `NimzoLM`, après avoir préparé l'environnement du projet parent :

- **`uv sync`** : les scripts Python s'appuient sur le `.venv` de NimzoLM (`pydantic`, `httpx`, `beautifulsoup4`, `python-dotenv`, `rich`).
- **`npm install`** : requis pour les linters Web et Markdown utilisés par `post_edit_linter.py` et `check_quality_gate.py`.
- **Hooks** : `hooks.json` est chargé automatiquement par Google Antigravity (`PreToolUse` / `PostToolUse`).

## Configuration (optionnelle)

1. **Profil local** : copier `rules/USER.md.example` en `rules/USER.md` (gitignoré, chargé automatiquement par Google Antigravity) pour renseigner prénom/nom, niveau, préférences et matériel hôte.
2. **Clés API** : copier `.env.example` en `.env` (gitignoré) :

- `NOTION_API_KEY` (intégration en **lecture seule**) : requis uniquement pour `fetch_notion.py` ; à transmettre hors Git en cas de travail collaboratif.
- `OPENALEX_EMAIL`, `OPENALEX_API_KEY` et `HF_TOKEN` (optionnels) : débits étendus pour `veille_papiers.py`.

## Réutilisation

Les constantes des hooks/skills et `rules/AGENTS.md` sont calibrés pour NimzoLM. Sur un autre poste, il suffit de personnaliser `rules/USER.md` ; sur un autre projet, forker ce dépôt puis adapter `rules/AGENTS.md` et les chemins/constantes ciblés (`hooks/`, `skills/`).

## Licences

Travaux originaux sous licence *source-available* **MITNC-1.0** (*MIT + NO CLAUDE License*, `LicenseRef-MITNC-1.0`, [`LICENSE`](LICENSE)). Notices et licences des composants tiers dans [`LICENSE-THIRD-PARTY.md`](LICENSE-THIRD-PARTY.md).
