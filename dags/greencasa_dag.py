"""DAG Airflow : orchestre le pipeline GreenCasa. Chaque etape est une tache relancable."""
from datetime import datetime
from airflow import DAG
from airflow.operators.python import PythonOperator

from greencasa.ingestion import ingest, latest_bronze
from greencasa.quality import run_quality
from greencasa.transform import run_transform
from greencasa.indicators import compute_indicators
from greencasa.rdf_export import export
from greencasa.lake import push_layer


def _quality():
    return run_quality(latest_bronze())


def _transform():
    return run_transform(latest_bronze())


with DAG(
    dag_id="greencasa",
    start_date=datetime(2026, 12, 1),
    schedule=None,            # lancement a la demande (batch) ; remplacer par "@monthly" si besoin
    catchup=False,
    default_args={"retries": 2},
    tags=["sig", "greencasa"],
) as dag:
    t_ingest = PythonOperator(task_id="ingestion_bronze", python_callable=ingest)
    t_bronze = PythonOperator(task_id="push_bronze", python_callable=push_layer, op_args=["bronze"])
    t_quality = PythonOperator(task_id="qualite", python_callable=_quality)
    t_transform = PythonOperator(task_id="transformation_silver", python_callable=_transform)
    t_silver = PythonOperator(task_id="push_silver", python_callable=push_layer, op_args=["silver"])
    t_gold = PythonOperator(task_id="indicateurs_gold", python_callable=compute_indicators)
    t_rdf = PythonOperator(task_id="export_rdf", python_callable=export)
    t_push_gold = PythonOperator(task_id="push_gold", python_callable=push_layer, op_args=["gold"])

    t_ingest >> t_bronze >> t_quality >> t_transform >> t_silver >> t_gold >> t_rdf >> t_push_gold
