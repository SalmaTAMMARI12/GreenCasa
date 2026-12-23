import argparse
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import train_test_split

from .config import SILVER, SOURCES, NDVI_THRESHOLD, EXPECTED_ARRONDISSEMENTS

SEUILS = (0.2, 0.3, 0.4)
RF_NODATA = 255


def _features(bronze, ndvi_path):
    paths = [bronze / SOURCES[k]["file"] for k in ("sentinel2_b04", "sentinel2_b08")]
    bands = []
    for path in [*paths, ndvi_path]:
        with rasterio.open(path) as src:
            if not src.crs:
                raise ValueError(f"SCR absent pour {path}")
            grid = (src.shape, src.crs, src.transform)
            if not bands:
                reference, profile = grid, src.profile
            elif grid != reference:
                raise ValueError(f"Grille incompatible avec B04 pour {path}")
            bands.append(src.read(1, masked=True).astype("float32").filled(np.nan))
    return np.stack(bands, axis=-1), profile


def _samples(path, cube, profile):
    if Path(path).suffix.lower() == ".csv":
        table = pd.read_csv(path, sep=";", encoding="utf-8-sig")
        pts = gpd.GeoDataFrame(table, geometry=gpd.points_from_xy(table.longitude, table.latitude), crs=4326)
    else:
        pts = gpd.read_file(path)
    if "classe" not in pts or not pts.crs:
        raise ValueError(f"{path} doit contenir un SCR et un champ classe.")
    pts = pts.loc[pts.classe.notna()].to_crs(profile["crs"])
    if pts.empty:
        raise ValueError(f"Aucun point annoté dans {path}. Complète le champ classe.")
    if not pts.classe.isin([0, 1]).all():
        raise ValueError("classe doit valoir 0, 1 ou NULL.")
    if not (pts.geom_type.eq("Point") & pts.is_valid & ~pts.is_empty).all():
        raise ValueError("Chaque annotation doit être un point valide.")
    rows, cols = rasterio.transform.rowcol(profile["transform"], pts.geometry.x, pts.geometry.y)
    rows, cols = np.asarray(rows, dtype=int), np.asarray(cols, dtype=int)
    h, w = cube.shape[:2]
    if ((rows < 0) | (rows >= h) | (cols < 0) | (cols >= w)).any():
        raise ValueError("Point annoté hors de l’image.")
    pixels = rows * w + cols
    if len(np.unique(pixels)) != len(pts):
        raise ValueError("Plusieurs points annotés occupent le même pixel.")
    features = cube[rows, cols]
    if not np.isfinite(features).all():
        raise ValueError("Point annoté sur un pixel NoData.")
    return features, pts.classe.to_numpy(dtype=int), pixels


def _scores(y, pred):
    p, r, f, _ = precision_recall_fscore_support(y, pred, average="binary", zero_division=0)
    return {"precision": float(p), "rappel": float(r), "f_mesure": float(f),
            "matrice_confusion": confusion_matrix(y, pred, labels=[0, 1]).tolist()}


def calibrate(bronze, controls, ndvi_path=None):
    cube, profile = _features(bronze, ndvi_path or SILVER / "ndvi.tif")
    x, y, _ = _samples(controls, cube, profile)
    if len(y) < 20 or len(np.unique(y)) != 2:
        raise ValueError("Il faut au moins 20 contrôles annotés couvrant les deux classes.")
    return {str(t): _scores(y, (x[:, 2] > t).astype(int)) for t in SEUILS}


