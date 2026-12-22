import geopandas as gpd, pandas as pd, pytest
from shapely.geometry import Polygon
from greencasa.quality import POP_SCHEMA


def test_population_schema_ok():
    df = pd.DataFrame({"arrondissement": ["A", "B"], "population_2024": [10, 20],
                       "menages_2024": [3, 6], "osm_relation_id": [1, 2]})
    POP_SCHEMA.validate(df)


def test_population_schema_rejects_duplicate_id():
    import pandera.errors as pe
    df = pd.DataFrame({"arrondissement": ["A", "B"], "population_2024": [10, 20],
                       "menages_2024": [3, 6], "osm_relation_id": [1, 1]})
    with pytest.raises(pe.SchemaError):
        POP_SCHEMA.validate(df)


def test_bowtie_polygon_is_invalid():
    bowtie = Polygon([(0, 0), (2, 2), (2, 0), (0, 2)])
    assert not gpd.GeoSeries([bowtie]).is_valid.iloc[0]
