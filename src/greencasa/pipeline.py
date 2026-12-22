"""Enchaine toutes les etapes sans Airflow : python -m greencasa.pipeline"""
from .ingestion import ingest, latest_bronze
from .quality import run_quality
from .transform import run_transform
from .indicators import compute_indicators
from .rdf_export import export


def main():
    ingest()
    bronze = latest_bronze()
    print("Qualite   :", run_quality(bronze))
    print("Silver    :", run_transform(bronze))
    arr = compute_indicators()
    print("Gold      :", len(arr), "arrondissements")
    print("RDF       :", export())


if __name__ == "__main__":
    main()