def _partage(y, pixels, largeur, seed):
    """Garder toutes les observations et regrouper les voisins à 3 pixels ou moins.

    Les quotas du test sont ceux du tirage stratifié à 30 %. Une composante
    de voisins reste intégralement dans un seul lot. Les pixels isolés complètent
    les quotas. Cette précaution locale ne simule pas un test dans une autre ville.
    """
    from scipy.spatial import cKDTree
    from scipy.sparse.csgraph import connected_components
    from scipy.sparse import coo_matrix

    ids = np.arange(len(y))
    train, test = train_test_split(ids, test_size=0.30, stratify=y, random_state=seed)
    xy = np.column_stack(np.divmod(pixels, largeur))
    liens = cKDTree(xy).query_pairs(3, output_type="ndarray")
    if not len(liens):
        return train, test
    graphe = coo_matrix((np.ones(len(liens)), (liens[:, 0], liens[:, 1])),
                        shape=(len(ids), len(ids)))
    _, groupes = connected_components(graphe, directed=False)
    taille = np.bincount(groupes)
    uniques = taille[groupes] == 1
    cible = np.bincount(y[test], minlength=2)
    rng = np.random.default_rng(seed)
    for _ in range(500):
        choix = (rng.random(len(taille)) < .30)[groupes] & ~uniques
        for classe in (0, 1):
            masque = y == classe
            manque = int(cible[classe] - (masque & choix).sum())
            libres = np.flatnonzero(masque & uniques)
            if not 0 <= manque <= len(libres):
                break
            choix[rng.choice(libres, manque, replace=False)] = True
        else:
            return ids[~choix], ids[choix]
    raise ValueError("Séparation spatiale 70/30 impossible avec ces groupes de voisins.")


def train_and_evaluate(bronze, samples_gpkg, ndvi_path=None, seed=42, *,
                       controls=None, spatial=False, otsu=None, export_csv=None):
    """Évaluer sur les mêmes pixels, sans sous-échantillonner la classe majoritaire."""
    cube, profile = _features(bronze, ndvi_path or SILVER / "ndvi.tif")
    feats, y, pixels = _samples(samples_gpkg, cube, profile)
    counts = np.bincount(y, minlength=2)
    if len(y) < 200 or counts.min() < 2:
        raise ValueError(
            f"Le guide vise 200 points équilibrés (100 par classe pour 200). "
            f"Mode pondéré : 200 annotations minimum et chaque classe dans les deux lots. "
            f"Autre = {counts[0]}, végétation = {counts[1]}.")
    if controls is not None:
        _, _, reserved = _samples(controls, cube, profile)
        if np.intersect1d(pixels, reserved).size:
            raise ValueError("Les pixels de contrôle doivent être distincts des échantillons IA.")
    ordre = np.argsort(pixels)
    feats, y, pixels = feats[ordre], y[ordre], pixels[ordre]
    if spatial:
        train, test = _partage(y, pixels, profile["width"], seed)
    else:
        train, test = train_test_split(np.arange(len(y)), test_size=.30,
                                       stratify=y, random_state=seed)
    Xtr, Xte, ytr, yte = feats[train], feats[test], y[train], y[test]
    ntr = np.bincount(ytr, minlength=2)
    nte = np.bincount(yte, minlength=2)
    if min(ntr.min(), nte.min()) == 0:
        raise ValueError("Il faut les deux classes dans les deux lots.")
    rf = RandomForestClassifier(n_estimators=200, class_weight="balanced",
                                random_state=seed, n_jobs=-1)
    rf.fit(Xtr, ytr)
    pred = {"random_forest": rf.predict(Xte),
            "seuil_ndvi": (Xte[:, 2] > np.float32(NDVI_THRESHOLD)).astype(int)}
    if spatial:
        pred["ndvi_030"] = (Xte[:, 2] > np.float32(.30)).astype(int)
        if otsu is not None:
            pred["otsu"] = (Xte[:, 2] > np.float32(otsu)).astype(int)
    rapport = {nom: _scores(yte, valeurs) for nom, valeurs in pred.items()}
    rapport["protocole"] = {
        "seuil": NDVI_THRESHOLD, "seed": seed, "train": len(train), "test": len(test),
        "variables": ["B04", "B08", "NDVI"], "classe_positive": 1,
        "effectifs_0_1": counts.tolist(), "train_0_1": ntr.tolist(), "test_0_1": nte.tolist(),
        "class_weight": "balanced", "poids_train_0_1": (len(train) / (2 * ntr)).tolist(),
        "n_estimators": rf.n_estimators, "distance_groupement_pixels": 3 if spatial else 0,
        "train_pixels": pixels[train].tolist(), "test_pixels": pixels[test].tolist(),
        "equilibre_initial": bool(counts[0] == counts[1]),
    }
    if export_csv is not None:
        data = pd.DataFrame(feats, columns=["B04", "B08", "NDVI"])
        data.insert(0, "pixel", pixels)
        data["classe"] = y
        data["lot"] = "train"
        data.loc[test, "lot"] = "test"
        for nom, valeurs in pred.items():
            if nom == "seuil_ndvi" and spatial and NDVI_THRESHOLD == 0.30:
                continue
            data["pred_" + nom] = pd.array([pd.NA] * len(y), dtype="Int64")
            data.loc[test, "pred_" + nom] = valeurs
        data.to_csv(export_csv, sep=";", decimal=",", index=False, encoding="utf-8-sig")
    return rf, rapport


