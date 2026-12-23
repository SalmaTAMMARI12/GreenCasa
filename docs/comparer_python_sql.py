"""Compare les indicateurs calcules en Python (gold) et en SQL (PostGIS)."""
import pandas as pd
from sqlalchemy import create_engine

from greencasa.config import GOLD, DATABASE_URL

COLONNES = ["parcs_m2", "parcs_m2_hab", "veg_pct", "veg_m2_hab",
            "acces_pct", "score_priorite", "habitants_sans_acces"]
TOLERANCE = 1e-6   # ecart relatif accepte

python = pd.read_csv(GOLD / "indicateurs.csv").set_index("osm_relation_id")[COLONNES]
sql = pd.read_sql("SELECT * FROM analytics.indicateurs",
                  create_engine(DATABASE_URL)).set_index("osm_relation_id")[COLONNES]
sql = sql.astype(float)

if set(python.index) != set(sql.index):
    raise SystemExit("ERREUR : les arrondissements different entre Python et SQL.")
sql = sql.loc[python.index]

ecart = (python - sql).abs()
relatif = ecart / python.abs().clip(lower=1)

print(f"Arrondissements compares : {len(python)}\n")
print(f"{'indicateur':<22}{'ecart max':>12}{'resultat':>10}")
for c in COLONNES:
    ok = relatif[c].max() <= TOLERANCE      # une valeur manquante donne un echec
    ok = ok and not relatif[c].isna().any()
    print(f"{c:<22}{ecart[c].max():>12.2e}{'OK' if ok else 'ECART':>10}")

conforme = bool((relatif <= TOLERANCE).all().all())
print("\nPython et SQL concordent." if conforme else "\nAttention : des ecarts depassent la tolerance.")
