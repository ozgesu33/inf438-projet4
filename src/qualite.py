from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from math import isfinite

import pandas as pd

from src import config, taxonomie
from src.lecture import COL_LIGNE

VIDES = {"", "na", "n/a", "nan", "null", "none", "-"}
SYMBOLES = re.compile(r"[,€$£%\s]|[^\x00-\x7F]")
COLS_REJETS = ["fichier", "table_cible", "numero_ligne", "regle", "colonne", "valeur", "motif",
               "facteur_taxonomie", "categorie_cause", "etape_pipeline"]


def _rejet(fichier, table, ligne, regle, colonne, valeur, motif) -> dict:
    f, c, e = taxonomie.classer(regle, colonne, str(valeur))
    return {"fichier": fichier, "table_cible": table, "numero_ligne": int(ligne), "regle": regle,
            "colonne": colonne, "valeur": str(valeur), "motif": motif,
            "facteur_taxonomie": f, "categorie_cause": c, "etape_pipeline": e}


def _vide(v) -> bool:
    return str(v).strip().lower() in VIDES


def _date(v: str):
    for fmt in config.FORMATS_DATE:
        try:
            return datetime.strptime(v.strip(), fmt)
        except ValueError:
            pass
    return None


def _convertir(v: str, typ: str):
    if typ == "str":
        return v.strip(), None
    if typ in ("date", "datetime"):
        d = _date(v)
        if d is None:
            return None, "DATE_FORMAT"
        return (d.date() if typ == "date" else d), None
    try:
        if typ == "int":
            x = Decimal(v.strip())
            if not x.is_finite() or not -(2**63) <= x < 2**63 or x != x.to_integral_value():
                return None, "TYPE"
            return int(x), None
        x = float(v.strip())
        return (x, None) if isfinite(x) else (None, "TYPE")
    except (InvalidOperation, ValueError):
        if typ == "int" and re.fullmatch(r"[A-Za-z]+\d+", v.strip()):
            return None, "TYPE"
        return None, ("TYPE_SYMBOLE" if SYMBOLES.search(v.strip()) else "TYPE")


def valider(df_brut: pd.DataFrame, table: str, fichier: str, jour: str,
            ref: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    sch = config.SCHEMAS[table]
    attendues = dict(sch["colonnes"])
    attendues.update({c: t for c, t in sch.get("colonnes_optionnelles", {}).items()
                      if c in df_brut.columns})
    rejets: list[dict] = []


    for num, brut in df_brut.attrs.get("mal_formees", []):
        rejets.append(_rejet(fichier, table, num, "LIGNE_MAL_FORMEE", "*", brut,
                             "Nombre de champs différent de l'en-tête"))


    manquantes = [c for c in sch["colonnes"] if c not in df_brut.columns]
    if manquantes:
        for _, r in df_brut.iterrows():
            rejets.append(_rejet(fichier, table, r[COL_LIGNE], "SCHEMA_COL_MANQUANTE",
                                 ",".join(manquantes), "", "Colonne(s) attendue(s) absente(s)"))
        return pd.DataFrame(columns=list(attendues)), pd.DataFrame(rejets, columns=COLS_REJETS)

    connues = set(ref.get(table, pd.DataFrame()).columns)
    supplementaires = [c for c in df_brut.columns if c not in attendues and c != COL_LIGNE]
    for c in supplementaires:
        attendues[c] = "str"
    nouvelles = [c for c in supplementaires if c not in connues]
    if nouvelles:
        print(f"[qualite] {fichier}: nouvelle(s) colonne(s) {nouvelles} -> évolution du schéma")

    ok_lignes, cles_vues = [], set()
    cle = sch["cle"]
    col_date = sch.get("colonne_date")
    deja: dict = {}
    if table == "ventes":
        v = ref.get("ventes", pd.DataFrame())
        if not v.empty:
            deja = dict(zip(v[cle[0]], pd.to_datetime(v[col_date]).dt.date))
        attendues_sortie = {**attendues, col_date: "date"}
    else:
        attendues_sortie = attendues
    for _, r in df_brut.iterrows():
        num, ligne, erreur = r[COL_LIGNE], {}, None
        for c in sch["obligatoires"]:
            if _vide(r[c]):
                erreur = ("OBLIGATOIRE", c, r[c], "Champ obligatoire vide")
                break
        if not erreur:
            for c, typ in attendues.items():
                if _vide(r[c]):
                    ligne[c] = None
                    continue
                val, code = _convertir(str(r[c]), typ)
                if code:
                    erreur = (code, c, r[c], f"Valeur non convertible en {typ}")
                    break
                ligne[c] = val
        if not erreur:
            if "quantite" in ligne and (ligne["quantite"] is None or ligne["quantite"] <= 0):
                erreur = ("DOMAINE", "quantite", r["quantite"], "La quantité doit être > 0")
            else:
                for cp in ("prix", "prix_unitaire"):
                    if cp in ligne and (ligne[cp] is None or ligne[cp] <= 0):
                        erreur = ("DOMAINE", cp, r[cp], "Le prix doit être > 0")
                        break
        if not erreur:
            k = tuple(ligne[c] for c in cle)
            if k in cles_vues:
                erreur = ("DOUBLON", ",".join(cle), "|".join(map(str, k)), "Clé déjà présente dans le fichier")
            cles_vues.add(k)
        if not erreur and table == "ventes":
            ligne[col_date] = ligne[sch["colonne_horodatage"]].date()
            k = ligne[cle[0]]
            if k in deja and deja[k] != ligne[col_date]:
                erreur = ("CLE_CONFLIT", cle[0], k,
                          f"Identifiant déjà utilisé par une vente du {deja[k]}")
        if not erreur and table == "ventes":
            for col, nom_ref, code in (("id_client", "clients", "FK_CLIENT"),
                                        ("id_produit", "produits", "FK_PRODUIT")):
                connus = set(ref.get(nom_ref, pd.DataFrame()).get(col, pd.Series(dtype=str)))
                if ligne[col] not in connus:
                    erreur = (code, col, ligne[col], f"{nom_ref[:-1].capitalize()} inconnu")
                    break
        if erreur:
            rejets.append(_rejet(fichier, table, num, *erreur))
        else:
            ok_lignes.append(ligne)

    ok = pd.DataFrame(ok_lignes, columns=list(attendues_sortie))
    for c, typ in attendues_sortie.items():
        if typ == "datetime":
            ok[c] = pd.to_datetime(ok[c])
        elif typ == "date":
            ok[c] = pd.to_datetime(ok[c]).dt.date
        elif typ == "int":
            ok[c] = ok[c].astype("Int64")
        elif typ == "float":
            ok[c] = ok[c].astype("float64")
        else:
            ok[c] = ok[c].astype("string")
    ok.attrs["nouvelles_colonnes"] = nouvelles
    return ok, pd.DataFrame(rejets, columns=COLS_REJETS)
