from pathlib import Path
from tempfile import TemporaryDirectory
import json

import joblib
import numpy as np
import rasterio
from rasterio.windows import Window

NODATA = 255
PALETTE = {0: (223, 225, 218, 255), 1: (0, 119, 78, 255), NODATA: (0, 0, 0, 0)}


def trouver_projet():
    ici = Path(__file__).resolve().parent
    for racine in (Path.cwd(), ici, *ici.parents):
        if (racine / "data" / "silver" / "ia").is_dir():
            return racine
    raise ValueError("Ouvre PowerShell dans le dossier GreenCasa et relance la commande.")


def grille(r):
    return r.crs, r.transform, r.shape


def classer(racine):
    data = racine / "data"
    silver = data / "silver"
    ia = silver / "ia"
    modele = ia / "meilleur_modele_rf.joblib"
    indice = silver / "audit_p2" / "ndvi_casa.tif"
    sortie = silver / "vegetation_rf.tif"
    protocole = ia / "protocole.json"
    infos = json.loads(protocole.read_text(encoding="utf-8-sig")) if protocole.exists() else {}
    bronze = data / "bronze" / Path(str(infos.get("bronze", "2026-12-22"))).name
    rouge = bronze / "sentinel2_B04.tiff"
    pir = bronze / "sentinel2_B08.tiff"
    for fichier in (modele, indice, rouge, pir):
        if not fichier.is_file():
            raise FileNotFoundError(f"Fichier introuvable : {fichier}")
    if infos.get("variables", ["B04", "B08", "NDVI"]) != ["B04", "B08", "NDVI"]:
        raise ValueError("Ordre des variables incompatible avec B04, B08, NDVI.")
    rf = joblib.load(modele)
    if getattr(rf, "n_features_in_", None) != 3 or not np.array_equal(getattr(rf, "classes_", []), [0, 1]):
        raise ValueError("Le modèle doit avoir trois variables et deux classes, 0 et 1.")
    print("Modèle chargé :", modele.name)
    print("Bandes utilisées :", bronze)
    with rasterio.open(rouge) as b04, rasterio.open(pir) as b08, rasterio.open(indice) as ndvi:
        if ndvi.crs is None or not grille(b04) == grille(b08) == grille(ndvi):
            raise ValueError("Les grilles des bandes et du NDVI ne coïncident pas.")
        masque = ndvi.read_masks(1) > 0
        total = int(masque.sum())
        if not total:
            raise ValueError("Aucun pixel valide dans ndvi_casa.tif.")
        print("Grille :", ndvi.width, "x", ndvi.height, "|", ndvi.crs)
        if total != 1152063:
            print("Attention, le nombre de pixels valides diffère du bilan initial de Casablanca.")
        profil = ndvi.profile.copy()
        profil.update(driver="GTiff", count=1, dtype="uint8", nodata=NODATA, compress="deflate")
        effectifs = np.zeros(2, dtype=np.int64)
        verts_seuil = 0
        with TemporaryDirectory(dir=silver) as tmp:
            provisoire = Path(tmp) / sortie.name
            with rasterio.open(provisoire, "w", **profil) as dst:
                dst.write_colormap(1, PALETTE)
                dst.set_band_description(1, "Végétation estimée par Random Forest")
                dst.update_tags(modele=modele.name, variables="B04,B08,NDVI",
                                classes="0=autre, 1=vegetation, 255=NoData", bronze=bronze.name)
                for debut in range(0, ndvi.height, 128):
                    fin = min(debut + 128, ndvi.height)
                    fenetre = Window(0, debut, ndvi.width, fin - debut)
                    ok = masque[debut:fin]
                    bloc = np.full(ok.shape, NODATA, dtype=np.uint8)
                    if ok.any():
                        r, n, d = (src.read(1, window=fenetre, masked=True).astype("float32")
                                   .filled(np.nan)[ok] for src in (b04, b08, ndvi))
                        x = np.column_stack((r, n, d))
                        if not np.isfinite(x).all() or np.any(n + r <= 0):
                            raise ValueError("Valeur spectrale invalide sur un pixel de Casablanca.")
                        if not np.allclose((n-r)/(n+r), d, atol=1e-5):
                            raise ValueError("Le NDVI ne correspond pas aux bandes B04 et B08.")
                        pred = rf.predict(x)
                        if not np.isin(pred, [0, 1]).all():
                            raise ValueError("Classe inattendue pendant la prédiction.")
                        bloc[ok] = pred.astype(np.uint8)
                        effectifs += np.bincount(bloc[ok], minlength=2)
                        verts_seuil += int(np.count_nonzero(d > np.float32(0.30)))
                    dst.write(bloc, 1, window=fenetre)
                    print(f"Classification : {100 * fin / ndvi.height:.0f} %", flush=True)
            with rasterio.open(provisoire) as controle:
                image = controle.read(1)
                if grille(controle) != grille(ndvi) or controle.nodata != NODATA:
                    raise ValueError("Géoréférencement ou NoData incorrect.")
                if not np.array_equal(image != NODATA, masque):
                    raise ValueError("Le masque du raster final diffère du périmètre valide.")
                if not np.array_equal(np.bincount(image[masque], minlength=2), effectifs):
                    raise ValueError("Les effectifs relus ne concordent pas.")
            provisoire.replace(sortie)
    print("Pixels classés :", total)
    print("Autre (0) :", int(effectifs[0]))
    print("Végétation (1) :", int(effectifs[1]))
    print("NoData (255) :", masque.size - total)
    print(f"Végétation estimée par le RF : {100 * effectifs[1] / total:.2f} %")
    print(f"Végétation estimée par NDVI > 0,30 : {100 * verts_seuil / total:.2f} %")
    print("Raster vérifié :", sortie)
    return sortie


if __name__ == "__main__":
    try:
        classer(trouver_projet())
    except PermissionError as exc:
        raise SystemExit(f"Ferme le raster dans QGIS et vérifie les droits d'écriture. {exc}") from None
    except (OSError, ValueError, ImportError) as exc:
        raise SystemExit(str(exc)) from None