def predict_raster(rf, bronze, ndvi_path=None, dest=None):
    dest = Path(dest) if dest is not None else SILVER / "vegetation_rf.tif"
    cube, profile = _features(bronze, ndvi_path or SILVER / "ndvi.tif")
    pred = np.full(cube.shape[:2], RF_NODATA, dtype="uint8")
    for start in range(0, len(cube), 128):
        block = cube[start:start + 128]
        valid = np.isfinite(block).all(axis=-1)
        if valid.any():
            target = pred[start:start + 128]
            target[valid] = rf.predict(block[valid])
    profile.update(dtype="uint8", count=1, nodata=RF_NODATA, compress="deflate")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(dest, "w", **profile) as out:
        out.write(pred, 1)
    return dest


def _points(src, silver):
    arr = gpd.read_file(silver / "silver.gpkg", layer="arrondissements").to_crs(src.crs)
    if len(arr) != EXPECTED_ARRONDISSEMENTS or not arr.osm_relation_id.is_unique:
        raise ValueError("Vérifie les limites des arrondissements.")
    rng = np.random.default_rng(42)
    libres = src.read_masks(1) > 0
    groupes = {}
    for nom in ("controle", "echantillons"):
        chemin = silver / (nom + ".gpkg")
        if chemin.exists():
            pts = gpd.read_file(chemin, layer=nom).to_crs(src.crs)
            if not {"classe", "nom"}.issubset(pts.columns) or not pts.classe.dropna().isin([0, 1]).all():
                raise ValueError(f"Vérifie nom et classe (0, 1 ou NULL) dans {chemin}.")
            if pts.empty or not pts.geom_type.eq("Point").all() or not pts.is_valid.all():
                raise ValueError(f"Géométries invalides dans {chemin}.")
            groupes[nom] = pts
    lignes = []
    for zone in arr.sort_values("osm_relation_id").itertuples():
        dedans = geometry_mask([zone.geometry], src.shape, src.transform, invert=True)
        indices = np.flatnonzero(libres & dedans)
        if indices.size < 42:
            raise ValueError(f"Pixels insuffisants dans {zone.nom}.")
        lot = rng.choice(indices, 42, replace=False)
        libres.flat[lot] = False
        for k, pixel in enumerate(lot):
            x, y = src.xy(*np.unravel_index(pixel, src.shape))
            lignes.append(("controle" if k < 2 else "echantillons", zone.nom, x, y, pixel))
    cadre = pd.DataFrame(lignes, columns=["groupe", "nom", "x", "y", "pixel"])
    for nom in ("controle", "echantillons"):
        if nom not in groupes:
            d = cadre.loc[cadre.groupe == nom].reset_index(drop=True)
            g = gpd.GeoDataFrame(d[["nom"]].copy(), geometry=gpd.points_from_xy(d.x, d.y), crs=src.crs)
            g["classe"] = pd.Series(pd.NA, index=g.index, dtype="Int32")
            g["source_ref"] = ""
            g["date_ref"] = ""
            groupes[nom] = g
    occupes = set()
    pixels_valides = src.read_masks(1) > 0
    for nom, g in groupes.items():
        i, j = rasterio.transform.rowcol(src.transform, g.geometry.x, g.geometry.y)
        i, j = np.asarray(i, dtype=int), np.asarray(j, dtype=int)
        if ((i < 0) | (j < 0) | (i >= src.height) | (j >= src.width)).any() or not pixels_valides[i, j].all():
            raise ValueError(f"Point hors du périmètre valide dans {nom}.")
        ids = i.astype("int64") * src.width + j
        if len(set(ids)) != len(ids) or occupes.intersection(ids):
            raise ValueError("Doublon ou pixel partagé entre contrôle et IA. Points conservés sans modification.")
        occupes.update(ids)
        g["pixel"] = ids
        reference = cadre.loc[cadre.groupe == nom].set_index("pixel")["nom"]
        if nom == "controle" and (len(g) != len(reference) or not g.nom.eq(g.pixel.map(reference)).all()):
            raise ValueError("Les points de contrôle ont changé. Vérifie les géométries et les noms dans QGIS.")
    return groupes["controle"], groupes["echantillons"]


