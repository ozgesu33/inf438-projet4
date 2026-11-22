import duckdb
import pandas as pd
import pytest

from deltalake import DeltaTable

from run_all import run_all
from src import config
from src.pipeline import executer_jour, lire_delta, lire_or


@pytest.fixture(scope="session")
def lac_isole(tmp_path_factory):
    lac = tmp_path_factory.mktemp("projet4") / "lac"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "LAC", lac)
        patch.setattr(config, "BRONZE", lac / "bronze")
        patch.setattr(config, "ARGENT", {nom: lac / "argent" / nom for nom in config.ARGENT})
        patch.setattr(config, "REJETS", lac / "quarantaine" / "rejets")
        patch.setattr(config, "OR_CA", lac / "or" / "ca_jour_categorie")
        patch.setattr(config, "JOURNAL", lac / "meta" / "journal_execution")
        run_all(verbose=False)
        yield lac


@pytest.fixture
def requetes(lac_isole):
    with duckdb.connect() as connexion:
        for nom, chemin in config.ARGENT.items():
            connexion.register(nom, lire_delta(chemin))
        connexion.register("or_ca", lire_or())
        connexion.register("rejets", lire_delta(config.REJETS))
        connexion.register("journal", lire_delta(config.JOURNAL))
        connexion.execute("""
            CREATE VIEW dernier_journal AS
            SELECT * FROM journal
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY jour_traite ORDER BY debut DESC, fin DESC, id_run DESC
            ) = 1
        """)
        yield connexion


def test_bilan_des_lignes_par_jour(requetes):
    jours = requetes.execute("SELECT jour_traite FROM dernier_journal").fetchall()
    assert {jour for (jour,) in jours} == set(config.JOURS)
    anomalies = requetes.execute("""
        SELECT jour_traite, lignes_lues, lignes_acceptees, lignes_rejetees
        FROM dernier_journal
        WHERE statut IS DISTINCT FROM CASE WHEN lignes_rejetees = 0 THEN 'OK' ELSE 'OK_AVEC_REJETS' END
           OR lignes_lues IS DISTINCT FROM lignes_acceptees + lignes_rejetees
    """).fetchall()
    assert anomalies == []


def test_absence_de_doublons_dans_argent(requetes):
    for table, schema in config.SCHEMAS.items():
        cles = ", ".join(schema["cle"])
        doublons = requetes.execute(f"""
            SELECT {cles}, COUNT(*)
            FROM {table}
            GROUP BY {cles}
            HAVING COUNT(*) > 1
        """).fetchall()
        assert doublons == [], table


def test_integrite_referentielle_des_ventes(requetes):
    ventes_orphelines = requetes.execute("""
        SELECT v.id_vente, v.id_client, v.id_produit
        FROM ventes v
        LEFT JOIN clients c ON c.id_client = v.id_client
        LEFT JOIN produits p ON p.id_produit = v.id_produit
        WHERE c.id_client IS NULL OR p.id_produit IS NULL
    """).fetchall()
    assert ventes_orphelines == []


def test_or_identique_au_recalcul_complet(requetes):
    ecarts = requetes.execute("""
        WITH attendu AS (
            SELECT CAST(v.date_vente AS VARCHAR) AS jour, p.categorie,
                   ROUND(SUM(v.quantite * v.prix_unitaire), 2) AS chiffre_affaires,
                   COUNT(*) AS nb_ventes
            FROM ventes v
            JOIN produits p ON p.id_produit = v.id_produit
            GROUP BY v.date_vente, p.categorie
        ), observe AS (
            SELECT jour, categorie, chiffre_affaires, nb_ventes FROM or_ca
        )
        (SELECT * FROM attendu EXCEPT ALL SELECT * FROM observe)
        UNION ALL
        (SELECT * FROM observe EXCEPT ALL SELECT * FROM attendu)
    """).fetchall()
    assert ecarts == []


def test_reexecution_du_jour_2_idempotente(lac_isole):
    argent_avant = {nom: lire_delta(chemin) for nom, chemin in config.ARGENT.items()}
    versions_avant = {nom: DeltaTable(str(chemin)).version() for nom, chemin in config.ARGENT.items()}
    or_avant = lire_or()

    executer_jour("2026-03-03")

    for nom, chemin in config.ARGENT.items():
        cles = config.SCHEMAS[nom]["cle"]
        pd.testing.assert_frame_equal(
            argent_avant[nom].sort_values(cles).reset_index(drop=True),
            lire_delta(chemin).sort_values(cles).reset_index(drop=True),
        )
        assert DeltaTable(str(chemin)).version() == versions_avant[nom], nom
    pd.testing.assert_frame_equal(or_avant, lire_or())


def test_journal_coherent_avec_quarantaine_et_argent(requetes):
    ecarts_rejets = requetes.execute("""
        WITH comptage AS (
            SELECT jour_traite, id_run, COUNT(*) AS total
            FROM rejets
            GROUP BY jour_traite, id_run
        )
        SELECT COALESCE(j.jour_traite, r.jour_traite), j.id_run, r.id_run,
               j.lignes_rejetees, r.total
        FROM dernier_journal j
        FULL JOIN comptage r USING (jour_traite, id_run)
        WHERE j.id_run IS NULL OR j.lignes_rejetees <> COALESCE(r.total, 0)
    """).fetchall()
    assert ecarts_rejets == []

    ecarts_argent = requetes.execute("""
        WITH argent AS (
            SELECT _jour_reception AS jour_traite FROM ventes
            UNION ALL SELECT _jour_reception FROM clients
            UNION ALL SELECT _jour_reception FROM produits
        )
        SELECT a.jour_traite, COUNT(*), j.lignes_acceptees
        FROM argent a
        LEFT JOIN dernier_journal j USING (jour_traite)
        GROUP BY a.jour_traite, j.lignes_acceptees
        HAVING j.lignes_acceptees IS NULL OR COUNT(*) > j.lignes_acceptees
    """).fetchall()
    assert ecarts_argent == []
