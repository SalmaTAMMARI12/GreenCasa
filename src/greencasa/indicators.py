"""Etape 4 (version Python de reference) : indicateurs par arrondissement.
Le meme calcul existe en SQL (sql/03_analytics.sql) ; les deux resultats doivent concorder."""
import numpy as np, geopandas as gpd, rasterio
from rasterio.mask import mask
from .config import SILVER, GOLD, CRS_GEO, NDVI_THRESHOLD, PARK_MIN_AREA_M2, ACCESS_DISTANCE_M


def vegetation_stats(arr, ndvi_path=None, seuil=NDVI_THRESHOLD):
    """Part des pixels NDVI > seuil dans chaque arrondissement (pixels valides uniquement)."""
    ndvi_path = ndvi_path or SILVER / "ndvi.tif"
    fractions = []
    with rasterio.open(ndvi_path) as r:
        for geom in arr.to_crs(r.crs).geometry:
            vals = mask(r, [geom], crop=True, nodata=r.nodata)[0][0]
            valides = vals[vals != r.nodata]
            fractions.append(float((valides > seuil).mean()) if valides.size else np.nan)
    return np.array(fractions)


def compute_indicators(silver=SILVER, gold=GOLD):
    gold.mkdir(parents=True, exist_ok=True)
    arr = gpd.read_file(silver / "silver.gpkg", layer="arrondissements")
    parcs = gpd.read_file(silver / "silver.gpkg", layer="parcs")
    grille = gpd.read_file(silver / "silver.gpkg", layer="pop_grid")

    union_parcs = parcs.union_all()                          # evite de compter deux fois les chevauchements
    arr["parcs_m2"] = [g.intersection(union_parcs).area for g in arr.geometry]
    arr["parcs_m2_hab"] = arr["parcs_m2"] / arr["population_2024"]

    arr["veg_pct"] = vegetation_stats(arr) * 100
    arr["veg_m2_hab"] = arr["veg_pct"] / 100 * arr["surface_m2"] / arr["population_2024"]

    grands = parcs[parcs["surface_m2"] >= PARK_MIN_AREA_M2]
    zone = grands.buffer(ACCESS_DISTANCE_M, quad_segs=8).union_all()
    grille["proche"] = grille.geometry.intersects(zone)
    tot = grille.groupby("osm_relation_id")["pop"].sum()
    proche = grille[grille["proche"]].groupby("osm_relation_id")["pop"].sum()
    arr["acces_pct"] = (arr["osm_relation_id"].map(proche).fillna(0) / arr["osm_relation_id"].map(tot) * 100)

    def rang(s):   # rang percentile 0..1 (comme PERCENT_RANK en SQL) : robuste aux valeurs extremes
        return (s.rank(method="min") - 1) / (len(s) - 1)
    arr["score_priorite"] = (0.4 * (1 - arr["acces_pct"] / 100) + 0.3 * (1 - rang(arr["veg_m2_hab"]))
                             + 0.3 * (1 - rang(arr["parcs_m2_hab"]))).round(3)
    arr["habitants_sans_acces"] = (arr["population_2024"] * (1 - arr["acces_pct"] / 100)).round(0)
    arr = arr.sort_values("score_priorite", ascending=False)
    arr.to_file(gold / "gold.gpkg", layer="indicateurs", driver="GPKG")
    arr.to_crs(CRS_GEO).to_file(gold / "indicateurs.geojson", driver="GeoJSON")
    arr.drop(columns="geometry").to_csv(gold / "indicateurs.csv", index=False)
    return arr
