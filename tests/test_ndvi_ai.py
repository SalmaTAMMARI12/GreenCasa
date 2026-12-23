
import geopandas as gpd
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

from greencasa import ai, p2
from greencasa.config import SOURCES
from greencasa.transform import compute_ndvi, NODATA


def band(folder, name, values, offset=0):
    with rasterio.open(folder / SOURCES[name]["file"], "w", driver="GTiff",
                       height=len(values), width=len(values[0]), count=1, dtype="float32",
                       nodata=-99, crs="EPSG:32629", transform=from_origin(offset, 16, 1, 1)) as r:
        r.write(np.array(values, dtype="float32"), 1)


@pytest.fixture
def grid(tmp_path):
    red = np.ones((16, 16))
    nir = np.tile([1, 3], (16, 8))
    nir[-1, -1] = -99
    band(tmp_path, "sentinel2_b04", red)
    band(tmp_path, "sentinel2_b08", nir)
    return compute_ndvi(tmp_path, tmp_path / "ndvi.tif")


def points(path, cells, labels):
    x = [i % 16 + 0.5 for i in cells]
    y = [15.5 - i // 16 for i in cells]
    frame = gpd.GeoDataFrame({"classe": labels}, geometry=gpd.points_from_xy(x, y), crs=32629)
    frame.to_file(path)
    return path


def test_ndvi_masks_and_formula(tmp_path):
    band(tmp_path, "sentinel2_b04", [[1, 0, -99, 3, 1, np.nan]])
    band(tmp_path, "sentinel2_b08", [[3, 0, 1, 1, -99, 1]])
    with rasterio.open(compute_ndvi(tmp_path, tmp_path / "out.tif")) as ds:
        assert ds.nodata == NODATA and ds.crs.to_epsg() == 32629
        np.testing.assert_allclose(ds.read(1), [[0.5, NODATA, NODATA, -0.5, NODATA, NODATA]])


def test_shifted_grid(tmp_path, grid):
    band(tmp_path, "sentinel2_b08", np.ones((16, 16)), offset=0.5)
    with pytest.raises(ValueError, match="grille"):
        compute_ndvi(tmp_path, grid)


def test_proposals_are_unlabelled_and_protected(tmp_path, grid):
    arr = gpd.GeoDataFrame({"nom": ["A"], "osm_relation_id": [1]},
                           geometry=[box(0, 0, 16, 16)], crs=32629)
    a, b = [gpd.read_file(p) for p in p2.prepare_points(arr, grid, tmp_path)]
    assert len(a) == 2 and len(b) == 40
    assert a.classe.isna().all() and b.classe.isna().all()
    assert set(a.geometry).isdisjoint(b.geometry)
    with pytest.raises(FileExistsError):
        p2.prepare_points(arr, grid, tmp_path)


@pytest.mark.parametrize("cells,labels,message", [
    ([1, 1], [0, 1], "même pixel"), ([0], [2], "classe doit"),
    ([255], [1], "NoData"), ([256], [1], "hors"), ([1], [None], "Aucun point"),
    ([1, 2], [1, 0], "100 par classe"),
])
def test_invalid_samples(tmp_path, grid, cells, labels, message):
    path = points(tmp_path / "bad.gpkg", cells, labels)
    with pytest.raises(ValueError, match=message):
        ai.train_and_evaluate(tmp_path, path, grid)


def test_model_protocol(tmp_path, grid):
    controls = points(tmp_path / "ctrl.gpkg", range(200, 220), [0, 1] * 10)
    samples = points(tmp_path / "ia.gpkg", range(200), [0, 1] * 100)
    assert len(ai.calibrate(tmp_path, controls, grid)) == 3
    with pytest.raises(ValueError, match="distincts"):
        ai.train_and_evaluate(tmp_path, samples, grid, controls=samples)
    model, report = ai.train_and_evaluate(tmp_path, samples, grid, controls=controls)
    assert report["protocole"]["train"] == 140
    for method in ("random_forest", "seuil_ndvi"):
        assert np.sum(report[method]["matrice_confusion"]) == 60
    with rasterio.open(ai.predict_raster(model, tmp_path, grid, tmp_path / "rf.tif")) as ds:
        assert ds.nodata == 255 and ds.read(1)[-1, -1] == 255
        assert set(np.unique(ds.read(1))) == {0, 1, 255}


def test_report_and_unlabelled_points(tmp_path, grid):
    controls = points(tmp_path / "ctrl.gpkg", range(21), [0, 1] * 10 + [None])
    result = ai.calibrate(tmp_path, controls, grid)
    dest = tmp_path / "calibration.json"
    p2.write_report(result, dest)
    assert len(dest.with_suffix(".csv").read_text(encoding="utf-8-sig").splitlines()) == 4
    assert np.sum(result["0.3"]["matrice_confusion"]) == 20


def test_threshold_strict(tmp_path, grid):
    arr = gpd.GeoDataFrame({"nom": ["A"], "osm_relation_id": [1]},
                           geometry=[box(0, 0, 16, 16)], crs=32629)
    with rasterio.open(grid, "r+") as ds:
        ds.write(np.full(ds.shape, 0.3, dtype="float32"), 1)
    table = p2.sensitivity(arr, grid, tmp_path / "s.csv")
    assert table.loc[0, "veg_pct_0.3"] == 0
    assert table.loc[0, "veg_pct_0.2"] == 100
