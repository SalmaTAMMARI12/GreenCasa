from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask

from .config import ACCESS_DISTANCE_M, CRS_METRIC, EXPECTED_ARRONDISSEMENTS, PARK_MIN_AREA_M2, SILVER

FIXES = {"fixe_020": 0.2, "fixe_030": 0.3, "fixe_040": 0.4}
SEUILS = tuple(FIXES.values())
ID = "osm_relation_id"


def lire_couches(dossier):
    def couche(nom):
        table = gpd.read_file(dossier / "silver.gpkg", layer=nom).to_crs(CRS_METRIC)
        if table.empty or not table.geometry.is_valid.all() or table.geometry.is_empty.any():
            raise ValueError(f"Couche vide ou géométrie invalide dans {nom}.")
        return table

    arr = couche("arrondissements")
    espaces = couche("parcs")
    grille = couche("pop_grid")
    if len(arr) != EXPECTED_ARRONDISSEMENTS or arr[ID].isna().any() or not arr[ID].is_unique:
        raise ValueError("Vérifier le nombre et les identifiants des arrondissements.")
    if not grille[ID].isin(arr[ID]).all() or not np.isfinite(grille["pop"]).all() or (grille["pop"] < 0).any():
        raise ValueError("Population ou rattachement de la grille incorrect.")
    if not espaces["type_espace"].isin(["park", "garden", "grass"]).all():
        raise ValueError("Un type d’espace supplémentaire doit être examiné.")
    return arr, espaces, grille


def otsu(valeurs):
    x = np.asarray(valeurs, dtype="float32").ravel()
    niveaux, effectifs = np.unique(x[np.isfinite(x)], return_counts=True)
    if niveaux.size < 2:
        raise ValueError("Otsu exige au moins deux niveaux NDVI distincts.")
    masses = effectifs.astype("float64")
    sommes = np.cumsum(niveaux.astype("float64") * masses)
    gauche = np.cumsum(masses)[:-1]
    droite = masses.sum() - gauche
    moyenne_gauche = sommes[:-1] / gauche
    moyenne_droite = (sommes[-1] - sommes[:-1]) / droite
    score = gauche * droite * (moyenne_gauche - moyenne_droite) ** 2
    return float(niveaux[np.argmax(score)])


def classer(valeurs, seuil):
    return valeurs > np.float32(seuil)


def pourcentages(valeurs, seuils):
    return {cle + "_pct": 100 * classer(valeurs, t).mean() for cle, t in seuils.items()}


def analyser_zones(image, zones, table, seuil):
    valides = np.isfinite(image)
    lignes = []
    for numero, (identifiant, ligne) in enumerate(table.iterrows(), 1):
        masque = zones == numero
        local = image[masque & valides]
        reste = image[~masque & valides]
        proportions = {
            cle + "_pct": 100 * (ligne[f"pixels_sup_{t:.1f}"] / local.size)
            for cle, t in FIXES.items()
        }
        pct = 100 * classer(local, seuil).mean()
        lignes.append({
            ID: identifiant,
            "nom": ligne["nom"],
            "pixels_valides": local.size,
            **proportions,
            "otsu_pct": pct,
            "ecart_otsu_030_points": pct - proportions["fixe_030_pct"],
            "seuil_local_diagnostic": otsu(local) if local.min() != local.max() else np.nan,
            "seuil_ville_sans_cette_zone": otsu(reste) if reste.size and reste.min() != reste.max() else np.nan,
        })
    return pd.DataFrame(lignes).sort_values("nom")


def bilan_ndvi(arr, source, destination):
    with rasterio.open(source) as src:
        if src.crs is None or src.count != 1:
            raise ValueError("Le NDVI doit comporter une seule bande géoréférencée.")
        image = src.read(1, masked=True).astype("float32").filled(np.nan)
        valides = np.isfinite(image)
        if (np.abs(image[valides]) > 1.00001).any():
            raise ValueError("Valeurs NDVI hors de l’intervalle [-1, 1].")
        zones = np.zeros(src.shape, dtype="int32")
        lignes = []
        for numero, zone in enumerate(arr.to_crs(src.crs).itertuples(), 1):
            masque = geometry_mask([zone.geometry], src.shape, src.transform, invert=True)
            if zones[masque].any():
                raise ValueError(f"Des centres de pixels sont comptés deux fois dans {zone.nom}.")
            zones[masque] = numero
            pixels = image[masque & valides]
            if pixels.size == 0:
                raise ValueError(f"Aucun pixel exploitable dans {zone.nom}.")
            ligne = {ID: zone.osm_relation_id, "nom": zone.nom,
                     "pixels_valides": pixels.size, "pixels_exclus_interieurs": int(masque.sum() - pixels.size)}
            for seuil in SEUILS:
                ligne[f"pixels_sup_{seuil:.1f}"] = int(classer(pixels, seuil).sum())
            lignes.append(ligne)
        profil = src.profile.copy()
        profil.update(dtype="float32", nodata=-9999.0, count=1, compress="deflate")
    inclus = zones > 0
    image[~(inclus & valides)] = -9999.0
    with rasterio.open(destination, "w", **profil) as sortie:
        sortie.write(image, 1)
    print("Pixels valides hors des arrondissements retirés de la copie :", int((valides & ~inclus).sum()))
    image[~(inclus & valides)] = np.nan
    return pd.DataFrame(lignes).set_index(ID), image, zones, profil


