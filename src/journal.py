from __future__ import annotations

from datetime import datetime

import pandas as pd
from deltalake import write_deltalake

from src import config


def ecrire_journal(id_run: str, jour: str, debut: datetime, fin: datetime, statut: str,
                   lues: int, acceptees: int, rejetees: int,
                   evolutions_schema: str = "") -> None:
    ligne = pd.DataFrame([{
        "id_run": id_run, "jour_traite": jour, "debut": debut, "fin": fin, "statut": statut,
        "lignes_lues": int(lues), "lignes_acceptees": int(acceptees), "lignes_rejetees": int(rejetees),
        "evolutions_schema": evolutions_schema,
    }])
    write_deltalake(str(config.JOURNAL), ligne, mode="append")
