"""Etape 3 : transformation Bronze -> Silver (nettoyage, reprojection, NDVI, grille de population)."""
from pathlib import Path
import numpy as np, geopandas as gpd, pandas as pd, rasterio
from rasterio.windows import from_bounds
from shapely.geometry import Point
from shapely.validation import make_valid
from pathlib import Path
from .config import SILVER, CRS_METRIC, CRS_GEO, SOURCES, NDVI_THRESHOLD

NODATA = -9999.0


def build_arrondissements(bronze):
    pop = pd.read_csv(bronze / SOURCES["population_hcp"]["file"], encoding="utf-8-sig")
    g = gpd.read_file(bronze / SOURCES["limites_osm"]["file"])
    g = g[g.geom_type == "Polygon"].copy()
    g["osm_relation_id"] = g["@id"].str.split("/").str[-1].astype(int)
    g["geometry"] = g.geometry.map(make_valid)
    g = g[["osm_relation_id", "geometry"]].merge(pop, on="osm_relation_id", validate="1:1")
    g = g.rename(columns={"arrondissement": "nom"}).to_crs(CRS_METRIC)
    g["surface_m2"] = g.area
    return g


def build_parcs(bronze, arr):
    p = gpd.read_file(bronze / SOURCES["parcs_osm"]["file"])
    p = p[p.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    if "access" in p:
        p = p[~p["access"].isin(["private", "no"])]
    p["type_espace"] = p["leisure"].fillna(p["landuse"])
    p["geometry"] = p.geometry.map(make_valid)
    p = p[p.geom_type.isin(["Polygon", "MultiPolygon"])]   # make_valid peut produire des collections
    p = p.to_crs(CRS_METRIC)
    p = gpd.clip(p, arr.union_all())                         # garde ce qui est dans Casablanca
    p = p[["@id", "type_espace", "geometry"]].reset_index(drop=True)
    p["surface_m2"] = p.area
    return p


def compute_ndvi(bronze, dest=None):
    dest = Path(dest) if dest is not None else SILVER / "ndvi.tif"

    red_path = bronze / SOURCES["sentinel2_b04"]["file"]
    nir_path = bronze / SOURCES["sentinel2_b08"]["file"]

    with rasterio.open(red_path) as b04, rasterio.open(nir_path) as b08:
        if not b04.crs or b04.crs != b08.crs:
            raise ValueError("Projections absentes ou différentes.")

        if b04.shape != b08.shape or b04.transform != b08.transform:
            raise ValueError(
        "Les pixels de B04 et B08 ne sont pas alignés sur la même grille."
    )

        red = b04.read(1, masked=True).astype("float32").filled(np.nan)
        nir = b08.read(1, masked=True).astype("float32").filled(np.nan)

        profile = b04.profile.copy()

    total = nir + red

    valid = np.isfinite(total) & (total > 0)

    if not valid.any():
        raise ValueError("Aucun pixel valide pour calculer le NDVI.")

    ndvi = np.full(red.shape, NODATA, dtype="float32")

    np.divide(nir - red, total, out=ndvi, where=valid)

    profile.update(
        dtype="float32",
        count=1,
        nodata=NODATA,
        compress="deflate"
    )

    dest.parent.mkdir(parents=True, exist_ok=True)

    with rasterio.open(dest, "w", **profile) as output:
        output.write(ndvi, 1)

    return dest


def build_pop_grid(bronze, arr):
    """Pixels WorldPop (> 0) transformes en points avec leur population, limites a Casablanca."""
    minx, miny, maxx, maxy = arr.to_crs(CRS_GEO).total_bounds
    with rasterio.open(bronze / SOURCES["worldpop"]["file"]) as r:
        win = from_bounds(minx, miny, maxx, maxy, r.transform)
        data = r.read(1, window=win)
        tr = r.window_transform(win)
    rows, cols = np.where(data > 0)
    xs, ys = rasterio.transform.xy(tr, rows, cols)
    g = gpd.GeoDataFrame({"pop": data[rows, cols].astype(float)},
                         geometry=[Point(x, y) for x, y in zip(xs, ys)], crs=CRS_GEO).to_crs(CRS_METRIC)
    return gpd.sjoin(g, arr[["osm_relation_id", "geometry"]], predicate="within").drop(columns="index_right")


def run_transform(bronze):
    SILVER.mkdir(parents=True, exist_ok=True)
    arr = build_arrondissements(bronze)
    parcs = build_parcs(bronze, arr)
    grille = build_pop_grid(bronze, arr)
    arr.to_file(SILVER / "silver.gpkg", layer="arrondissements", driver="GPKG")
    parcs.to_file(SILVER / "silver.gpkg", layer="parcs", driver="GPKG")
    grille.to_file(SILVER / "silver.gpkg", layer="pop_grid", driver="GPKG")
    compute_ndvi(bronze)
    return {"arrondissements": len(arr), "parcs": len(parcs), "pop_grid": len(grille)}
