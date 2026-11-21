from __future__ import annotations

import hashlib
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds
from deltalake import DeltaTable, write_deltalake

from src import config, journal, qualite
from src.lecture import lire_brut, nb_lignes_lues

COLS_TECH = ["_jour_reception", "_fichier_source"]


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def copier_bronze(jour: str) -> list[Path]:
    source = config.LOTS / config.JOURS[jour]
    cible = config.dossier_bronze(jour)
    cible.mkdir(parents=True, exist_ok=True)
    copies = []
    for f in sorted(p for p in source.rglob("*") if p.is_file()):
        dest = cible / f.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or _sha256(dest) != _sha256(f):
            shutil.copy2(f, dest)
        assert _sha256(dest) == _sha256(f), f"copie bronze altérée : {f}"
        copies.append(dest)
    return copies


def table_du_fichier(p: Path) -> str | None:
    nom = p.name.lower()
    for table, prefixes in config.PREFIXES.items():
        if nom.startswith(prefixes):
            return table
    return None


def existe(chemin: Path) -> bool:
    return (Path(chemin) / "_delta_log").exists()


def lire_delta(chemin: Path, version: int | None = None) -> pd.DataFrame:
    if not existe(chemin):
        return pd.DataFrame()
    return DeltaTable(str(chemin), version=version).to_pandas()


def upsert(chemin: Path, df: pd.DataFrame, cles: list[str]) -> None:
    if df.empty:
        return
    if not existe(chemin):
        write_deltalake(str(chemin), df, mode="append")
        return
    dt = DeltaTable(str(chemin))
    cibles = {f.name for f in dt.schema().fields}
    metier = [c for c in df.columns if c not in cles and c not in COLS_TECH]
    if any(c not in cibles for c in metier):
        change = "true"
    else:
        change = " OR ".join(f"(s.{c} IS DISTINCT FROM t.{c})" for c in metier) or "false"
    pred = " AND ".join(f"t.{c} = s.{c}" for c in cles)
    (dt.merge(df, predicate=pred, source_alias="s", target_alias="t", merge_schema=True)
       .when_matched_update_all(predicate=f"s._jour_reception >= t._jour_reception AND ({change})")
       .when_not_matched_insert_all()
       .execute())


def lignes_modifiees(chemin: Path, df: pd.DataFrame, cles: list[str]) -> pd.DataFrame:
    actuel = lire_delta(chemin)
    if actuel.empty:
        return df
    metier = [c for c in df.columns if c not in COLS_TECH]
    communs = [c for c in metier if c in actuel.columns]
    m = df[metier].merge(actuel[communs], on=cles, how="left", suffixes=("", "__a"), indicator=True)
    diff = m["_merge"] == "left_only"
    for c in communs:
        if c in cles:
            continue
        diff |= ~((m[c] == m[f"{c}__a"]) | (m[c].isna() & m[f"{c}__a"].isna()))
    return df[diff.values]


def remplacer_rejets(jour: str, rejets: pd.DataFrame) -> None:
    if existe(config.REJETS):
        DeltaTable(str(config.REJETS)).delete(f"jour_traite = '{jour}'")
    if not rejets.empty:
        write_deltalake(str(config.REJETS), rejets, mode="append", schema_mode="merge")


def calculer_ca(ventes: pd.DataFrame, produits: pd.DataFrame) -> pd.DataFrame:
    col_date = config.SCHEMAS["ventes"]["colonne_date"]
    vide = pd.DataFrame(columns=["jour", "categorie", "chiffre_affaires", "nb_ventes"])
    if ventes.empty or produits.empty:
        return vide
    m = ventes.merge(produits[["id_produit", "categorie"]], on="id_produit", how="inner")
    m["montant"] = m["quantite"].astype(float) * m["prix_unitaire"].astype(float)
    m["jour"] = pd.to_datetime(m[col_date]).dt.strftime("%Y-%m-%d")
    ca = (m.groupby(["jour", "categorie"], as_index=False)
            .agg(chiffre_affaires=("montant", "sum"), nb_ventes=("montant", "size")))
    ca["chiffre_affaires"] = ca["chiffre_affaires"].round(2)
    ca["nb_ventes"] = ca["nb_ventes"].astype("int64")
    return ca.sort_values(["jour", "categorie"]).reset_index(drop=True)