def proximite(grille, espaces):
    proches = np.zeros(len(grille), dtype=bool)
    if not espaces.empty:
        zone = espaces.geometry.buffer(ACCESS_DISTANCE_M, quad_segs=8).union_all()
        proches = grille.geometry.intersects(zone).to_numpy()
    return grille["pop"].where(proches, 0.0).groupby(grille[ID]).sum()


def comparer(table, espaces, grille):
    table = table.copy()
    retenus = espaces[espaces.geometry.area >= PARK_MIN_AREA_M2]
    candidats = retenus[retenus["type_espace"].isin(["park", "garden"])]
    print(f"Seuil de surface : {PARK_MIN_AREA_M2} m². Distance : {ACCESS_DISTANCE_M} m.")
    print("Objets retenus par type :", retenus["type_espace"].value_counts().to_dict())
    table["poids_worldpop"] = grille.groupby(ID)["pop"].sum()
    if table["poids_worldpop"].isna().any() or (table["poids_worldpop"] <= 0).any():
        raise ValueError("Population WorldPop absente ou nulle dans un arrondissement.")
    table["poids_proches_tous"] = proximite(grille, retenus)
    table["poids_proches_parcs_jardins"] = proximite(grille, candidats)
    total = table.drop(columns="nom").sum().to_dict()
    total["nom"] = "Casablanca (16 arrondissements)"
    table.loc["TOTAL"] = total
    for seuil in SEUILS:
        col = f"pixels_sup_{seuil:.1f}"
        table[col] = table[col].astype(int)
        table[f"ndvi_sup_{seuil:.1f}_pct"] = 100 * table[col] / table["pixels_valides"]
    for scenario in ("tous", "parcs_jardins"):
        table[f"proximite_{scenario}_pct"] = 100 * table[f"poids_proches_{scenario}"] / table["poids_worldpop"]
    table["ecart_points"] = table["proximite_tous_pct"] - table["proximite_parcs_jardins_pct"]
    return table


def comparaison_osm(image, parcs, transform, seuils):
    candidats = parcs[parcs.type_espace.isin(["park", "garden"])]
    if candidats.empty:
        raise ValueError("Aucun parc ou jardin OSM disponible.")
    dedans = geometry_mask(candidats.geometry, image.shape, transform, invert=True)
    lignes = []
    for nom, masque in [("Parcs et jardins OSM", dedans), ("Hors parcs et jardins OSM", ~dedans)]:
        valeurs = image[masque & np.isfinite(image)]
        if valeurs.size:
            lignes.append({"zone": nom, "pixels_valides": valeurs.size, **pourcentages(valeurs, seuils)})
    return pd.DataFrame(lignes)


def ecrire_carte(chemin, profil, masque, valides, couleur, seuil):
    sorties = np.full(masque.shape, 255, dtype="uint8")
    sorties[valides] = masque[valides]
    options = profil.copy()
    options.update(driver="GTiff", count=1, dtype="uint8", nodata=255, compress="deflate")
    with rasterio.open(chemin, "w", **options) as dst:
        dst.write(sorties, 1)
        dst.write_colormap(1, {0: (234, 235, 228, 255), 1: couleur, 255: (0, 0, 0, 0)})
        dst.update_tags(seuil_otsu=repr(seuil), comparaison="NDVI > seuil", nom=chemin.stem)


def exporter(table, chemin):
    table.to_csv(chemin, index=False, sep=";", decimal=",", encoding="utf-8-sig", float_format="%.10f")


def nombre(n):
    return f"{n:,}".replace(",", " ")


def virgule(v, chiffres=2):
    return f"{v:.{chiffres}f}".replace(".", ",")


