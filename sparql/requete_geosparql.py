"""Envoie une requete SPARQL au serveur GeoSPARQL (jena-fuseki-geosparql) et affiche le resultat.
Usage :  python requete_geosparql.py            (requete de test : quel arrondissement contient un point ?)
         python requete_geosparql.py ma_requete.rq
Le serveur n'a pas d'interface web : on lui parle en HTTP. Le script essaie plusieurs adresses."""
import json, sys, urllib.error, urllib.parse, urllib.request

BASE = "http://localhost:3030/greencasa"
CHEMINS = ["", "/sparql", "/query"]

REQUETE_TEST = """
PREFIX geo:  <http://www.opengis.net/ont/geosparql#>
PREFIX geof: <http://www.opengis.net/def/function/geosparql/>
PREFIX gc:   <https://greencasa.example.org/ontologie#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?nom ?score WHERE {
  ?a a gc:Arrondissement ; rdfs:label ?nom ; gc:scorePriorite ?score ;
     geo:hasGeometry/geo:asWKT ?w .
  FILTER(geof:sfContains(?w, "POINT(-7.619 33.589)"^^geo:wktLiteral))
}
"""


def envoyer(requete):
    corps = urllib.parse.urlencode({"query": requete}).encode()
    for chemin in CHEMINS:
        url = BASE + chemin
        req = urllib.request.Request(url, data=corps, headers={
            "Accept": "application/sparql-results+json",
            "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                print(f"[OK] {url}")
                return json.load(r)
        except urllib.error.HTTPError as e:
            print(f"[{e.code}] {url}  {e.read()[:200].decode(errors='replace')}")
        except urllib.error.URLError as e:
            print(f"[ERREUR] {url}  {e.reason}  (le serveur est-il lance ?)")
            return None
    return None


def main():
    requete = open(sys.argv[1], encoding="utf-8").read() if len(sys.argv) > 1 else REQUETE_TEST
    res = envoyer(requete)
    if not res:
        print("Aucune reponse exploitable.")
        return
    colonnes = res["head"]["vars"]
    lignes = res["results"]["bindings"]
    print(" | ".join(colonnes))
    for l in lignes:
        print(" | ".join(l.get(c, {}).get("value", "") for c in colonnes))
    print(f"{len(lignes)} ligne(s)")


if __name__ == "__main__":
    main()
