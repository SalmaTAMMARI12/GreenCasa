# GreenCasa

Pipeline de données géospatiales pour mesurer la végétation et l'accessibilité aux espaces verts
dans les 16 arrondissements de Casablanca, et identifier les zones prioritaires.

<img width="1400" height="874" alt="image" src="https://github.com/user-attachments/assets/015fdcbc-0252-4d7e-b80f-beefdb766efe" />


## Démarrage rapide

```bash
Placer les 6 fichiers sources dans data/input/
python -m venv .venv && source .venv/bin/activate        
pip install -r requirements.txt
export PYTHONPATH=src                                    
python -m greencasa.pipeline                              
python -m pytest                                        
python -m http.server 8000                  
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
| `limites_osm.geojson` | Limites des arrondissements | [OpenStreetMap](https://www.openstreetmap.org) (ODbL) | Casablanca | GeoJSON | extrait le -- |
| `parcs_osm.geojson` | Parcs et espaces verts | [OpenStreetMap](https://www.openstreetmap.org) (ODbL) | Casablanca | GeoJSON | extrait le -- |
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