def graphique(valeurs, seuils, bilan, chemin):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    vert, encre, orange = "#007358", "#143a3b", "#ba4d1b"
    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": encre, "axes.labelcolor": encre,
                         "xtick.color": "#415e60", "ytick.color": "#415e60"})
    fig = plt.figure(figsize=(12, 7.4), facecolor="white")
    fig.text(.075, .938, "GREENCASA    /    CASABLANCA    •    16 ARRONDISSEMENTS", color=vert, size=10, weight="bold")
    fig.text(.075, .869, "Où placer le seuil de végétation ?", size=23, weight="bold")
    fig.text(.075, .813, f"Distribution du NDVI sur {nombre(valeurs.size)} pixels valides. Les barres regroupent les valeurs par pas de 0,01.", size=11)
    ax = fig.add_axes([.088, .345, .866, .395])
    n, edges = np.histogram(valeurs, bins=np.linspace(-1, 1, 201))
    milieu = (edges[:-1] + edges[1:]) / 2
    ax.bar(milieu, n, width=.0094, color="#669d91", edgecolor="none")
    ax.set_xlim(np.floor(valeurs.min()*10)/10, np.ceil(valeurs.max()*10)/10)
    ax.set_ylim(0, n.max()*1.13)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#dce7e4", lw=.8)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color("#b1c8c5")
    ax.tick_params(length=0, pad=7)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: virgule(v, 1)))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: nombre(int(v))))
    ax.text(0, 1.045, "Nombre de pixels", transform=ax.transAxes, size=10)
    ax.text(1, -.158, "NDVI", transform=ax.transAxes, ha="right", size=10)
    t = seuils["otsu"]
    ax.axvline(t, color=vert, lw=1.9)
    ax.axvline(.3, color=orange, ls="--", lw=1.5)
    ax.text(.02, .84, "Otsu  " + virgule(t,4), transform=ax.transAxes, color=vert, size=12, weight="bold")
    ax.text(.02, .74, "Seuil du projet  0,30", transform=ax.transAxes, color=orange, size=12, weight="bold")
    fig.text(.075,.235,"PART DES PIXELS AU-DESSUS DE CHAQUE SEUIL",size=10,color=encre,weight="bold")
    for pos, cle in zip([.075,.30,.525,.75],["fixe_020","otsu","fixe_030","fixe_040"]):
        row = bilan.loc[bilan.methode == cle].iloc[0]
        titre = "Otsu " + virgule(t,4) if cle == "otsu" else "Seuil " + virgule(row.seuil)
        c = vert if cle=="otsu" else orange if cle=="fixe_030" else encre
        fig.text(pos,.181,titre, color=c,size=11)
        fig.text(pos,.124,virgule(row.pct)+" %",color=c,size=18,weight="bold")
    fig.text(.075,.048,"GreenCasa    /    Sentinel-2 L2A, B04 et B08    •    Limites OSM    /    La séparation statistique reste à vérifier sur des observations indépendantes.",size=8.7)
    fig.savefig(chemin, dpi=145)
    plt.close(fig)


def analyser_otsu(silver, table, image, zones, profil, espaces):
    valides = np.isfinite(image)
    x = image[valides]
    t = otsu(x)
    seuils = {**FIXES, "otsu": t}
    detail = analyser_zones(image, zones, table, t)
    parcs = espaces.to_crs(profil["crs"])
    osm = comparaison_osm(image, parcs, profil["transform"], seuils)
    lignes = []
    for methode, seuil in seuils.items():
        n = int(classer(x, seuil).sum())
        lignes.append({"methode": methode, "seuil": seuil, "pixels_valides": x.size,
                       "pixels_au_dessus": n, "pct": 100*n/x.size})
    bilan = pd.DataFrame(lignes).sort_values("seuil")
    sortie = silver / "otsu"
    sortie.mkdir(exist_ok=True)
    for nom, donnees in [("ville", bilan), ("arrondissements", detail), ("comparaison_osm", osm)]:
        exporter(donnees, sortie / f"{nom}.csv")
    vegetation = classer(image, t)
    ecarts = vegetation != classer(image, .30)
    ecrire_carte(sortie / "vegetation_otsu.tif", profil, vegetation, valides, (0,116,79,255), t)
    ecrire_carte(sortie / "ecarts_030.tif", profil, ecarts, valides, (208,52,64,255), t)
    print("Pixels valides :", nombre(x.size))
    print("Seuil Otsu de Casablanca :", virgule(t, 8))
    for row in bilan.itertuples():
        print(row.methode, ":", nombre(row.pixels_au_dessus), "pixels |", virgule(row.pct), "%")
    print("Pixels qui changent de classe face à 0,30 :", nombre(int(ecarts[valides].sum())))
    loo = detail.seuil_ville_sans_cette_zone
    print("En retirant un arrondissement à la fois :", virgule(loo.min(), 5), "à", virgule(loo.max(), 5))
    try:
        graphique(x, seuils, bilan, sortie / "histogramme_ndvi.png")
    except ModuleNotFoundError as erreur:
        if erreur.name != "matplotlib":
            raise
        print("Graphique facultatif : installe matplotlib puis relance le module.")
    print("Résultats :", sortie)
    return bilan, detail, osm


def main(dossier=SILVER):
    dossier = Path(dossier)
    arr, espaces, grille = lire_couches(dossier)
    sortie = dossier / "audit_p2"
    sortie.mkdir(exist_ok=True)
    table, image, zones, profil = bilan_ndvi(arr, dossier / "ndvi.tif", sortie / "ndvi_casa.tif")
    resultat = comparer(table, espaces, grille)
    resultat.to_csv(sortie / "audit_p2.csv", sep=";", decimal=",", encoding="utf-8-sig", float_format="%.5f")
    colonnes = ["nom", "ndvi_sup_0.3_pct", "proximite_tous_pct", "proximite_parcs_jardins_pct", "ecart_points"]
    print(resultat[colonnes].round(2).to_string(index=False))
    print("Résultats de contrôle :", sortie)
    analyser_otsu(dossier, table, image, zones, profil, espaces)
    return resultat


if __name__ == "__main__":
    try:
        main()
    except (ValueError, FileNotFoundError, PermissionError) as erreur:
        raise SystemExit(str(erreur)) from None
