# GreenCasa

Pipeline de données géospatiales pour mesurer la végétation et l'accessibilité aux espaces verts
dans les 16 arrondissements de Casablanca, et identifier les zones prioritaires.

```mermaid
flowchart TD
  S[Sources : OSM, HCP, Sentinel-2, WorldPop] --> I[Ingestion batch Python]
  I --> B[(Bronze : données brutes)]
  B --> Q[Qualité : Pandera, rasterio]
  Q --> T[Transformation : NDVI, IA]
  T --> SV[(Silver : nettoyé)]
  SV --> PG[(PostGIS : staging)]
  PG --> A[Analyses SQL]
  A --> G[(analytics : Gold)]
  G --> GS[GeoServer WMS/WFS]
  G --> RDF[RDF + Fuseki GeoSPARQL]
  G --> M[Cartes QGIS et Leaflet]
  AF[[Airflow]] -.orchestre.-> I
```

## Démarrage rapide

```bash
python -m venv .venv && source .venv/bin/activate        # Git Bash : source .venv/Scripts/activate
pip install -r requirements.txt
# 1. Placer les 6 fichiers sources dans data/input/ avec ces noms exacts :
#    limites_osm.geojson, parcs_osm.geojson, population_hcp.csv,
#    sentinel2_B04.tiff, sentinel2_B08.tiff, worldpop_mar_2024_100m.tif
export PYTHONPATH=src                                     # Git Bash aussi ; cmd : set PYTHONPATH=src
python -m greencasa.pipeline                              # Bronze -> Silver -> Gold -> RDF
python -m pytest                                          # tests
python -m http.server 8000                                # puis http://localhost:8000/web/
```

PostGIS (étape SQL) : `docker compose up -d postgis`, puis voir `src/greencasa/load_postgis.py`
et `sql/03_analytics.sql`.

## Structure

| Dossier | Rôle |
|---|---|
| `src/greencasa/` | code Python : ingestion, qualité, transformation, IA, indicateurs, RDF |
| `sql/` | schéma PostGIS et calcul des indicateurs |
| `dags/` | DAG Airflow |
| `web/` | carte Leaflet |
| `data/` | couches Bronze, Silver, Gold (non versionnées) |
| `tests/` | tests automatiques |

## Données et sources

Les 6 fichiers sont disponibles sur [Google Drive](https://drive.google.com/drive/folders/1ea4yGvwHp-WPzJ66AHrkWDVbR3c34Dyx?usp=sharing). Les télécharger dans `data/input/`.

| Fichier | Description | Source | Zone | Format | Date des données |
|---|---|---|---|---|---|
| `limites_osm.geojson` | Limites des arrondissements | [OpenStreetMap](https://www.openstreetmap.org) (ODbL) | Casablanca | GeoJSON | extrait le JJ/MM/AAAA |
| `parcs_osm.geojson` | Parcs et espaces verts | [OpenStreetMap](https://www.openstreetmap.org) (ODbL) | Casablanca | GeoJSON | extrait le JJ/MM/AAAA |
| `population_hcp.csv` | Population par arrondissement | [HCP, RGPH 2024](https://www.hcp.ma) | Casablanca | CSV | 2024 |
| `sentinel2_B04.tiff` | Bande rouge, 10 m | [Copernicus Sentinel-2 L2A](https://dataspace.copernicus.eu) | Casablanca | GeoTIFF | 10/04/2024 |
| `sentinel2_B08.tiff` | Bande proche infrarouge, 10 m | [Copernicus Sentinel-2 L2A](https://dataspace.copernicus.eu) | Casablanca | GeoTIFF | 10/04/2024 |
| `worldpop_mar_2024_100m.tif` | Population en grille, 100 m | [WorldPop R2025A](https://hub.worldpop.org) (CC BY 4.0) | Maroc | GeoTIFF | 2024 |

## Services Docker (usage local)

`docker compose up -d postgis minio geoserver`

| Service | Adresse | Identifiants |
|---|---|---|
| PostGIS | `localhost:5432` | greencasa / greencasa |
| MinIO | http://localhost:9001 | minioadmin / minioadmin |
| GeoServer | http://localhost:8080/geoserver/web/ | admin / geoserver |

## Équipe

Projet réalisé par :

- Salma Tammari
- Hiba Hamdouni
- Wissal Mahboub
- Assmaa El Hidani