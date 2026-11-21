import gc
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

import pandas as pd
from deltalake import DeltaTable, write_deltalake

from src import config
from src.pipeline import lire_delta

REPETITIONS = 5
TAILLES = [None, 1_000_000]
COLONNES_REQUETE = ["date_vente", "quantite", "prix_unitaire"]
SORTIE = RACINE / "mesures" / "sortie"


def taille_mo(chemin: Path) -> float:
    if chemin.is_dir():
        octets = sum(f.stat().st_size for f in chemin.rglob("*") if f.is_file())
    else:
        octets = chemin.stat().st_size
    return octets / 1_048_576


def preparer(n: int | None) -> pd.DataFrame:
    v = lire_delta(config.ARGENT["ventes"])
    v = v[["id_vente", "horodatage", "date_vente", "id_client", "id_produit", "quantite",
           "prix_unitaire"]].copy()
    v["date_vente"] = pd.to_datetime(v["date_vente"])
    if n is None:
        return v.reset_index(drop=True)
    r = v.sample(n=n, replace=True, random_state=42).reset_index(drop=True)
    r["id_vente"] = range(1, n + 1)
    return r


FORMATS = {
    "CSV": {
        "fichier": "ventes.csv",
        "ecrire": lambda df, p: df.to_csv(p, index=False),
        "lire": lambda p: pd.read_csv(p, parse_dates=["horodatage", "date_vente"]),
        "requete": lambda p: pd.read_csv(p, usecols=COLONNES_REQUETE),
    },
    "JSON Lines": {
        "fichier": "ventes.json",
        "ecrire": lambda df, p: df.to_json(p, orient="records", lines=True, date_format="iso"),
        "lire": lambda p: pd.read_json(p, lines=True),
        "requete": lambda p: pd.read_json(p, lines=True)[COLONNES_REQUETE],
    },
    "Parquet": {
        "fichier": "ventes.parquet",
        "ecrire": lambda df, p: df.to_parquet(p, index=False),
        "lire": lambda p: pd.read_parquet(p),
        "requete": lambda p: pd.read_parquet(p, columns=COLONNES_REQUETE),
    },
    "Delta": {
        "fichier": "ventes_delta",
        "ecrire": lambda df, p: write_deltalake(str(p), df, mode="overwrite"),
        "lire": lambda p: DeltaTable(str(p)).to_pandas(),
        "requete": lambda p: DeltaTable(str(p)).to_pandas(columns=COLONNES_REQUETE),
    },
}


def chrono(fonction) -> float:
    gc.collect()
    t0 = time.perf_counter()
    fonction()
    return time.perf_counter() - t0


def mesurer(df: pd.DataFrame, dossier: Path) -> list[dict]:
    lignes = []
    for nom, f in FORMATS.items():
        chemin = dossier / f["fichier"]
        ecritures, lectures, requetes = [], [], []
        for _ in range(REPETITIONS):
            if chemin.exists():
                shutil.rmtree(chemin) if chemin.is_dir() else os.remove(chemin)
            ecritures.append(chrono(lambda: f["ecrire"](df, chemin)))
            lectures.append(chrono(lambda: f["lire"](chemin)))
            requetes.append(chrono(lambda: f["requete"](chemin)))
        lignes.append({
            "format": nom,
            "lignes": len(df),
            "taille_mo": round(taille_mo(chemin), 3),
            "ecriture_s": round(statistics.median(ecritures), 4),
            "lecture_s": round(statistics.median(lectures), 4),
            "lecture_3_colonnes_s": round(statistics.median(requetes), 4),
        })
    return lignes


def main() -> None:
    if not (config.ARGENT["ventes"] / "_delta_log").exists():
        sys.exit("Lancer d'abord : python run_all.py")
    resultats = []
    with tempfile.TemporaryDirectory() as tmp:
        for n in TAILLES:
            df = preparer(n)
            print(f"Mesure sur {len(df):,} lignes ...")
            resultats += mesurer(df, Path(tmp))
    res = pd.DataFrame(resultats)
    for n, groupe in res.groupby("lignes", sort=False):
        csv = groupe[groupe["format"] == "CSV"].iloc[0]
        res.loc[groupe.index, "taille_vs_csv"] = (groupe["taille_mo"] / csv["taille_mo"]).round(2)
        res.loc[groupe.index, "lecture_vs_csv"] = (groupe["lecture_s"] / csv["lecture_s"]).round(2)
    SORTIE.mkdir(parents=True, exist_ok=True)
    res.to_csv(SORTIE / "formats.csv", index=False)
    print(res.to_string(index=False))


if __name__ == "__main__":
    main()
