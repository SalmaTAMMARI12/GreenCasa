"""Etape 5 : chargement de Silver dans PostGIS (schema staging) puis calcul SQL (schema analytics)."""
import geopandas as gpd
from sqlalchemy import create_engine, text
from .config import SILVER, DATABASE_URL, ROOT


def run_sql_file(engine, name):
    sql = (ROOT / "sql" / name).read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.execute(text(sql))


def load_staging(silver=SILVER, url=DATABASE_URL):
    engine = create_engine(url)
    run_sql_file(engine, "01_schema.sql")
    for layer, table in (("arrondissements", "arrondissements"), ("parcs", "parcs"), ("pop_grid", "pop_grid")):
        g = gpd.read_file(silver / "silver.gpkg", layer=layer)
        g.columns = [c.replace("@", "") for c in g.columns]
        g.to_postgis(table, engine, schema="staging", if_exists="replace", index=False)
    with engine.begin() as conn:
        for t in ("arrondissements", "parcs", "pop_grid"):
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS {t}_gix ON staging.{t} USING GIST (geometry)"))
    return engine


def build_analytics(engine, veg_pct_by_id: dict):
    """Charge le % de vegetation (calcule sur le raster) puis execute le SQL d'analyse."""
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS staging.vegetation"))
        conn.execute(text("CREATE TABLE staging.vegetation (osm_relation_id bigint PRIMARY KEY, veg_pct double precision)"))
        for k, v in veg_pct_by_id.items():
            conn.execute(text("INSERT INTO staging.vegetation VALUES (:k, :v)"), {"k": int(k), "v": float(v)})
    run_sql_file(engine, "03_analytics.sql")


def run():
    """Chargement + analyses SQL. Le % de vegetation vient de data/gold/indicateurs.csv (etape raster)."""
    import pandas as pd
    from .config import GOLD
    veg = pd.read_csv(GOLD / "indicateurs.csv").set_index("osm_relation_id")["veg_pct"].to_dict()
    engine = load_staging()
    build_analytics(engine, veg)
    return engine


if __name__ == "__main__":
    run()
    print("Table analytics.indicateurs creee.")