def _reprendre_csv(g, fichier):
    table = pd.read_csv(fichier, sep=";", encoding="utf-8-sig", dtype=str, keep_default_na=False)
    if not {"pixel", "classe", "source_ref", "date_ref"}.issubset(table.columns):
        raise ValueError("Ancien controle.csv incomplet. Vérifie les colonnes avant la reprise.")
    table["pixel"] = table.pixel.astype(int)
    if table.pixel.duplicated().any() or set(table.pixel) != set(g.pixel):
        raise ValueError("Les pixels de controle.csv diffèrent des points proposés. Fichier conservé.")
    if not table.classe.isin(["", "0", "1"]).all():
        raise ValueError("Valeur de classe invalide dans controle.csv.")
    table = table.set_index("pixel").loc[g.pixel]
    g["classe"] = pd.array(table.classe.replace("", pd.NA), dtype="Int32")
    for col in ["source_ref", "date_ref"]:
        g[col] = table[col].to_numpy()


def preparer(silver=SILVER):
    ndvi = silver / "audit_p2" / "ndvi_casa.tif"
    if not ndvi.exists():
        raise ValueError("NDVI découpé absent. Exécute d’abord python -m greencasa.audit_p2")
    if not (silver / "silver.gpkg").exists():
        raise ValueError(f"Fichier manquant : {silver / 'silver.gpkg'}")
    with rasterio.open(ndvi) as src:
        controle, ia = _points(src, silver)
    ancien = silver / "ia" / "controle.csv"
    if ancien.exists() and not (silver / "controle.gpkg").exists():
        _reprendre_csv(controle, ancien)
        print("Ancien CSV repris. Modifie désormais la couche controle dans QGIS.")
    elif ancien.exists():
        print("Le GeoPackage existant est prioritaire. Ancien CSV conservé séparément.")
    for nom, g in [("controle", controle), ("echantillons", ia)]:
        chemin = silver / f"{nom}.gpkg"
        if not chemin.exists():
            g.drop(columns="pixel").to_file(chemin, layer=nom, driver="GPKG", index=False)
    print(f"Contrôle : {len(controle)} points dans {controle.nom.nunique()} arrondissements.")
    print(f"IA : {len(ia)} candidats distincts des contrôles.")
    print(f"Contrôles renseignés : {controle.classe.notna().sum()}/{len(controle)}.")
    print("À ouvrir dans QGIS :", silver / "controle.gpkg")
    print("Pour plus tard :", silver / "echantillons.gpkg")


