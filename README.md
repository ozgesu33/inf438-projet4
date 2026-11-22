# INF438 — Projet 4 · Un pipeline de données fiable pour un lac de données

Équipe · Özgesu Oral (architecte), Resul Sanberk Kalko (analyste), Mert Özçelik (responsable qualité)

Le pipeline traite cinq lots de clients, de produits et de ventes. Il conserve les fichiers d’origine en zone bronze, valide les lignes et alimente les tables Delta de la zone argent. Les lignes rejetées restent consultables en quarantaine, avec leur règle et leur classification. La zone or regroupe le chiffre d’affaires par jour et par catégorie de produit. Le journal enregistre le résultat de chaque exécution.

## Installation sous Windows

Depuis la racine du dépôt, dans PowerShell avec Python 3.12 :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Sous macOS ou Linux, utiliser `./.venv/bin/python` à la place de `.\.venv\Scripts\python.exe`.

## Exécution et tests

```powershell
.\.venv\Scripts\python.exe run_all.py
.\.venv\Scripts\python.exe -m pytest -v
```

`run_all.py` reconstruit entièrement le lac à partir de `lots/` et affiche le bilan des cinq jours. Avec la configuration par défaut, il remplace le dossier de sortie `lac/`. Les tests construisent leur propre lac temporaire et vérifient les bilans journaliers, l’unicité des clés, les références des ventes, le chiffre d’affaires, l’idempotence et la cohérence du journal.

Le bilan attendu pour les cinq lots est de 460 lignes lues, 443 acceptées et 17 rejetées. Le workflow GitHub Actions exécute le scénario et les tests sous Windows à chaque push et pull request.

| Sortie | Contenu | Format |
| --- | --- | --- |
| `lac/bronze/jour=AAAA-MM-JJ/` | Fichiers sources par jour de réception | Format d’origine |
| `lac/argent/ventes`, `clients`, `produits` | Tables validées | Delta |
| `lac/or/ca_jour_categorie` | Chiffre d’affaires quotidien par catégorie | Parquet |
| `lac/quarantaine/rejets` | Lignes rejetées, règles et motifs | Delta |
| `lac/meta/journal_execution` | Statut et compteurs de chaque exécution | Delta |

## Inventaire, mesures et notebooks

```powershell
.\.venv\Scripts\python.exe inventaire/inventaire.py
.\.venv\Scripts\python.exe mesures/formats.py
```

Ouvrir le dépôt dans un éditeur compatible Jupyter et choisir le noyau Python de `.venv`.

- [02 · Scénario et démonstrations](notebooks/02_scenario_demo.ipynb) déroule les cinq jours et illustre la réexécution du jour 2 et le voyage dans le temps Delta.
- [03 · Comparaison avec l’article](notebooks/03_comparaison_article.ipynb) lit la quarantaine produite par `run_all.py`, compare les causes et les étapes à la Figure 8 et affiche les distributions.
