"""Publie analytics.indicateurs dans GeoServer (espace, entrepot, couche, style).

Depuis la racine du depot, apres python -m greencasa.load_postgis :
    python docs/cartes/publier_geoserver.py
Le script peut etre relance sans erreur.
"""
import base64
import json
import urllib.error
import urllib.request

import numpy as np
import pandas as pd

URL = "http://localhost:8080/geoserver"
AUTH = "Basic " + base64.b64encode(b"admin:geoserver").decode()
WS, STORE, LAYER, STYLE = "greencasa", "postgis", "indicateurs", "score_priorite"
COULEURS = ["#fddbcb", "#fca082", "#fb694a", "#d92623", "#980c13"]


def appel(methode, chemin, corps=None, type_="application/json"):
    if isinstance(corps, dict):
        corps = json.dumps(corps)
    req = urllib.request.Request(URL + chemin, method=methode, data=corps.encode() if corps else None,
                                 headers={"Authorization": AUTH, "Content-Type": type_})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status
    except urllib.error.HTTPError as e:
        if methode == "GET" and e.code == 404:
            return 404
        raise SystemExit(f"Erreur {e.code} sur {methode} {chemin} : {e.read().decode(errors='replace')[:500]}")


def creer(chemin_objet, chemin_liste, corps):
    if appel("GET", chemin_objet) == 404:
        appel("POST", chemin_liste, corps)
        print("cree        :", chemin_objet)
    else:
        print("deja present:", chemin_objet)


def style_sld():
    scores = pd.read_csv("data/gold/indicateurs.csv")["score_priorite"]
    bornes = np.quantile(scores, np.linspace(0, 1, 6))
    regles = ""
    for i, couleur in enumerate(COULEURS):
        a, b = bornes[i], bornes[i + 1]
        borne_basse = "PropertyIsGreaterThanOrEqualTo" if i == 0 else "PropertyIsGreaterThan"
        regles += f"""
      <Rule>
        <Title>{a:.2f} - {b:.2f}</Title>
        <ogc:Filter><ogc:And>
          <ogc:{borne_basse}><ogc:PropertyName>score_priorite</ogc:PropertyName><ogc:Literal>{a:.6f}</ogc:Literal></ogc:{borne_basse}>
          <ogc:PropertyIsLessThanOrEqualTo><ogc:PropertyName>score_priorite</ogc:PropertyName><ogc:Literal>{b:.6f}</ogc:Literal></ogc:PropertyIsLessThanOrEqualTo>
        </ogc:And></ogc:Filter>
        <PolygonSymbolizer>
          <Fill><CssParameter name="fill">{couleur}</CssParameter></Fill>
          <Stroke><CssParameter name="stroke">#333333</CssParameter></Stroke>
        </PolygonSymbolizer>
      </Rule>"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc">
  <NamedLayer><Name>{LAYER}</Name><UserStyle><FeatureTypeStyle>{regles}
  </FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>"""


def main():
    ws = f"/rest/workspaces/{WS}"
    creer(ws, "/rest/workspaces", {"workspace": {"name": WS}})
    params = {"dbtype": "postgis", "host": "postgis", "port": "5432", "database": "greencasa",
              "user": "greencasa", "passwd": "greencasa", "schema": "analytics"}
    creer(f"{ws}/datastores/{STORE}", f"{ws}/datastores", {"dataStore": {
        "name": STORE, "connectionParameters": {"entry": [{"@key": k, "$": v} for k, v in params.items()]}}})
    creer(f"{ws}/datastores/{STORE}/featuretypes/{LAYER}", f"{ws}/datastores/{STORE}/featuretypes", {"featureType": {
        "name": LAYER, "nativeName": LAYER, "title": "Score de priorite", "nativeCRS": "EPSG:32629",
        "srs": "EPSG:4326", "projectionPolicy": "REPROJECT_TO_DECLARED"}})

    sld, type_sld = style_sld(), "application/vnd.ogc.sld+xml"
    if appel("GET", f"{ws}/styles/{STYLE}.json") == 404:
        appel("POST", f"{ws}/styles?name={STYLE}", sld, type_sld)
    else:
        appel("PUT", f"{ws}/styles/{STYLE}", sld, type_sld)
    appel("PUT", f"/rest/layers/{WS}:{LAYER}", {"layer": {"defaultStyle": {"name": STYLE, "workspace": WS}}})
    print("\nWMS :", f"{URL}/{WS}/wms")
    print("WFS :", f"{URL}/{WS}/wfs")
    print("Apercu :", f"{URL}/web/ -> Previsualisation de la couche -> {WS}:{LAYER}")


if __name__ == "__main__":
    main()
