"""Etape 2 : controle qualite Bronze -> Silver (completude, coherence logique, validite).
Les lignes rejetees vont dans data/rejects/ avec la raison, jamais supprimees en silence."""
import json
import geopandas as gpd, pandas as pd, rasterio
import pandera.pandas as pa
from .config import (REJECTS, SILVER, EXPECTED_ARRONDISSEMENTS, EXPECTED_POP_TOTAL, SOURCES)

POP_SCHEMA = pa.DataFrameSchema({
    "arrondissement": pa.Column(str, unique=True),
    "population_2024": pa.Column(int, pa.Check.gt(0)),
    "menages_2024": pa.Column(int, pa.Check.gt(0)),
    "osm_relation_id": pa.Column(int, unique=True),
})


class QualityError(Exception):
    """Erreur bloquante : le pipeline s'arrete."""


def check_population(bronze):
    df = pd.read_csv(bronze / SOURCES["population_hcp"]["file"], encoding="utf-8-sig")
    POP_SCHEMA.validate(df)
    if len(df) != EXPECTED_ARRONDISSEMENTS:
        raise QualityError(f"{len(df)} arrondissements dans le CSV, {EXPECTED_ARRONDISSEMENTS} attendus")
    if df["population_2024"].sum() != EXPECTED_POP_TOTAL:
        raise QualityError(f"Total HCP = {df['population_2024'].sum()}, attendu {EXPECTED_POP_TOTAL}")
    return df


def check_limites(bronze, pop):
    g = gpd.read_file(bronze / SOURCES["limites_osm"]["file"])
    g = g[g.geom_type == "Polygon"].copy()            # retire les 7 points
    g["osm_relation_id"] = g["@id"].str.split("/").str[-1].astype(int)
    if len(g) != EXPECTED_ARRONDISSEMENTS:
        raise QualityError(f"{len(g)} limites, {EXPECTED_ARRONDISSEMENTS} attendues")
    manquants = set(pop["osm_relation_id"]) ^ set(g["osm_relation_id"])
    if manquants:
        raise QualityError(f"Identifiants OSM non appariés avec le HCP : {sorted(manquants)}")
    return g


def split_parcs(bronze):
    """Separe parcs exploitables et rejets (geometrie invalide, acces prive, hors polygone)."""
    p = gpd.read_file(bronze / SOURCES["parcs_osm"]["file"])
    p = p[p.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    p["raison_rejet"] = None
    p.loc[~p.is_valid, "raison_rejet"] = "geometrie invalide (reparee)"
    prive = p["access"].isin(["private", "no"]) if "access" in p else pd.Series(False, index=p.index)
    p.loc[prive, "raison_rejet"] = "acces prive ou interdit"
    return p


def run_quality(bronze) -> dict:
    REJECTS.mkdir(parents=True, exist_ok=True)
    SILVER.mkdir(parents=True, exist_ok=True)
    pop = check_population(bronze)
    limites = check_limites(bronze, pop)
    parcs = split_parcs(bronze)
    rejets = parcs[parcs["raison_rejet"].notna()]
    rejets.drop(columns="geometry").to_csv(REJECTS / "parcs_rejetes.csv", index=False)
    with rasterio.open(bronze / SOURCES["sentinel2_b04"]["file"]) as r4, \
         rasterio.open(bronze / SOURCES["sentinel2_b08"]["file"]) as r8:
        if (r4.width, r4.height) != (r8.width, r8.height) or r4.crs != r8.crs:
            raise QualityError("B04 et B08 n'ont pas la meme grille")
    rapport = {
        "arrondissements": len(limites), "population_totale": int(pop["population_2024"].sum()),
        "parcs_total": len(parcs), "parcs_invalides_repares": int((~parcs.is_valid).sum()),
        "parcs_prives_exclus": int((parcs["raison_rejet"] == "acces prive ou interdit").sum()),
        "raster_pixels": [r4.width, r4.height], "raster_crs": str(r4.crs),
    }
    (SILVER / "quality_report.json").write_text(json.dumps(rapport, indent=2), encoding="utf-8")
    return rapport
