"""Genere les 4 cartes du projet GreenCasa (PNG), avec la meme mise en page.

Depuis la racine du depot, apres le pipeline :
    python docs/cartes/faire_cartes.py
Entree : data/gold/indicateurs.geojson      Sortie : docs/cartes/*.png
"""
import sys
from datetime import date
from pathlib import Path

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch, Rectangle

ENTREE = Path("data/gold/indicateurs.geojson")
SORTIE = Path("docs/cartes")
AUTEURS = "Salma Tammari, Hiba Hamdouni, Wissal Mahboub, Assmaa El Hidani"
SOURCES = "OpenStreetMap (ODbL), HCP RGPH 2024, Sentinel-2 L2A (10/04/2024), WorldPop R2025A"

# (fichier, colonne, titre, titre de legende, palette, decimales)
CARTES = [
    ("parcs_par_habitant", "parcs_m2_hab", "Espaces verts publics par habitant", "m² par habitant", "Greens", 2),
    ("accessibilite", "acces_pct", "Population à moins de 300 m d'un parc de 0,5 ha ou plus", "% de la population", "Greens", 1),
    ("vegetation", "veg_pct", "Couverture végétale (NDVI > 0,3)", "% des pixels", "Greens", 1),
    ("score_priorite", "score_priorite", "Score de priorité pour de nouveaux espaces verts", "score (1 = très prioritaire)", "Reds", 2),
]


def barre_echelle(ax):
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    longueur = max([v for v in (1000, 2000, 5000, 10000) if v <= (x1 - x0) / 4], default=1000)
    x, y, h = x0 + 0.04 * (x1 - x0), y0 + 0.04 * (y1 - y0), 0.008 * (y1 - y0)
    for i, couleur in enumerate(("black", "white")):
        ax.add_patch(Rectangle((x + i * longueur / 2, y), longueur / 2, h, fc=couleur, ec="black", lw=0.8))
    for dx, texte in ((0, "0"), (longueur, f"{longueur // 1000} km")):
        ax.text(x + dx, y + 2 * h, texte, ha="center", va="bottom", fontsize=8)


def carte(gdf, fichier, colonne, titre, legende, palette, dec):
    valeurs = gdf[colonne].astype(float)
    bornes = np.unique(np.quantile(valeurs.dropna(), np.linspace(0, 1, 6)))
    n = max(len(bornes) - 1, 1)
    couleurs = [matplotlib.colormaps[palette](v) for v in np.linspace(0.15, 0.9, n)]
    classes = np.clip(np.searchsorted(bornes, valeurs, side="left") - 1, 0, n - 1)
    teintes = [couleurs[c] if np.isfinite(v) else (0.8, 0.8, 0.8, 1) for c, v in zip(classes, valeurs)]

    fig = plt.figure(figsize=(11.7, 8.3))
    ax = fig.add_axes([0.02, 0.09, 0.68, 0.82])
    gdf.plot(ax=ax, color=teintes, edgecolor="#333333", linewidth=0.7)
    ax.set_aspect("equal")
    ax.margins(0.08)
    for i, geom in enumerate(gdf.geometry, start=1):
        p = geom.representative_point()
        ax.text(p.x, p.y, str(i), ha="center", va="center", fontsize=8,
                bbox=dict(boxstyle="circle,pad=0.2", fc="white", ec="#333333", lw=0.5))
    ax.set_axis_off()
    barre_echelle(ax)
    ax.annotate("N", xy=(0.96, 0.97), xytext=(0.96, 0.88), xycoords="axes fraction", ha="center",
                fontsize=13, fontweight="bold", arrowprops=dict(arrowstyle="-|>", color="black", lw=1.5))

    fig.suptitle(f"Casablanca : {titre}", fontsize=15, fontweight="bold", y=0.965)

    mini = [bornes[i] for i in range(n)]
    maxi = [bornes[min(i + 1, len(bornes) - 1)] for i in range(n)]
    cases = [Patch(fc=c, ec="#333333", label=f"{a:.{dec}f} à {b:.{dec}f}".replace(".", ","))
             for c, a, b in zip(couleurs, mini, maxi)]
    fig.legend(handles=cases, title=f"{legende}\n(classes en quantiles)", loc="upper left",
               bbox_to_anchor=(0.72, 0.90), frameon=False, alignment="left")

    liste = "\n".join(f"{i:>2}. {nom}" for i, nom in enumerate(gdf["nom"], start=1))
    fig.text(0.725, 0.62, "Arrondissements", fontsize=10, fontweight="bold", va="top")
    fig.text(0.725, 0.59, liste, fontsize=9, va="top", linespacing=1.55)

    fig.text(0.02, 0.045, f"Sources : {SOURCES}. Projection : UTM 29N (EPSG:32629).", fontsize=8)
    fig.text(0.02, 0.02, f"Auteurs : {AUTEURS}. Date : {date.today():%d/%m/%Y}.", fontsize=8)
    fig.savefig(SORTIE / f"{fichier}.png", dpi=200)
    plt.close(fig)


def main():
    if not ENTREE.exists():
        sys.exit(f"Fichier introuvable : {ENTREE}. Lance d'abord : python -m greencasa.pipeline")
    gdf = gpd.read_file(ENTREE).to_crs("EPSG:32629").sort_values("nom").reset_index(drop=True)
    SORTIE.mkdir(parents=True, exist_ok=True)
    for definition in CARTES:
        carte(gdf, *definition)
        print("OK", SORTIE / f"{definition[0]}.png")


if __name__ == "__main__":
    main()
