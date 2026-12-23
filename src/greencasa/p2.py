
import argparse
import csv
import json

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import geometry_mask

from . import ai
from .config import SILVER
from .indicators import vegetation_stats
from .ingestion import latest_bronze
from .transform import compute_ndvi


def prepare_points(arr, ndvi_path, folder, seed=42):

    outputs = [folder / "controle.gpkg", folder / "echantillons.gpkg"]
    if any(path.exists() for path in outputs):
        raise FileExistsError("Couches de points déjà présentes. Les annotations sont conservées.")
    rng = np.random.default_rng(seed)
    records = []
    with rasterio.open(ndvi_path) as src:
        available = src.read_masks(1) > 0
        for row in arr.to_crs(src.crs).sort_values("osm_relation_id").itertuples():
            inside = geometry_mask([row.geometry], src.shape, src.transform, invert=True)
            indices = np.flatnonzero(inside & available)
            if len(indices) < 42:
                raise ValueError(f"Moins de 42 pixels valides pour {row.nom}.")
            chosen = rng.choice(indices, 42, replace=False)
            available.flat[chosen] = False
            xs, ys = rasterio.transform.xy(src.transform, *np.unravel_index(chosen, src.shape))
            for i, (x, y) in enumerate(zip(xs, ys)):
                records.append((row.nom, i < 2, x, y))
        for path, control in zip(outputs, [True, False]):
            names, xs, ys = zip(*[(n, x, y) for n, c, x, y in records if c == control])
            pts = gpd.GeoDataFrame({"nom": list(names)}, geometry=gpd.points_from_xy(xs, ys), crs=src.crs)
            pts["classe"] = None
            pts["classe"] = pts["classe"].astype("Int32")
            pts["source_ref"] = ""
            pts["date_ref"] = ""
            pts.to_file(path, layer=path.stem, driver="GPKG")
    return outputs


def sensitivity(arr, ndvi_path, dest):
    result = arr[["osm_relation_id", "nom"]].copy()
    for t in ai.SEUILS:
        result[f"veg_pct_{t:.1f}"] = 100 * vegetation_stats(arr, ndvi_path, seuil=t)
    result.to_csv(dest, index=False, encoding="utf-8-sig", float_format="%.4f")
    return result


def write_report(scores, dest):
    """JSON détaillé et tableau CSV utilisable dans le rapport."""
    dest.write_text(json.dumps(scores, indent=2), encoding="utf-8")
    with dest.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as out:
        table = csv.writer(out, delimiter=";")
        table.writerow(["methode_ou_seuil", "precision", "rappel", "f_mesure", "VN", "FP", "FN", "VP"])
        for name, result in scores.items():
            if name == "protocole":
                continue
            tn_fp, fn_tp = result["matrice_confusion"]
            table.writerow([name, result["precision"], result["rappel"], result["f_mesure"], *tn_fp, *fn_tp])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["ndvi", "sensibilite", "points", "calibrer", "entrainer"])
    action = parser.parse_args().action
    ndvi = SILVER / "ndvi.tif"
    controls = SILVER / "controle.gpkg"
    samples = SILVER / "echantillons.gpkg"
    if action in ("points", "sensibilite"):
        arr = gpd.read_file(SILVER / "silver.gpkg", layer="arrondissements")
        if action == "points":
            print(*prepare_points(arr, ndvi, SILVER), sep="\n")
        else:
            table = sensitivity(arr, ndvi, SILVER / "sensibilite.csv")
            print(table.round(2).to_string(index=False))
        return
    bronze = latest_bronze()
    if action == "ndvi":
        print("NDVI", compute_ndvi(bronze, ndvi))
        return
    if not ndvi.exists():
        raise FileNotFoundError("Relance le pipeline pour calculer le NDVI avant cette étape.")
    scores = ai.calibrate(bronze, controls, ndvi)
    dest = SILVER / "calibration.json"
    write_report(scores, dest)
    if action == "entrainer":
        model, scores = ai.train_and_evaluate(bronze, samples, ndvi, controls=controls)
        print("Classification", ai.predict_raster(model, bronze, ndvi))
        dest = SILVER / "comparaison_rf.json"
        write_report(scores, dest)
    print(dest, dest.read_text(encoding="utf-8"), sep="\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, FileExistsError, FileNotFoundError) as error:
        raise SystemExit(str(error)) from None
