from __future__ import annotations


CORRESPONDANCE: dict[str, tuple[str, str, str]] = {
    "TYPE":                 ("Data type handling", "Data types", "cleaning"),
    "TYPE_SYMBOLE":         ("Data type handling", "Misplaced symbols and characters", "cleaning"),
    "DATE_FORMAT":          ("Data representation", "Data types", "cleaning"),
    "OBLIGATOIRE":          ("Data cleaning", "Raw data problems", "cleaning"),
    "DOMAINE":              ("Data cleaning", "Raw data problems", "cleaning"),
    "DOUBLON":              ("Data cleaning", "Raw data problems", "ingestion"),
    "CLE_CONFLIT":          ("Complexity (Data sources)", "Raw data problems", "integration"),
    "FK_CLIENT":            ("Complexity (Data sources)", "Raw data problems", "integration"),
    "FK_PRODUIT":           ("Complexity (Data sources)", "Raw data problems", "integration"),
    "SCHEMA_COL_MANQUANTE": ("Metadata", "Data frame", "ingestion"),
    "LIGNE_MAL_FORMEE":     ("Data representation", "Raw data problems", "ingestion"),
}


def classer(regle: str, colonne: str = "", valeur: str = "") -> tuple[str, str, str]:
    if regle not in CORRESPONDANCE:
        raise KeyError(f"Règle sans classement dans la taxonomie : {regle}")
    return CORRESPONDANCE[regle]