def verifier(silver=SILVER):
    if not (silver / "controle.gpkg").exists():
        raise ValueError("Commence par python -m greencasa.ai preparer")
    dossier = silver / "ia"
    with rasterio.open(silver / "audit_p2" / "ndvi_casa.tif") as src:
        table, ia = _points(src, silver)
        ndvi = src.read(1).astype("float32").ravel()[table.pixel.to_numpy()]
    ok = table.classe.notna().to_numpy()
    y = table.loc[ok, "classe"].to_numpy(dtype=int)
    effectifs = np.bincount(y, minlength=2)
    print(f"Contrôles renseignés : {len(y)}/{len(table)}. Autre : {effectifs[0]}. Végétation : {effectifs[1]}.")
    effectifs_ia = np.bincount(ia.classe.dropna().to_numpy(dtype=int), minlength=2)
    print(f"IA : {effectifs_ia[0]} autres, {effectifs_ia[1]} végétation. Total : {effectifs_ia.sum()}.")
    if effectifs_ia.sum() >= 200 and effectifs_ia.min() >= 2:
        print("Comparaison possible. Toutes les annotations sont conservées.")
        if effectifs_ia[0] != effectifs_ia[1]:
            print("Échantillon déséquilibré : pondération du modèle sur le train uniquement.")
    else:
        print("Comparaison en attente : vérifie les annotations du GeoPackage IA.")
    if len(y) < 20 or effectifs.min() == 0:
        print("Comparaison en attente : vise au moins 20 observations avec les deux classes.")
        return
    if effectifs.min() < 5:
        print("Attention : une classe est très peu représentée.")
    refs = table.loc[ok]
    if (not {"source_ref", "date_ref"}.issubset(refs.columns)
            or refs.source_ref.fillna("").astype(str).str.strip().eq("").any()
            or pd.to_datetime(refs.date_ref, format="%Y-%m-%d", errors="coerce").isna().any()):
        print("Dates ou sources incomplètes. Résultats exploratoires.")
    seuils = {str(t): t for t in SEUILS}
    ville = silver / "otsu" / "ville.csv"
    if ville.exists():
        bilan = pd.read_csv(ville, sep=";", decimal=",")
        seuils["Otsu"] = float(bilan.loc[bilan.methode == "otsu", "seuil"].item())
        ecarts = (ndvi[ok] > np.float32(seuils["Otsu"])) != (ndvi[ok] > np.float32(.30))
        if not ecarts.any():
            print("Otsu et 0,30 donnent les mêmes décisions sur ces contrôles. Impossible de les départager ici.")
    lignes = []
    for methode, t in seuils.items():
        s = _scores(y, (ndvi[ok] > np.float32(t)).astype(int))
        (vn, fp), (fn, vp) = s.pop("matrice_confusion")
        lignes.append(dict(methode=methode, seuil=t, **s, VN=vn, FP=fp, FN=fn, VP=vp))
    scores = pd.DataFrame(lignes)
    print(scores.round(4).to_string(index=False))
    dossier.mkdir(exist_ok=True)
    scores.to_csv(dossier / "scores_controle.csv", sep=";", decimal=",", index=False, encoding="utf-8-sig")
    print("Résultats :", dossier / "scores_controle.csv")
    print("Comparaison sur les contrôles uniquement. Le seuil partagé reste inchangé.")
    return seuils


def _figure(bronze, ndvi, dest, sortie):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch

    cube, profil = _features(bronze, ndvi)
    with rasterio.open(dest) as src:
        masque = src.read(1, masked=True)
    rouge = np.where(masque.mask, np.nan, cube[:, :, 0])
    mini, maxi = np.nanpercentile(rouge, [2, 98])
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.6))
    fig.subplots_adjust(left=.025, right=.975, bottom=.26, top=.76, wspace=.06)
    fig.text(.025, .89, "Casablanca   /   De la réflectance à la végétation estimée", weight="bold", fontsize=18, color="#133f37")
    fig.text(.025, .82, "Sentinel-2 L2A   •   10 avril 2024   /   Même emprise sur les trois vues", fontsize=11, color="#406459")
    axes[0].imshow(rouge, cmap="gray", vmin=mini, vmax=maxi)
    im = axes[1].imshow(cube[:, :, 2], cmap="RdYlGn", vmin=-.4, vmax=.9)
    axes[2].imshow(masque, cmap=ListedColormap(["#e2e5df", "#007859"]), vmin=0, vmax=1, interpolation="nearest")
    for ax, titre in zip(axes, ["01    Bande rouge B04", "02    Indice NDVI", "03    Random Forest"]):
        ax.set_title(titre, fontsize=12, color="#133f37", loc="left", weight="bold")
        ax.set_aspect(1.20)
        ax.set_axis_off()
    fig.colorbar(im, cax=fig.add_axes([.37,.195,.26,.021]), orientation="horizontal")
    fig.text(.025,.18,"B04 seule, affichée en niveaux de gris", fontsize=10)
    fig.legend(handles=[Patch(color="#007859",label="Végétation"),Patch(color="#e2e5df",label="Autre")], loc="center", bbox_to_anchor=(.824,.19), ncol=2, frameon=False)
    fig.text(.025,.048,"GreenCasa    /    Wissal Mahboub    •    Copernicus Sentinel-2 et © contributeurs OpenStreetMap (ODbL)    •    Blanc hors données", fontsize=9)
    fig.savefig(sortie, dpi=200, facecolor="white")
    plt.close(fig)


