"""Synchronisation des couches Bronze / Silver / Gold avec le lac MinIO (compatible S3)."""
import os
from pathlib import Path
from minio import Minio
from .config import DATA


def client():
    return Minio(os.environ.get("MINIO_ENDPOINT", "localhost:9000"),
                 access_key=os.environ.get("MINIO_USER", "minioadmin"),
                 secret_key=os.environ.get("MINIO_PASSWORD", "minioadmin"), secure=False)


def push_layer(layer: str, bucket: str = "greencasa"):
    """Envoie data/<layer>/ vers le bucket (ex. push_layer('silver'))."""
    c = client()
    if not c.bucket_exists(bucket):
        c.make_bucket(bucket)
    n = 0
    for p in (DATA / layer).rglob("*"):
        if p.is_file() and p.name != ".gitkeep":
            c.fput_object(bucket, f"{layer}/{p.relative_to(DATA / layer).as_posix()}", str(p))
            n += 1
    return n
