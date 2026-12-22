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
python -m venv .venv && source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -r requirements.txt
# 1. Placer les 6 fichiers sources dans data/input/ avec ces noms exacts :
#    limites_osm.geojson, parcs_osm.geojson, population_hcp.csv,
#    sentinel2_B04.tiff, sentinel2_B08.tiff, worldpop_mar_2024_100m.tif
export PYTHONPATH=src                                     # Windows : set PYTHONPATH=src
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

## Sources et licences

OpenStreetMap (ODbL), HCP RGPH 2024, Copernicus Sentinel-2 L2A (10 avril 2024), WorldPop R2025A (CC BY 4.0).