def entrainer(silver=SILVER, *, classer_image=True):
    """Entraînement et comparaison avec production facultative du raster et de la figure."""
    import joblib
    import sklearn
    from .ingestion import latest_bronze
    import json

    seuils = verifier(silver)
    if seuils is None:
        raise ValueError("Termine les contrôles avant la comparaison finale.")
    couches = silver / "echantillons.gpkg"
    if not couches.exists():
        raise ValueError("Lance preparer avant de saisir les échantillons.")
    pts = gpd.read_file(couches, layer="echantillons")
    refs = pts[pts.classe.notna()]
    ref_ok = {"source_ref", "date_ref"}.issubset(refs.columns)
    incompletes = len(refs)
    if ref_ok:
        source_vide = refs.source_ref.fillna("").astype(str).str.strip().eq("")
        date_absente = pd.to_datetime(refs.date_ref, format="%Y-%m-%d", errors="coerce").isna()
        incompletes = int((source_vide | date_absente).sum())
    if incompletes:
        print(f"IA : {incompletes} références sans date ou source. Résultats exploratoires.")
    if classer_image:
        try:
            import matplotlib
        except ImportError:
            raise ValueError("Installe matplotlib pour la figure avec python -m pip install matplotlib") from None
    try:
        bronze = latest_bronze(silver.parent / "bronze")
    except FileNotFoundError:
        bronze = silver.parent / "input"
    dossier = silver / "ia"
    ndvi = silver / "audit_p2" / "ndvi_casa.tif"
    print("Bandes Sentinel-2 :", bronze)
    x, _ = _features(bronze, ndvi)
    rouge, pir, indice = x[:, :, 0], x[:, :, 1], x[:, :, 2]
    ok = np.isfinite(indice)
    if not np.allclose(((pir[ok] - rouge[ok]) / (pir[ok] + rouge[ok])), indice[ok], atol=1e-5):
        raise ValueError("Le NDVI et les deux bandes ne correspondent pas. Vérifie les dates et les fichiers.")
    del x, rouge, pir, indice
    modele, rapport = train_and_evaluate(bronze, couches, ndvi, controls=silver / "controle.gpkg",
                                        spatial=True, otsu=seuils.get("Otsu"),
                                        export_csv=dossier / "echantillons_ia.csv")
    protocole = rapport["protocole"]
    protocole["otsu"] = seuils.get("Otsu")
    print(f"Entraînement : {protocole['train']}. Test commun : {protocole['test']}.")
    protocole["references_ia_incompletes"] = incompletes
    protocole["scikit_learn"] = sklearn.__version__
    protocole["bronze"] = bronze.name
    print("Train [autre, végétation] :", protocole["train_0_1"])
    print("Test  [autre, végétation] :", protocole["test_0_1"])
    print("Poids train [autre, végétation] :", np.round(protocole["poids_train_0_1"], 4))
    print("Comparaison sur le test IA uniquement")
    lignes = []
    noms = {"random_forest": "Random Forest", "ndvi_030": "NDVI > 0,30", "otsu": "Otsu"}
    if NDVI_THRESHOLD != 0.30:
        noms["seuil_ndvi"] = f"NDVI > {NDVI_THRESHOLD}"
    for cle, nom in noms.items():
        if cle not in rapport:
            continue
        metriques = rapport[cle].copy()
        (vn, fp), (fn, vp) = metriques.pop("matrice_confusion")
        lignes.append(dict(methode=nom, **metriques, VN=vn, FP=fp, FN=fn, VP=vp))
    scores = pd.DataFrame(lignes)
    print(scores.round(4).to_string(index=False))
    for ligne in lignes:
        print(ligne["methode"], "• lignes = réel [0,1], colonnes = prédit [0,1]")
        print(np.array([[ligne["VN"], ligne["FP"]], [ligne["FN"], ligne["VP"]]]))
    protocole["resultats_test"] = {k: rapport[k] for k in noms if k in rapport}
    scores.to_csv(dossier / "comparaison_ia.csv", sep=";", decimal=",", index=False, encoding="utf-8-sig")
    (dossier / "protocole.json").write_text(json.dumps(protocole, ensure_ascii=False, indent=2), encoding="utf-8")
    joblib.dump(modele, dossier / "modele_rf.joblib", compress=3)
    print("Comparaison terminée. Résultats :", dossier)
    if not classer_image:
        return modele, rapport
    dest = predict_raster(modele, bronze, ndvi, silver / "vegetation_rf.tif")
    with rasterio.open(dest) as src:
        pred = src.read(1, masked=True)
        if not np.array_equal(~np.ma.getmaskarray(pred), ok):
            raise ValueError("Le masque de sortie diffère du NDVI.")
        print(f"Pixels classés : {pred.count()}. Part classée végétation : {100 * pred.mean():.2f} %.")
    _figure(bronze, ndvi, dest, dossier / "image_ndvi_classification.png")
    print("Raster :", dest)
    print("Comparaison, protocole et figure :", dossier)


