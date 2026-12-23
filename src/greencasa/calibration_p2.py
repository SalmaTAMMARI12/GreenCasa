import argparse
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from shapely.geometry import Polygon

from .config import SILVER, EXPECTED_ARRONDISSEMENTS

SEUILS = (0.20, 0.30, 0.40)


def creer_points(src, arr, fichier):
    rng = np.random.default_rng(42)
    disponibles = src.read_masks(1) > 0
    lignes = []
    for zone in arr.sort_values("osm_relation_id").itertuples():
        masque = geometry_mask([zone.geometry], src.shape, src.transform, invert=True)
        choix = np.flatnonzero(disponibles & masque)
        if len(choix) < 42:
            raise ValueError(f"Trop peu de pixels disponibles dans {zone.nom}.")
        lot = rng.choice(choix, size=42, replace=False)
        disponibles.flat[lot] = False
        for position in lot[:2]:
            i, j = np.unravel_index(position, src.shape)
            x, y = src.xy(i, j)
            lignes.append((zone.nom, x, y))
    df = pd.DataFrame(lignes, columns=["nom", "x", "y"])
    pts = gpd.GeoDataFrame(df[["nom"]].copy(), geometry=gpd.points_from_xy(df.x, df.y), crs=src.crs)
    pts["classe"] = pd.Series(pd.NA, index=pts.index, dtype="Int32")
    pts["source_ref"] = ""
    pts["date_ref"] = ""
    pts.to_file(fichier, layer="controle", driver="GPKG", index=False)


def lire_points(src, fichier, arr):
    pts = gpd.read_file(fichier, layer="controle")
    attendus = {"classe", "nom", "source_ref", "date_ref"}
    if pts.empty or not pts.crs or not attendus.issubset(pts.columns):
        raise ValueError("Structure de controle.gpkg incompatible. Conserve le fichier original.")
    if not (pts.geom_type.eq("Point") & pts.is_valid & ~pts.is_empty).all():
        raise ValueError("Vérifie les géométries des points.")
    pts = pts.to_crs(src.crs)
    if not pts.classe.dropna().isin([0, 1]).all():
        raise ValueError("Utilise seulement 0, 1 ou NULL dans classe.")
    i, j = rasterio.transform.rowcol(src.transform, pts.geometry.x, pts.geometry.y)
    i, j = np.asarray(i), np.asarray(j)
    if ((i < 0) | (i >= src.height) | (j < 0) | (j >= src.width)).any():
        raise ValueError("Au moins un point se trouve hors du raster.")
    pts["pixel"] = i.astype("int64") * src.width + j
    if pts.pixel.duplicated().any():
        raise ValueError("Deux points correspondent au même pixel.")
    z = src.read(1, masked=True).astype("float32").filled(np.nan)[i, j]
    if not np.isfinite(z).all() or (np.abs(z) > 1).any():
        raise ValueError("Un point est sur un pixel invalide ou hors du périmètre.")
    zones = arr.set_index("nom").geometry.to_dict()
    centres = gpd.points_from_xy(*rasterio.transform.xy(src.transform, i, j))
    for nom, point in zip(pts.nom, centres):
        if nom not in zones or not zones[nom].covers(point):
            raise ValueError(f"Le centre du pixel ne correspond pas à {nom}.")
    pts["numero"] = np.arange(1, len(pts) + 1)
    wgs = gpd.GeoSeries(centres, crs=src.crs).to_crs(4326)
    pts["latitude"] = wgs.y
    pts["longitude"] = wgs.x
    pts["ndvi"] = z
    return pts, i, j


def emprises(src, pts, i, j, dossier):
    formes = []
    for ligne, colonne in zip(i, j):
        formes.append(Polygon([src.transform * (colonne + x, ligne + y)
                               for x, y in [(0, 0), (1, 0), (1, 1), (0, 1)]]))
    infos = pts[["numero", "nom", "latitude", "longitude", "pixel"]].copy()
    carres = gpd.GeoDataFrame(infos, geometry=formes, crs=src.crs)
    carres.to_file(dossier / "pixels.gpkg", layer="pixels", driver="GPKG", index=False)
    kml = ET.Element("kml", xmlns="http://www.opengis.net/kml/2.2")
    doc = ET.SubElement(kml, "Document")
    style = ET.SubElement(doc, "Style", id="pixel")
    ligne = ET.SubElement(style, "LineStyle")
    ET.SubElement(ligne, "color").text = "ffffff00"
    ET.SubElement(ligne, "width").text = "2"
    ET.SubElement(ET.SubElement(style, "PolyStyle"), "fill").text = "0"
    for pixel in carres.to_crs(4326).itertuples():
        repere = ET.SubElement(doc, "Placemark")
        ET.SubElement(repere, "name").text = f"{pixel.numero:02d} - {pixel.nom}"
        ET.SubElement(repere, "styleUrl").text = "#pixel"
        limite = ET.SubElement(ET.SubElement(repere, "Polygon"), "outerBoundaryIs")
        anneau = ET.SubElement(limite, "LinearRing")
        ET.SubElement(anneau, "coordinates").text = " ".join(
            f"{x:.9f},{y:.9f},0" for x, y in pixel.geometry.exterior.coords
        )
    ET.ElementTree(kml).write(dossier / "pixels.kml", encoding="utf-8", xml_declaration=True)
    infos.to_csv(dossier / "liste_points.csv", index=False, sep=";", encoding="utf-8-sig", float_format="%.7f")


