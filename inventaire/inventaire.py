from __future__ import annotations

import csv
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from datetime import datetime

import duckdb
import pandas as pd

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
from src.lecture import COL_LIGNE, lire_brut
LOTS = Path(os.environ.get("LOTS_DIR", RACINE / "lots"))
SORTIE = RACINE / "inventaire" / "sortie"


MOTIFS_DATE = [
    (r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?$", "AAAA-MM-JJ hh:mm[:ss]"),
    (r"^\d{4}-\d{2}-\d{2}$", "AAAA-MM-JJ"),
    (r"^\d{4}/\d{2}/\d{2}$", "AAAA/MM/JJ"),
    (r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}(:\d{2})?$", "JJ/MM/AAAA hh:mm[:ss]"),
    (r"^\d{2}/\d{2}/\d{4}$", "JJ/MM/AAAA (ou MM/JJ/AAAA)"),
    (r"^\d{2}-\d{2}-\d{4}$", "JJ-MM-AAAA"),
    (r"^\d{2}\.\d{2}\.\d{4}$", "JJ.MM.AAAA"),
    (r"^\d{8}$", "AAAAMMJJ"),
    (r"^\d{1,2} [A-Za-zéû]+\.? \d{4}$", "J mois AAAA (texte)"),
]
VIDES = {"", "na", "n/a", "nan", "null", "none", "-", "?"}


def lister_fichiers() -> list[Path]:
    exts = {".csv", ".xlsx", ".xls", ".json", ".jsonl", ".txt", ".tsv"}
    return sorted(p for p in LOTS.rglob("*") if p.is_file() and p.suffix.lower() in exts)


def detecter_separateur(chemin: Path) -> str:
    if chemin.suffix.lower() == ".tsv":
        return "\t"
    echantillon = chemin.read_text(encoding="utf-8-sig", errors="replace")[:5000]
    try:
        return csv.Sniffer().sniff(echantillon, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def types_duckdb(chemin: Path) -> dict[str, str]:
    con = duckdb.connect()
    suf = chemin.suffix.lower()
    p = str(chemin).replace("'", "''")
    if suf in {".csv", ".tsv", ".txt"}:
        src = f"read_csv_auto('{p}')"
    elif suf in {".json", ".jsonl"}:
        src = f"read_json_auto('{p}')"
    elif suf in {".xlsx", ".xls"}:

        try:
            con.execute("INSTALL excel; LOAD excel;")
            src = f"read_xlsx('{p}')"
        except Exception:
            df = pd.read_excel(chemin)
            con.register("tmp_xlsx", df)
            src = "tmp_xlsx"
    else:
        return {}
    try:
        rows = con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()
        if len(rows) == 1 and suf in {".csv", ".tsv", ".txt"}:
            raise ValueError("détection automatique en échec (une seule colonne)")
        return {r[0]: r[1] for r in rows}
    except Exception:

        sep = detecter_separateur(chemin).replace("'", "''")
        rows = con.execute(f"DESCRIBE SELECT * FROM read_csv('{p}', delim='{sep}', header=true, "
                           f"strict_mode=false, null_padding=true)").fetchall()
        return {r[0]: r[1] + " ⚠" for r in rows}


def motif_date(v) -> str | None:
    v = str(v).strip()
    for rx, lib in MOTIFS_DATE:
        if re.match(rx, v):
            return lib
    return None


FORMATS_STRPTIME = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d",
                    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
                    "%Y%m%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"]


def date_valide(v) -> bool:
    for f in FORMATS_STRPTIME:
        try:
            datetime.strptime(str(v).strip(), f)
            return True
        except ValueError:
            pass
    return False


def analyser(chemin: Path) -> dict:
    df = lire_brut(chemin).drop(columns=[COL_LIGNE])
    jour = chemin.relative_to(LOTS).parts[0]
    res = {
        "jour": jour,
        "fichier": chemin.name,
        "chemin": str(chemin.relative_to(LOTS)),
        "lignes": len(df),
        "colonnes": list(df.columns),
        "types_duckdb": types_duckdb(chemin),
        "manquants": {},
        "doublons_lignes": int(df.duplicated().sum()),
        "doublons_1re_colonne": int(df.iloc[:, 0].duplicated().sum()) if len(df.columns) else 0,
        "dates": {},
        "suspects": {},
        "mal_formees": [f"l.{n}: {t}" for n, t in df.attrs.get("mal_formees", [])][:10],
        "dates_invalides": {},
    }
    for c in df.columns:
        s = df[c].astype(str)
        res["manquants"][c] = int(s.str.strip().str.lower().isin(VIDES).sum())
        motifs = Counter(m for m in (motif_date(v) for v in s) if m)
        if motifs:
            inval = [v for v in s if motif_date(v) and not date_valide(v)]
            if inval:
                res["dates_invalides"][c] = inval[:10]
        if motifs and sum(motifs.values()) >= 0.5 * max(1, (~s.str.strip().str.lower().isin(VIDES)).sum()):
            res["dates"][c] = dict(motifs)

        num = pd.to_numeric(s.str.strip(), errors="coerce")
        non_vides = ~s.str.strip().str.lower().isin(VIDES)
        if non_vides.sum() and num[non_vides].notna().mean() >= 0.8:
            mauvais = s[non_vides & num.isna()].unique().tolist()
            if mauvais:
                res["suspects"][c] = mauvais[:10]
    return res


def ecrire_rapport(resultats: list[dict]) -> str:
    L = ["# Inventaire des lots (Étape B)\n"]
    L.append("## 1. Vue d'ensemble\n")
    L.append("| Jour | Fichier | Lignes | Colonnes | Doublons (ligne entière) | Doublons (1re colonne) |")
    L.append("|---|---|---|---|---|---|")
    for r in resultats:
        L.append(f"| {r['jour']} | {r['fichier']} | {r['lignes']} | {len(r['colonnes'])} | "
                 f"{r['doublons_lignes']} | {r['doublons_1re_colonne']} |")


    tous = Counter()
    for r in resultats:
        for c, m in r["dates"].items():
            tous.update(m)
    L.append("\n## 2. Formats de date (Q1)\n")
    L.append(f"**{len(tous)} format(s) différent(s)** : " + ", ".join(f"`{k}` ({v})" for k, v in tous.items()))
    L.append("\n| Jour | Fichier | Colonne | Formats |\n|---|---|---|---|")
    for r in resultats:
        for c, m in r["dates"].items():
            L.append(f"| {r['jour']} | {r['fichier']} | {c} | " + ", ".join(f"{k}: {v}" for k, v in m.items()) + " |")


    L.append("\n## 3. Types DuckDB par jour (Q2)\n")
    L.append("⚠ = la détection automatique de DuckDB a échoué sur ce fichier ; types obtenus en forçant "
             "le séparateur et en tolérant les lignes mal formées.\n")
    par_logique = defaultdict(dict)
    for r in resultats:
        logique = Path(r["fichier"]).stem.split("_")[0].lower()
        date_f = re.search(r"\d{4}-\d{2}-\d{2}", r["fichier"])
        etiquette = f"{r['jour']} ({date_f.group(0)[5:] if date_f else r['fichier']}"
        etiquette += ", corrigé)" if "corrig" in r["fichier"].lower() else ")"
        par_logique[logique][etiquette] = r
    for logique, jours in par_logique.items():
        cols = sorted({c for r in jours.values() for c in r["types_duckdb"]})
        js = sorted(jours)
        L.append(f"\n### `{logique}`\n")
        L.append("| Colonne | " + " | ".join(js) + " | Change ? |")
        L.append("|---|" + "---|" * len(js) + "---|")
        for c in cols:
            vals = [jours[j]["types_duckdb"].get(c, "—") for j in js]
            change = "**OUI**" if len({v.replace(" ⚠", "") for v in vals if v != "—"}) > 1 else ""
            L.append(f"| {c} | " + " | ".join(vals) + f" | {change} |")


    L.append("\n## 4. Changements de schéma (Q3)\n")
    for logique, jours in par_logique.items():
        js = sorted(jours)
        for a, b in zip(js, js[1:]):
            ca, cb = set(jours[a]["colonnes"]), set(jours[b]["colonnes"])
            if ca != cb:
                L.append(f"- `{logique}` {a} → {b} : ajoutées {sorted(cb - ca)}, supprimées {sorted(ca - cb)}")

    L.append("\n## 5. Valeurs manquantes et valeurs suspectes\n")
    for r in resultats:
        manq = {c: n for c, n in r["manquants"].items() if n}
        if r["dates_invalides"]:
            L.append(f"- **{r['chemin']}** — dates impossibles : {r['dates_invalides']}")
        if manq or r["suspects"] or r["mal_formees"]:
            L.append(f"- **{r['chemin']}** — manquants : {manq or '—'} ; suspects : {r['suspects'] or '—'}"
                     + (f" ; lignes mal formées : {r['mal_formees']}" if r["mal_formees"] else ""))
    return "\n".join(L) + "\n"


def main() -> None:
    fichiers = lister_fichiers()
    if not fichiers:
        sys.exit(f"Aucun fichier trouvé dans {LOTS}. Copiez-y jour_1 … jour_5.")
    resultats = [analyser(f) for f in fichiers]
    SORTIE.mkdir(parents=True, exist_ok=True)
    rapport = ecrire_rapport(resultats)
    (SORTIE / "inventaire.md").write_text(rapport, encoding="utf-8")
    print(rapport)


if __name__ == "__main__":
    main()