def comparer(silver=SILVER):
    """Entraîner et comparer sans classifier l'ensemble du raster."""
    return entrainer(silver, classer_image=False)


def _equilibrer(x, y, methode, seed):
    from imblearn.over_sampling import RandomOverSampler, SMOTE
    from imblearn.under_sampling import RandomUnderSampler

    if methode == "Random Oversampling":
        return RandomOverSampler(random_state=seed).fit_resample(x, y)
    if methode == "Random Undersampling":
        return RandomUnderSampler(random_state=seed).fit_resample(x, y)
    if methode != "SMOTE":
        return x.copy(), y.copy()
    k = min(5, int(np.bincount(y).min()) - 1)
    if k < 1:
        raise ValueError("SMOTE requiert deux points par classe dans chaque lot d'apprentissage.")
    bandes, labels = SMOTE(random_state=seed, k_neighbors=k).fit_resample(x[:, :2], y)
    rouge, pir = bandes.T
    ndvi = np.divide(pir - rouge, pir + rouge, out=np.zeros_like(rouge), where=pir + rouge != 0)
    res = np.column_stack((rouge, pir, ndvi))
    res[:len(x)] = x
    return res, labels


def _foret(methode, seed):
    if methode == "Balanced Random Forest":
        from imblearn.ensemble import BalancedRandomForestClassifier
        return BalancedRandomForestClassifier(
            n_estimators=200, sampling_strategy="all", replacement=True,
            bootstrap=False, random_state=seed, n_jobs=-1
        )
    poids = "balanced" if methode == "Class Weight" else None
    return RandomForestClassifier(n_estimators=200, class_weight=poids, random_state=seed, n_jobs=-1)


