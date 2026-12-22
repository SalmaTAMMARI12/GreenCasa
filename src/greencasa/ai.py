"""Classification de la vegetation par Random Forest, comparee au simple seuil NDVI.
Echantillons : un GeoPackage de points dessines dans QGIS avec une colonne `classe` (1 = vegetation, 0 = autre)."""
import numpy as np, geopandas as gpd, rasterio
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import train_test_split
from .config import SILVER, SOURCES, NDVI_THRESHOLD


def _features(bronze, ndvi_path):
    with rasterio.open(bronze / SOURCES["sentinel2_b04"]["file"]) as r4, \
         rasterio.open(bronze / SOURCES["sentinel2_b08"]["file"]) as r8, rasterio.open(ndvi_path) as rn:
        return np.stack([r4.read(1), r8.read(1), rn.read(1)], axis=-1).astype("float32"), r4.profile


def train_and_evaluate(bronze, samples_gpkg, ndvi_path=None, seed=42):
    ndvi_path = ndvi_path or SILVER / "ndvi.tif"
    X, profile = _features(bronze, ndvi_path)
    pts = gpd.read_file(samples_gpkg).to_crs(profile["crs"])
    inv = ~profile["transform"]
    cols, rows = zip(*[inv * (p.x, p.y) for p in pts.geometry])
    rows, cols = np.array(rows).astype(int), np.array(cols).astype(int)
    ok = (rows >= 0) & (rows < X.shape[0]) & (cols >= 0) & (cols < X.shape[1])
    feats, y = X[rows[ok], cols[ok]], pts["classe"].to_numpy()[ok]
    Xtr, Xte, ytr, yte = train_test_split(feats, y, test_size=0.3, stratify=y, random_state=seed)
    rf = RandomForestClassifier(n_estimators=200, random_state=seed, n_jobs=-1).fit(Xtr, ytr)
    pred_rf, pred_seuil = rf.predict(Xte), (Xte[:, 2] > NDVI_THRESHOLD).astype(int)
    rapport = {}
    for nom, pred in (("random_forest", pred_rf), ("seuil_ndvi", pred_seuil)):
        p, r, f, _ = precision_recall_fscore_support(yte, pred, average="binary", zero_division=0)
        rapport[nom] = {"precision": round(p, 3), "rappel": round(r, 3), "f_mesure": round(f, 3),
                        "matrice_confusion": confusion_matrix(yte, pred).tolist()}
    return rf, rapport


def predict_raster(rf, bronze, ndvi_path=None, dest=None):
    ndvi_path = ndvi_path or SILVER / "ndvi.tif"
    dest = dest or SILVER / "vegetation_rf.tif"
    X, profile = _features(bronze, ndvi_path)
    h, w, n = X.shape
    pred = rf.predict(X.reshape(-1, n)).reshape(h, w).astype("uint8")
    profile.update(dtype="uint8", count=1, nodata=None, compress="deflate")
    with rasterio.open(dest, "w", **profile) as out:
        out.write(pred, 1)
    return dest