def maj_or(jours_impactes: set[str]) -> None:
    if not jours_impactes:
        return
    ca = calculer_ca(lire_delta(config.ARGENT["ventes"]), lire_delta(config.ARGENT["produits"]))
    ca = ca[ca["jour"].isin(jours_impactes)]
    config.OR_CA.mkdir(parents=True, exist_ok=True)

    for j in jours_impactes:
        part = config.OR_CA / f"jour={j}"
        if part.exists() and j not in set(ca["jour"]):
            shutil.rmtree(part)
    if not ca.empty:
        ds.write_dataset(pa.Table.from_pandas(ca, preserve_index=False), str(config.OR_CA),
                         format="parquet", partitioning=["jour"], partitioning_flavor="hive",
                         existing_data_behavior="delete_matching",
                         basename_template="part-{i}.parquet")


def lire_or() -> pd.DataFrame:
    if not config.OR_CA.exists() or not any(config.OR_CA.rglob("*.parquet")):
        return pd.DataFrame(columns=["jour", "categorie", "chiffre_affaires", "nb_ventes"])
    df = ds.dataset(str(config.OR_CA), format="parquet", partitioning="hive").to_table().to_pandas()
    df["jour"] = df["jour"].astype(str)
    return df[["jour", "categorie", "chiffre_affaires", "nb_ventes"]].sort_values(
        ["jour", "categorie"]).reset_index(drop=True)


def executer_jour(jour: str) -> dict:
    id_run = f"{jour}_{uuid.uuid4().hex[:8]}"
    debut = datetime.now(timezone.utc)
    lues = acceptees = rejetees = 0
    statut = "ECHEC"
    evolutions: list[str] = []
    try:
        fichiers = copier_bronze(jour)
        par_table: dict[str, list[Path]] = {t: [] for t in config.ORDRE_TABLES}
        for f in fichiers:
            t = table_du_fichier(f)
            if t:
                par_table[t].append(f)

        tous_rejets = []
        jours_impactes: set[str] = set()
        for table in config.ORDRE_TABLES:
            for f in par_table[table]:
                brut = lire_brut(f)
                lues += nb_lignes_lues(brut)
                ref = {t: lire_delta(config.ARGENT[t]) for t in config.ARGENT}
                ok, rej = qualite.valider(brut, table, f.name, jour, ref)
                acceptees += len(ok)
                rejetees += len(rej)
                if not rej.empty:
                    rej = rej.assign(id_run=id_run, jour_traite=jour)
                    tous_rejets.append(rej)
                for c in ok.attrs.get("nouvelles_colonnes", []):
                    evolutions.append(f"{f.name}:+{c}")
                if not ok.empty:
                    cles = config.SCHEMAS[table]["cle"]
                    modif = lignes_modifiees(config.ARGENT[table], ok, cles)
                    ok = ok.assign(_jour_reception=jour, _fichier_source=f.name)
                    upsert(config.ARGENT[table], ok, cles)
                    if table == "ventes":
                        jours_impactes |= set(pd.to_datetime(
                            modif[config.SCHEMAS["ventes"]["colonne_date"]]).dt.strftime("%Y-%m-%d"))
                    if table == "produits":
                        jours_impactes |= _jours_des_produits(set(modif["id_produit"]))

        remplacer_rejets(jour, pd.concat(tous_rejets, ignore_index=True) if tous_rejets
                         else pd.DataFrame())
        maj_or(jours_impactes)
        statut = "OK_AVEC_REJETS" if rejetees else "OK"
    finally:
        journal.ecrire_journal(id_run, jour, debut, datetime.now(timezone.utc), statut,
                               lues, acceptees, rejetees, ";".join(evolutions))
    return {"id_run": id_run, "jour": jour, "lues": lues, "acceptees": acceptees,
            "rejetees": rejetees, "statut": statut}


def _jours_des_produits(ids: set[str]) -> set[str]:
    v = lire_delta(config.ARGENT["ventes"])
    if v.empty:
        return set()
    col = config.SCHEMAS["ventes"]["colonne_date"]
    return set(pd.to_datetime(v.loc[v["id_produit"].isin(ids), col]).dt.strftime("%Y-%m-%d"))