def equilibrage(silver=SILVER, seed=42):
    """Choisit une stratégie sur le train et la compare aux autres sur le test commun."""
    import joblib
    from sklearn.model_selection import StratifiedKFold
    from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score

    dossier = silver / "ia"
    chemin = dossier / "echantillons_ia.csv"
    if not chemin.exists():
        raise ValueError("Exécute python -m greencasa.ai comparer avant equilibrage.")
    df = pd.read_csv(chemin, sep=";", decimal=",", encoding="utf-8-sig")
    variables = ["B04", "B08", "NDVI"]
    if (not df.pixel.is_unique or not df.lot.isin(["train", "test"]).all()
            or not df.classe.isin([0, 1]).all() or not np.isfinite(df[variables].to_numpy()).all()):
        raise ValueError("Vérifie les pixels, les lots, les variables et les classes du CSV.")

    def lire(lot):
        lignes = df[df.lot == lot]
        return lignes[variables].to_numpy(dtype=float), lignes.classe.to_numpy(dtype=int)

    x, y = lire("train")
    xt, yt = lire("test")
    if np.bincount(y, minlength=2).min() < 5 or len(np.unique(yt)) != 2:
        raise ValueError("Effectifs insuffisants pour la validation stratifiée à cinq plis.")
    methodes = ["Random Forest", "Class Weight", "Random Oversampling",
                "Random Undersampling", "SMOTE", "Balanced Random Forest"]
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    bilans, modeles = [], {}
    for methode in methodes:
        mesures = []
        for train, val in cv.split(x, y):
            xb, yb = _equilibrer(x[train], y[train], methode, seed)
            rf = _foret(methode, seed).fit(xb, yb)
            mesures.append(f1_score(y[val], rf.predict(x[val]), zero_division=0))
        bilans.append({"Methode": methode, "F1_CV_Moyen": np.mean(mesures),
                       "F1_CV_Ecart_Type": np.std(mesures)})
        xb, yb = _equilibrer(x, y, methode, seed)
        modeles[methode] = _foret(methode, seed).fit(xb, yb)

    scores_cv = pd.DataFrame(bilans).sort_values("F1_CV_Moyen", ascending=False, kind="stable")
    meilleure = scores_cv.iloc[0]["Methode"]
    predictions = {nom: rf.predict(xt) for nom, rf in modeles.items()}
    predictions["NDVI > 0.30"] = (xt[:, 2].astype(np.float32) > np.float32(.30)).astype(int)
    ville = pd.read_csv(silver / "otsu" / "ville.csv", sep=";", decimal=",")
    seuil = float(ville.loc[ville.methode == "otsu", "seuil"].item())
    predictions["Otsu"] = (xt[:, 2].astype(np.float32) > np.float32(seuil)).astype(int)
    resultats = []
    for nom, pred in predictions.items():
        mesures = _scores(yt, pred)
        (vn, fp), (fn, vp) = mesures["matrice_confusion"]
        resultats.append({
            "Methode": nom, "Accuracy": accuracy_score(yt, pred),
            "Balanced_Accuracy": balanced_accuracy_score(yt, pred),
            "Precision": mesures["precision"], "Rappel": mesures["rappel"],
            "F1_score": mesures["f_mesure"], "VN": vn, "FP": fp, "FN": fn, "VP": vp
        })
    scores_test = pd.DataFrame(resultats).sort_values("F1_score", ascending=False, kind="stable")
    for table, nom in [(scores_cv, "validation_croisee"), (scores_test, "comparaison_equilibrage")]:
        table.to_csv(dossier / (nom + ".csv"), sep=";", decimal=",", index=False, encoding="utf-8-sig")
        print(table.round(4).to_string(index=False))
    joblib.dump(modeles[meilleure], dossier / "meilleur_modele_rf.joblib")
    print("Modèle retenu en validation croisée :", meilleure)
    print(pd.Series(modeles[meilleure].feature_importances_, index=variables).sort_values(ascending=False))
    return meilleure


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="GreenCasa - Seuils et classification de la végétation")
    actions = {"preparer": preparer, "verifier": verifier, "comparer": comparer,
               "equilibrage": equilibrage, "entrainer": entrainer}
    parser.add_argument("action", choices=actions)
    args = parser.parse_args()
    try:
        actions[args.action]()
    except PermissionError as erreur:
        raise SystemExit(f"Ferme les fichiers de résultats ouverts dans Excel ou QGIS. {erreur}") from None
    except (OSError, ValueError) as erreur:
        raise SystemExit(str(erreur)) from None
