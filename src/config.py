from __future__ import annotations

import os
from pathlib import Path

RACINE = Path(os.environ.get("PROJET4_RACINE", Path(__file__).resolve().parents[1]))
LOTS = Path(os.environ.get("LOTS_DIR", RACINE / "lots"))
LAC = Path(os.environ.get("LAC_DIR", RACINE / "lac"))


BRONZE = LAC / "bronze"
ARGENT = {
    "ventes": LAC / "argent" / "ventes",
    "clients": LAC / "argent" / "clients",
    "produits": LAC / "argent" / "produits",
}
REJETS = LAC / "quarantaine" / "rejets"
OR_CA = LAC / "or" / "ca_jour_categorie"
JOURNAL = LAC / "meta" / "journal_execution"


def dossier_bronze(jour: str) -> Path:
    return BRONZE / f"jour={jour}"


JOURS: dict[str, str] = {
    "2026-03-02": "jour_1",
    "2026-03-03": "jour_2",
    "2026-03-04": "jour_3",
    "2026-03-05": "jour_4",
    "2026-03-06": "jour_5",
}


ORDRE_TABLES = ["produits", "clients", "ventes"]

PREFIXES = {"produits": ("produits",), "clients": ("clients",), "ventes": ("ventes",)}

SCHEMAS: dict[str, dict] = {
    "produits": {
        "cle": ["id_produit"],
        "colonnes": {"id_produit": "int", "nom": "str", "categorie": "str", "prix": "float"},
        "obligatoires": ["id_produit", "nom", "categorie", "prix"],
    },
    "clients": {
        "cle": ["id_client"],
        "colonnes": {"id_client": "int", "nom": "str", "ville": "str", "pays": "str"},
        "obligatoires": ["id_client", "nom"],
    },
    "ventes": {
        "cle": ["id_vente"],
        "colonnes": {"id_vente": "int", "horodatage": "datetime", "id_client": "int",
                     "id_produit": "int", "quantite": "int", "prix_unitaire": "float"},
        "obligatoires": ["id_vente", "horodatage", "id_client", "id_produit", "quantite",
                         "prix_unitaire"],
        "colonne_horodatage": "horodatage",
        "colonne_date": "date_vente",
    },
}

FORMATS_DATE = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
                "%Y-%m-%d", "%d/%m/%Y"]
