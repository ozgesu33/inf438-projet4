from __future__ import annotations

import csv
import json
from pathlib import Path

import pandas as pd

COL_LIGNE = "_ligne"


def detecter_separateur(chemin: Path) -> str:
    if chemin.suffix.lower() == ".tsv":
        return "\t"
    echantillon = chemin.read_text(encoding="utf-8-sig", errors="replace")[:5000]
    try:
        return csv.Sniffer().sniff(echantillon, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _en_texte(v) -> str:
    if v is None:
        return ""
    return str(v)


def _lire_json_lignes(chemin: Path, mal_formees: list) -> pd.DataFrame:
    enregistrements, nums = [], []
    texte = chemin.read_text(encoding="utf-8-sig", errors="replace")
    if texte.lstrip().startswith("["):
        objets = list(enumerate(json.loads(texte), start=1))
    else:
        objets = []
        for i, l in enumerate(texte.splitlines(), start=1):
            if not l.strip():
                continue
            try:
                o = json.loads(l)
                if not isinstance(o, dict):
                    raise ValueError("pas un objet")
                objets.append((i, o))
            except ValueError:
                mal_formees.append((i, l.strip()))
    for i, o in objets:
        enregistrements.append({k: _en_texte(v) for k, v in o.items()})
        nums.append(i)
    df = pd.DataFrame(enregistrements, dtype=str).fillna("")
    df.insert(0, COL_LIGNE, nums)
    return df


def lire_brut(chemin: Path) -> pd.DataFrame:
    chemin = Path(chemin)
    suf = chemin.suffix.lower()
    mal_formees: list[tuple[int, str]] = []

    if suf in {".xlsx", ".xls"}:
        df = pd.read_excel(chemin, dtype=str, keep_default_na=False)
    elif suf in {".json", ".jsonl"}:
        df = _lire_json_lignes(chemin, mal_formees)
    else:
        sep = detecter_separateur(chemin)
        with open(chemin, newline="", encoding="utf-8-sig", errors="replace") as f:
            lignes = list(csv.reader(f, delimiter=sep))
        entete, donnees = [c.strip() for c in lignes[0]], lignes[1:]
        bonnes, nums = [], []
        for i, l in enumerate(donnees, start=1):
            if not any(x.strip() for x in l):
                continue
            if len(l) == len(entete):
                bonnes.append(l)
                nums.append(i)
            else:
                mal_formees.append((i, sep.join(l)))
        df = pd.DataFrame(bonnes, columns=entete, dtype=str)
        df.insert(0, COL_LIGNE, nums)

    if COL_LIGNE not in df.columns:
        df.insert(0, COL_LIGNE, range(1, len(df) + 1))
    df.attrs["mal_formees"] = mal_formees
    df.attrs["fichier"] = chemin.name
    return df


def nb_lignes_lues(df: pd.DataFrame) -> int:
    return len(df) + len(df.attrs.get("mal_formees", []))
