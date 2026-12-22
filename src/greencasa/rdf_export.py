"""Etape 6 : conversion des resultats Gold en graphe RDF (GeoSPARQL), pret pour Apache Jena Fuseki."""
import geopandas as gpd
from rdflib import Graph, Literal, Namespace, RDF, RDFS, XSD
from .config import SILVER, GOLD, CRS_GEO

GC = Namespace("https://greencasa.example.org/ontologie#")
RES = Namespace("https://greencasa.example.org/ressource/")
GEO = Namespace("http://www.opengis.net/ont/geosparql#")


def _geometrie(g, uri, geom_wkt):
    graphe_geom = RES[f"geom/{uri}"]
    g.add((RES[uri], GEO.hasGeometry, graphe_geom))
    g.add((graphe_geom, RDF.type, GEO.Geometry))
    g.add((graphe_geom, GEO.asWKT, Literal(geom_wkt, datatype=GEO.wktLiteral)))


def build_graph(gold=GOLD, silver=SILVER) -> Graph:
    arr = gpd.read_file(gold / "gold.gpkg", layer="indicateurs").to_crs(CRS_GEO)
    parcs = gpd.read_file(silver / "silver.gpkg", layer="parcs").to_crs(CRS_GEO)
    g = Graph()
    g.bind("gc", GC); g.bind("geo", GEO); g.bind("res", RES)
    for cls in ("Arrondissement", "EspaceVert"):
        g.add((GC[cls], RDF.type, RDFS.Class))
        g.add((GC[cls], RDFS.subClassOf, GEO.Feature))
    for _, r in arr.iterrows():
        uri = f"arrondissement/{r.osm_relation_id}"
        g.add((RES[uri], RDF.type, GC.Arrondissement))
        g.add((RES[uri], GC.nom, Literal(r.nom)))
        g.add((RES[uri], GC.population, Literal(int(r.population_2024), datatype=XSD.integer)))
        g.add((RES[uri], GC.parcsM2ParHabitant, Literal(round(r.parcs_m2_hab, 3), datatype=XSD.decimal)))
        g.add((RES[uri], GC.accesPourcent, Literal(round(r.acces_pct, 2), datatype=XSD.decimal)))
        g.add((RES[uri], GC.scorePriorite, Literal(float(r.score_priorite), datatype=XSD.decimal)))
        _geometrie(g, uri, r.geometry.wkt)
    parcs = parcs.copy()
    parcs["centre"] = parcs.geometry.representative_point()
    lien = gpd.sjoin(parcs.set_geometry("centre"), arr[["osm_relation_id", "geometry"]], predicate="within")
    for _, p in lien.iterrows():
        uri = "parc/" + p["@id"].replace("/", "-")
        g.add((RES[uri], RDF.type, GC.EspaceVert))
        g.add((RES[uri], GC.typeEspace, Literal(p.type_espace)))
        g.add((RES[uri], GC.surfaceM2, Literal(round(p.surface_m2, 1), datatype=XSD.decimal)))
        g.add((RES[uri], GC.dansArrondissement, RES[f"arrondissement/{p.osm_relation_id}"]))
        _geometrie(g, uri, p.geometry.wkt)
    return g


def export(dest=None):
    dest = dest or GOLD / "greencasa.ttl"
    build_graph().serialize(destination=dest, format="turtle")
    return dest
