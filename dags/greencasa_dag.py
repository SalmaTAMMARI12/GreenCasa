"""DAG Airflow : orchestre le pipeline GreenCasa. Chaque etape est une tache relancable.

Les taches s'executent dans un environnement Python separe (voir docker-compose.override.yml),
pour que les bibliotheques du projet n'entrent pas en conflit avec celles d'Airflow.
"""
from datetime import datetime, timedelta
from airflow import DAG
from airflow.operators.bash import BashOperator

PYTHON = "/home/airflow/greencasa-venv/bin/python"


def etape(task_id, code):
    """Tache qui execute du code Python du projet."""
    return BashOperator(task_id=task_id, bash_command=f'{PYTHON} -c "{code}"')


def push(task_id, couche):
    return etape(task_id, f"from greencasa.lake import push_layer; print(push_layer('{couche}'))")


with DAG(
    dag_id="greencasa",
    start_date=datetime(2026, 12, 1),
    schedule=None,            # lancement a la demande (batch)
    catchup=False,
    default_args={"retries": 1, "retry_delay": timedelta(seconds=30)},
    tags=["sig", "greencasa"],
) as dag:
    t_ingest = etape("ingestion_bronze", "from greencasa.ingestion import ingest; print(ingest())")
    t_bronze = push("push_bronze", "bronze")
    t_quality = etape("qualite", "from greencasa.ingestion import latest_bronze; "
                      "from greencasa.quality import run_quality; print(run_quality(latest_bronze()))")
    t_transform = etape("transformation_silver", "from greencasa.ingestion import latest_bronze; "
                        "from greencasa.transform import run_transform; print(run_transform(latest_bronze()))")
    t_silver = push("push_silver", "silver")
    t_gold = etape("indicateurs_gold",
                   "from greencasa.indicators import compute_indicators; print(len(compute_indicators()))")
    t_postgis = etape("chargement_postgis", "from greencasa.load_postgis import run; run()")
    t_rdf = etape("export_rdf", "from greencasa.rdf_export import export; print(export())")
    t_push_gold = push("push_gold", "gold")

    t_ingest >> t_bronze >> t_quality >> t_transform >> t_silver >> t_gold
    t_gold >> t_postgis >> t_rdf >> t_push_gold
