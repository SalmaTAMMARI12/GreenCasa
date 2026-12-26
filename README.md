# GreenCasa

**Où créer en priorité de nouveaux espaces verts à Casablanca ?**

Pipeline de données géospatiales qui mesure la végétation et l'accessibilité aux parcs dans les 16 arrondissements de Casablanca, puis les classe par un score de priorité.

## Résultats

Les arrondissements les plus prioritaires sont **Moulay Rachid, Mers Sultan et Hay Mohammadi**.

![Carte du score de priorité](docs/cartes/score_priorite.png)

| Indicateur | Définition | Carte |
|---|---|---|
| Parcs par habitant | m² d'espaces verts publics par habitant | [voir](docs/cartes/parcs_par_habitant.png) |
| Végétation | part des pixels avec NDVI > 0,30 | [voir](docs/cartes/vegetation.png) |
| Accessibilité | population à moins de 300 m d'un parc de 0,5 ha ou plus | [voir](docs/cartes/accessibilite.png) |
| Score de priorité | 40 % accessibilité, 30 % végétation, 30 % parcs | [voir](docs/cartes/score_priorite.png) |

## Architecture

<img width="1400" height="874" alt="image" src="https://github.com/user-attachments/assets/015fdcbc-0252-4d7e-b80f-beefdb766efe" />

## Technologies

| Besoin | Outils |
|---|---|
| Traitement | Python, GeoPandas, rasterio, scikit-learn |
| Qualité | Pandera |
| Stockage | MinIO, PostgreSQL / PostGIS |
| Orchestration | Apache Airflow |
| Diffusion | GeoServer (WMS/WFS), Leaflet |
| Web sémantique | RDFLib, Apache Jena Fuseki, GeoSPARQL |

## Démarrage rapide

Placer d'abord les 6 fichiers sources dans `data/input/`.

```bash
python -m venv .venv
source .venv/bin/activate          # Git Bash sous Windows : source .venv/Scripts/activate
pip install -r requirements.txt
export PYTHONPATH=src
python -m greencasa.pipeline       # Bronze, Silver, Gold, RDF
python -m pytest                   # tests
```

Publication et cartes :

```bash
docker compose up -d postgis minio geoserver fuseki
python -m greencasa.load_postgis           # schéma analytics
python docs/cartes/publier_geoserver.py    # WMS / WFS
python docs/cartes/faire_cartes.py         # 4 cartes PNG
python -m http.server 8000                 # carte web : http://localhost:8000/web/
```

Si un PostgreSQL local occupe déjà le port 5432, publier le conteneur sur un autre port et adapter `DATABASE_URL`.

## Données et sources