def mesurer(y, valeurs):
    lignes = []
    for seuil in SEUILS:
        pred = valeurs > np.float32(seuil)
        vp = int(((y == 1) & pred).sum())
        fp = int(((y == 0) & pred).sum())
        fn = int(((y == 1) & ~pred).sum())
        vn = int(((y == 0) & ~pred).sum())
        precision = vp / (vp + fp) if vp + fp else 0.0
        rappel = vp / (vp + fn) if vp + fn else 0.0
        f1 = 2 * vp / (2 * vp + fp + fn) if 2 * vp + fp + fn else 0.0
        lignes.append({"seuil": seuil, "precision": precision, "rappel": rappel, "f1": f1,
                       "VN": vn, "FP": fp, "FN": fn, "VP": vp})
    return pd.DataFrame(lignes)


def gagnants(table):
    return table.loc[table.f1 == table.f1.max(), "seuil"].tolist()


def date_connue(valeur):
    try:
        date.fromisoformat(str(valeur))
        return True
    except ValueError:
        return False


def evaluer(pts, dossier):
    ok = pts.dropna(subset=["classe"]).copy()
    y = ok.classe.to_numpy(dtype=int)
    v = ok.ndvi.to_numpy(dtype="float32")
    n0, n1 = np.bincount(y, minlength=2)
    print(f"Annotations : {len(ok)} sur {len(pts)}. Autre : {n0}. Végétation : {n1}.")
    if len(ok) < 20 or min(n0, n1) == 0:
        raise ValueError("Complète au moins 20 points fiables avec les deux classes avant la comparaison.")
    if min(n0, n1) < 5:
        print("Attention : très peu de points dans une classe. Interpréter le F1 avec prudence.")
    provenance = ok.source_ref.fillna("").astype(str).str.strip().ne("") & ok.date_ref.map(date_connue)
    if not provenance.all():
        print(f"Référence ou date incomplète pour {int((~provenance).sum())} point(s). Résultat exploratoire.")
    table = mesurer(y, v)
    print(table.round(4).to_string(index=False))
    meilleurs = gagnants(table)
    if len(meilleurs) > 1:
        print("Égalité de F1 entre :", meilleurs)
    else:
        print("Meilleur F1 sur les contrôles annotés pour le seuil", meilleurs[0])
        changements = sum(gagnants(mesurer(np.delete(y, k), np.delete(v, k))) != meilleurs for k in range(len(y)))
        print(f"Retraits d'un seul point qui changent le classement en tête : {changements}/{len(y)}.")
    for t in SEUILS:
        ok[f"prediction_{t:.1f}"] = (v > np.float32(t)).astype(int)
    for nom, donnees in [("scores", table), ("details", ok.drop(columns="geometry"))]:
        donnees.to_csv(dossier / f"{nom}.csv", index=False, sep=";", decimal=",",
                       encoding="utf-8-sig", float_format="%.8f")
    print("Résultats de calibration dans", dossier)
    print("Le seuil commun reste inchangé.")
    return table


def main(action, silver=SILVER):
    silver = Path(silver)
    fichier = silver / "controle.gpkg"
    raster = silver / "audit_p2" / "ndvi_casa.tif"
    dossier = silver / "calibration_p2"
    if not raster.is_file() or not (silver / "silver.gpkg").is_file():
        raise FileNotFoundError("Vérifie silver.gpkg et le résultat de python -m greencasa.audit_p2.")
    dossier.mkdir(exist_ok=True)
    with rasterio.open(raster) as src:
        arr = gpd.read_file(silver / "silver.gpkg", layer="arrondissements").to_crs(src.crs)
        if len(arr) != EXPECTED_ARRONDISSEMENTS or not arr.nom.is_unique:
            raise ValueError("Vérifie les arrondissements de Silver.")
        if not fichier.exists():
            if action != "preparer":
                raise FileNotFoundError("Lance la commande preparer avant la comparaison.")
            creer_points(src, arr, fichier)
            print("Nouvelle couche de points :", fichier)
        else:
            print("Couche de points existante conservée :", fichier)
        pts, i, j = lire_points(src, fichier, arr)
        if action == "preparer":
            emprises(src, pts, i, j, dossier)
            print(f"{len(pts)} points, {pts.nom.nunique()} arrondissements, {pts.classe.notna().sum()} annotations.")
            print("Emprises et coordonnées dans", dossier)
            return
    return evaluer(pts, dossier)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["preparer", "evaluer"])
    try:
        main(parser.parse_args().action)
    except (FileNotFoundError, ValueError, PermissionError) as erreur:
        raise SystemExit(str(erreur)) from None
