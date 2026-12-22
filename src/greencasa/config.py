"""Configuration centrale : chemins, projections, seuils et description des sources."""
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("GREENCASA_DATA", ROOT / "data"))
INPUT, BRONZE, SILVER, GOLD, REJECTS = (DATA / d for d in ("input", "bronze", "silver", "gold", "rejects"))

CRS_GEO = "EPSG:4326"        # WGS 84 : stockage et echange
CRS_METRIC = "EPSG:32629"    # UTM 29N : calcul des surfaces et des distances en metres

NDVI_THRESHOLD = 0.3         # seuil de vegetation, a calibrer visuellement
PARK_MIN_AREA_M2 = 5000      # 0,5 ha : seuil de l'OMS pour un espace vert
ACCESS_DISTANCE_M = 300      # distance a vol d'oiseau recommandee par l'OMS

EXPECTED_ARRONDISSEMENTS = 16
EXPECTED_POP_TOTAL = 3_215_935   # somme HCP RGPH 2024 des 16 arrondissements

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg2://greencasa:greencasa@localhost:5432/greencasa"
)

# Nom attendu dans data/input/ -> metadonnees de provenance (a conserver dans Bronze)
SOURCES = {
    "limites_osm": {"file": "limites_osm.geojson", "source": "OpenStreetMap (Overpass)", "licence": "ODbL"},
    "parcs_osm": {"file": "parcs_osm.geojson", "source": "OpenStreetMap (Overpass)", "licence": "ODbL"},
    "population_hcp": {"file": "population_hcp.csv", "source": "HCP, RGPH 2024", "licence": "donnees publiques HCP"},
    "sentinel2_b04": {"file": "sentinel2_B04.tiff", "source": "Copernicus Sentinel-2 L2A", "licence": "Copernicus (libre)"},
    "sentinel2_b08": {"file": "sentinel2_B08.tiff", "source": "Copernicus Sentinel-2 L2A", "licence": "Copernicus (libre)"},
    "worldpop": {"file": "worldpop_mar_2024_100m.tif", "source": "WorldPop 2025 R2025A", "licence": "CC BY 4.0"},
}
