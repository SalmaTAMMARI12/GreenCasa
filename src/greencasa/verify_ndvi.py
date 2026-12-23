from greencasa.config import SILVER
import rasterio

with rasterio.open(SILVER / "ndvi.tif") as src:
    data = src.read(1, masked=True)

    print("Dimensions :", src.width, "x", src.height)
    print("Projection :", src.crs)
    print("NoData :", src.nodata)
    print("Pixels valides :", data.count())
    print("Pixels exclus :", data.size - data.count())
    print(f"NDVI minimum : {data.min():.4f}")
    print(f"NDVI moyen : {data.mean():.4f}")
    print(f"NDVI maximum : {data.max():.4f}")