Les 6 fichiers sont disponibles sur [Google Drive](https://drive.google.com/drive/folders/1ea4yGvwHp-WPzJ66AHrkWDVbR3c34Dyx?usp=sharing). Les télécharger dans `data/input/`.

| Fichier | Description | Source | Zone | Format | Date des données |
|---|---|---|---|---|---|
| `limites_osm.geojson` | Limites des arrondissements | [OpenStreetMap](https://www.openstreetmap.org) (ODbL) | Casablanca | GeoJSON | extrait le 10/12/2026 |
| `parcs_osm.geojson` | Parcs et espaces verts | [OpenStreetMap](https://www.openstreetmap.org) (ODbL) | Casablanca | GeoJSON | extrait le 10/12/2026 |
| `population_hcp.csv` | Population par arrondissement | [HCP, RGPH 2024](https://www.hcp.ma) | Casablanca | CSV | 2024 |
| `sentinel2_B04.tiff` | Bande rouge, 10 m | [Copernicus Sentinel-2 L2A](https://dataspace.copernicus.eu) | Casablanca | GeoTIFF | 10/04/2024 |
| `sentinel2_B08.tiff` | Bande proche infrarouge, 10 m | [Copernicus Sentinel-2 L2A](https://dataspace.copernicus.eu) | Casablanca | GeoTIFF | 10/04/2024 |
| `worldpop_mar_2024_100m.tif` | Population en grille, 100 m | [WorldPop R2025A](https://hub.worldpop.org) (CC BY 4.0) | Maroc | GeoTIFF | 2024 |

## Végétation à Casablanca — NDVI et classification

**Responsable P2 · Wissal Mahboub**

Sur l’image Sentinel-2 du 10 avril 2024, **30,16 % des 1 152 063 pixels valides** des 16 arrondissements dépassent le seuil de végétation retenu. Pour chaque arrondissement, l’indicateur `veg_pct` rapporte le nombre de pixels où `NDVI > 0,30` au nombre de pixels valides dans son périmètre. Les pixels hors zone ou sans données sont exclus.

### Choix du seuil

Le NDVI se calcule avec la bande rouge B04 et le proche infrarouge B08 selon la formule `(B08 - B04) / (B08 + B04)`. Sur 25 points de contrôle distincts des échantillons IA, le seuil de 0,30 obtient un score F1 de 0,7692, contre 0,6250 pour 0,20 et 0,6667 pour 0,40. Le seuil automatique d’Otsu (environ 0,2967) donne les mêmes décisions sur ces 25 points. GreenCasa conserve donc le seuil fixe de 0,30 pour la carte et les indicateurs.

### Comparaison avec Random Forest

Les 202 points annotés sous QGIS comprennent 181 points de classe « autre » et 21 de classe « végétation ». Les modèles utilisent B04, B08 et le NDVI. Parmi six stratégies, la validation croisée à cinq plis sur les 141 points d’entraînement a retenu Random Forest avec SMOTE. Le rééquilibrage s’applique uniquement aux données d’apprentissage.

Les trois méthodes sont évaluées sur les mêmes 61 points de test. La classe positive est la végétation.

| Méthode | Précision | Rappel | F1 | Part des pixels classés végétation sur toute la zone |
|---|---:|---:|---:|---:|
| NDVI > 0,30 | 0,2381 | 0,8333 | 0,3704 | 30,16 % |
| Otsu | 0,2381 | 0,8333 | 0,3704 | 30,56 % |
| Random Forest avec SMOTE | 0,1667 | 0,1667 | 0,1667 | 22,53 % |

Le seuil de 0,30 détecte 5 des 6 points végétalisés du test, avec 16 faux positifs. La forêt avec SMOTE en détecte 1, avec 5 faux positifs. Ces résultats restent exploratoires en raison du déséquilibre des classes, du faible nombre de points végétalisés dans le test et des dates de référence incomplètes.

### Reproduire l’analyse

Après le démarrage rapide, ouvrir un terminal à la racine du dépôt avec l’environnement virtuel activé. Sous PowerShell, définir `$env:PYTHONPATH = "src"`. Les six fichiers sources suffisent pour calculer le NDVI et comparer les seuils à l’échelle de la ville.

```bash
python -m greencasa.audit_p2
```

Pour reproduire la validation et l’entraînement, récupérer également les deux GeoPackages annotés auprès de l’équipe et les placer dans `data/silver/` sous les noms `controle.gpkg` et `echantillons.gpkg`. Les commandes suivantes régénèrent les résultats locaux.

```bash
python -m greencasa.ai verifier
python -m greencasa.ai comparer
python -m greencasa.ai equilibrage
python -m greencasa.classer_image
python -m greencasa.figure_vegetation
```

| Sortie locale | Contenu |
|---|---|
| `data/silver/ndvi.tif` | Indice de végétation continu |
| `data/silver/otsu/arrondissements.csv` | Comparaison des seuils par arrondissement |
| `data/silver/ia/comparaison_equilibrage.csv` | Métriques et effectifs des matrices de confusion |
| `data/silver/vegetation_rf.tif` | Classification expérimentale, avec 0 pour autre, 1 pour végétation et 255 pour les pixels sans données |
| `data/silver/ia/image_ndvi_classification.png` | Figure comparant la bande rouge, le NDVI et la classification |

## Services Docker (usage local)

| Service | Adresse | Identifiants |
|---|---|---|
| PostGIS | `localhost:5432` | greencasa / greencasa |
| MinIO | http://localhost:9001 | minioadmin / minioadmin |
| GeoServer | http://localhost:8080/geoserver/web/ | admin / geoserver |
| Fuseki | http://localhost:3030 | admin / fuseki |
| Airflow (DAG `greencasa`) | http://localhost:8081 | admin / mot de passe généré au démarrage |

## Serveur GeoSPARQL

Télécharger `jena-fuseki-geosparql-5.6.0.jar` (Maven Central). Il utilise le même port que le service Fuseki, à arrêter avant.

```bash
java -jar jena-fuseki-geosparql-5.6.0.jar -rf data/gold/greencasa.ttl -i -d greencasa
python sparql/requete_geosparql.py sparql/parcs_dans_arrondissement.rq
```

## Structure

| Dossier | Rôle |
|---|---|
| `src/greencasa/` | ingestion, qualité, transformation, IA, indicateurs, RDF |
| `sql/` | schéma PostGIS et calcul des indicateurs |
| `dags/` | DAG Airflow |
| `docs/` | cartes et scripts de publication |
| `ontologie/`, `sparql/` | ontologie et requêtes |
| `web/` | carte Leaflet |
| `data/` | couches Bronze, Silver, Gold (non versionnées) |
| `tests/` | tests automatiques |

## Limites

- Accessibilité calculée à vol d'oiseau, sans le réseau routier.
- Une seule image Sentinel-2 (avril 2024), à 10 m par pixel.
- Parcs issus d'OpenStreetMap, possiblement incomplets.
- Pondérations du score choisies par l'équipe.

## Équipe

- Salma Tammari
- Hiba Hamdouni
- Wissal Mahboub
- Assmaa El Hidani
