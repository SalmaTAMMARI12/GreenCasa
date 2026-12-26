"""Etape 1 : ingestion batch. Copie les fichiers sources vers Bronze, sans les modifier,
avec une trace de provenance (source, licence, date, empreinte SHA-256)."""
import hashlib, json, shutil
from datetime import datetime, timezone
from pathlib import Path
from .config import INPUT, BRONZE, SOURCES


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def latest_bronze(bronze: Path = BRONZE) -> Path:
    """Dossier Bronze le plus recent (un dossier par date d'ingestion)."""
    runs = sorted(p for p in bronze.iterdir() if p.is_dir())
    if not runs:
        raise FileNotFoundError(f"Aucune ingestion dans {bronze}. Lancez d'abord ingest().")
    return runs[-1]


def ingest(input_dir: Path = INPUT, bronze: Path = BRONZE, run_date: str | None = None) -> Path:
    run_date = run_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out = bronze / run_date
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for name, meta in SOURCES.items():
        src = input_dir / meta["file"]
        if not src.exists():
            raise FileNotFoundError(f"Fichier source manquant : {src}")
        dst = out / meta["file"]
        shutil.copyfile(src, dst)
        manifest.append({
            "nom": name, "fichier": meta["file"], "source": meta["source"], "licence": meta["licence"],
            "octets": dst.stat().st_size, "sha256": _sha256(dst),
            "ingere_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
    (out / "metadata.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def fetch_overpass(query: str, dest: Path) -> Path:
    """Telecharge un GeoJSON OSM via l'API Overpass (necessite Internet)."""
    import urllib.parse, urllib.request
    url = "https://overpass-api.de/api/interpreter"
    data = urllib.parse.urlencode({"data": query}).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=120) as r:
        dest.write_bytes(r.read())
    return dest


if __name__ == "__main__":
    print("Bronze ecrit dans", ingest())
