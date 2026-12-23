from pathlib import Path
import numpy as np
import rasterio
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap, LinearSegmentedColormap
from matplotlib.patches import Rectangle
from matplotlib.lines import Line2D


def projet():
    dossier = Path(__file__).resolve().parent
    for p in (Path.cwd(), dossier, *dossier.parents):
        if (p / "data" / "silver" / "audit_p2" / "ndvi_casa.tif").is_file():
            return p
    raise ValueError("Exécute la commande depuis la racine du projet GreenCasa.")


def nombre(x):
    return f"{x:,}".replace(",", " ")


def pourcent(x):
    return f"{x:.2f}".replace(".", ",") + " %"


def figure(racine, fichier_rf=None, dossier=None):
    data = racine / "data"
    silver = data / "silver"
    dossier = dossier or silver / "ia"
    rouge = data / "bronze" / "2026-12-22" / "sentinel2_B04.tiff"
    indice = silver / "audit_p2" / "ndvi_casa.tif"
    foret = fichier_rf or silver / "vegetation_rf.tif"
    for p in (rouge, indice, foret):
        if not p.is_file():
            raise FileNotFoundError(f"Fichier introuvable : {p}")

    with rasterio.open(rouge) as b04, rasterio.open(indice) as nd, rasterio.open(foret) as rf:
        if not nd.crs or nd.crs.to_epsg() != 4326:
            raise ValueError("La grille EPSG:4326 du projet est attendue.")
        for src in (b04, rf):
            if (src.shape, src.crs, src.transform) != (nd.shape, nd.crs, nd.transform):
                raise ValueError(f"Grille incompatible : {src.name}")
        d = nd.read(1, masked=True).astype("float32").filled(np.nan)
        b = b04.read(1, masked=True).astype("float32").filled(np.nan)
        v = rf.read(1)
        ok = np.isfinite(d)
        if rf.nodata != 255 or not np.array_equal(rf.read_masks(1) > 0, ok):
            raise ValueError("Le masque du Random Forest diffère de celui du NDVI.")
        if not np.isin(v[ok], [0, 1]).all() or not np.isfinite(b[ok]).all() or not ok.any():
            raise ValueError("Valeurs ou classes invalides.")
        lat = (nd.bounds.top + nd.bounds.bottom) / 2
        aspect = abs(nd.transform.e / nd.transform.a) / np.cos(np.deg2rad(lat))

    n = int(ok.sum())
    seuil = (d > np.float32(.30)) & ok
    veg = (v == 1) & ok
    ns, nv = int(seuil.sum()), int(veg.sum())
    taux_s, taux_v = 100 * ns / n, 100 * nv / n
    commun = int((seuil & veg).sum())
    print("Pixels valides :", nombre(n))
    print("NDVI > 0,30 :", nombre(ns), "|", pourcent(taux_s))
    print("Random Forest :", nombre(nv), "|", pourcent(taux_v))
    print("Végétation selon les deux méthodes :", nombre(commun))
    print("Végétation selon le NDVI seul :", nombre(ns - commun))
    print("Végétation selon le RF seul :", nombre(nv - commun))
    print("Pixels classés différemment :", nombre(ns + nv - 2 * commun))
    if (n, ns, nv) != (1152063, 347479, 259508):
        print("Attention : les effectifs diffèrent de ceux de la dernière exécution de Wissal.")

    yy, xx = np.where(ok)
    cadrage = (slice(max(0, yy.min()-24), yy.max()+25), slice(max(0, xx.min()-24), xx.max()+25))
    b[~ok] = np.nan
    bas, haut = np.nanpercentile(b, (2, 98))
    fond = "#f2f6f4"
    encre = "#15392f"
    vert = "#08745b"
    gris = "#465f58"
    autre = "#d1d9d4"
    couleur = "#00734e"
    palette = LinearSegmentedColormap.from_list("ndvi",[
        (0, "#93402c"), (0.25, "#db9864"), (0.5, "#f3e6ae"),
        (0.7, "#9acc94"), (1, "#056147")])
    fig = plt.figure(figsize=(16, 7.2), facecolor="white")
    def texte(x, y, mot, taille, gras=False, c=encre, **kwargs):
        fig.text(x, y, mot, fontsize=taille, family="DejaVu Sans", color=c,
                 weight="bold" if gras else "normal", **kwargs)
    def trait(y, ep, c):
        fig.add_artist(Line2D([.035,.965],[y,y], transform=fig.transFigure, lw=ep, color=c))
    trait(.965, 4, vert)
    texte(.035,.913,"GREENCASA    /    TÉLÉDÉTECTION",11,True,vert)
    texte(.965,.913,"CASABLANCA    •    10 AVRIL 2024",11,True,vert,ha="right")
    texte(.035,.837,"La végétation à Casablanca vue par Sentinel-2",24,True)
    texte(.035,.789,f"Même emprise sur les trois vues   •   16 arrondissements   •   {nombre(n)} pixels valides",13,c=gris)
    gauche = [.035, .350, .665]
    largeur = .300
    titres = ["Bande rouge B04", "Indice NDVI", "Classification Random Forest"]
    couches = [(b, "gray", bas, haut), (d, palette, -.3, .9),
               (np.ma.array(v, mask=~ok), ListedColormap([autre,couleur]), 0, 1)]
    images = []
    for k,(x,(z,cmap,mini,maxi)) in enumerate(zip(gauche,couches)):
        texte(x,.699,f"0{k+1}",12,True,vert)
        texte(x+.029,.699,titres[k],13,True)
        fig.add_artist(Rectangle((x,.278),largeur,.389,transform=fig.transFigure,facecolor=fond,zorder=-1))
        ax = fig.add_axes([x+.003,.28,largeur-.006,.385])
        im = ax.imshow(z[cadrage], cmap=cmap, vmin=mini, vmax=maxi, aspect=aspect,
                       interpolation="nearest", origin="upper")
        ax.set_axis_off()
        images.append(im)
    for k in (0,1):
        x = gauche[k]
        cb = fig.colorbar(images[k], cax=fig.add_axes([x+.015,.238,largeur-.030,.014]), orientation="horizontal")
        cb.outline.set_visible(False)
        cb.ax.tick_params(length=2, pad=4, labelsize=9, colors=gris)
        if k == 0:
            cb.set_ticks([bas,haut],labels=["Faible","Forte"])
        else:
            cb.set_ticks([-.3,0,.3,.6,.9],labels=["−0,3","0","0,3","0,6","0,9"])
    for x,c,leg in [(.682,couleur,"Végétation"),(.833,autre,"Autre")]:
        fig.add_artist(Rectangle((x,.222),.015,.030,transform=fig.transFigure,facecolor=c))
        texte(x+.022,.227,leg,11)
    texte(.035,.139,"Réflectance en niveaux de gris",12,True)
    texte(.350,.139,f"NDVI > 0,30     {pourcent(taux_s)}",13,True,vert)
    texte(.665,.139,f"Végétation prédite     {pourcent(taux_v)}",13,True,vert)
    trait(.104,1,"#bdd2ca")
    texte(.035,.066,"Les pourcentages indiquent la part des pixels classés comme végétation. Le fond extérieur est exclu du calcul.",10,c=gris)
    texte(.035,.027,"Wissal Mahboub   •   GreenCasa   •   Copernicus Sentinel-2 L2A   •   Limites © contributeurs OpenStreetMap, ODbL",9,c=gris)
    dossier.mkdir(parents=True, exist_ok=True)
    for ext in ("png","pdf"):
        dest = dossier / ("image_ndvi_classification." + ext)
        fig.savefig(dest, dpi=300, facecolor="white")
        print("Figure enregistrée :", dest)
    plt.close(fig)


if __name__ == "__main__":
    try:
        figure(projet())
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None
