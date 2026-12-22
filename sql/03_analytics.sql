-- Indicateurs par arrondissement (Gold). Toutes les geometries sont en EPSG:32629 (metres).
DROP TABLE IF EXISTS analytics.indicateurs;

CREATE TABLE analytics.indicateurs AS
WITH parcs_union AS (                      -- une seule geometrie : pas de double comptage
    SELECT ST_UnaryUnion(ST_Collect(geometry)) AS geom FROM staging.parcs
),
zone_300 AS (                              -- parcs d'au moins 0,5 ha, buffer de 300 m
    SELECT ST_Union(ST_Buffer(geometry, 300)) AS geom
    FROM staging.parcs WHERE ST_Area(geometry) >= 5000
),
acces AS (
    SELECT a."osm_relation_id",
           SUM(g.pop) AS pop_grille,
           COALESCE(SUM(g.pop) FILTER (WHERE ST_Intersects(g.geometry, z.geom)), 0) AS pop_proche
    FROM staging.arrondissements a
    JOIN staging.pop_grid g ON g."osm_relation_id" = a."osm_relation_id"
    CROSS JOIN zone_300 z
    GROUP BY a."osm_relation_id"
),
base AS (
    SELECT a."osm_relation_id", a.nom, a.population_2024, a.surface_m2, a.geometry,
           ST_Area(ST_Intersection(a.geometry, p.geom)) AS parcs_m2,
           v.veg_pct,
           100.0 * ac.pop_proche / ac.pop_grille AS acces_pct
    FROM staging.arrondissements a
    CROSS JOIN parcs_union p
    JOIN staging.vegetation v USING ("osm_relation_id")
    JOIN acces ac USING ("osm_relation_id")
)
SELECT b.*,
       parcs_m2 / population_2024                          AS parcs_m2_hab,
       veg_pct / 100 * surface_m2 / population_2024        AS veg_m2_hab
FROM base b;

ALTER TABLE analytics.indicateurs ADD COLUMN score_priorite numeric;
ALTER TABLE analytics.indicateurs ADD COLUMN habitants_sans_acces numeric;

-- Score de priorite : 40 % acces, 30 % vegetation, 30 % parcs. Les rangs percentiles
-- (PERCENT_RANK) evitent qu'une valeur extreme ecrase les autres.
UPDATE analytics.indicateurs i SET
    score_priorite = ROUND((0.4 * (1 - i.acces_pct / 100)
        + 0.3 * (1 - r.rv) + 0.3 * (1 - r.rp))::numeric, 3),
    habitants_sans_acces = ROUND((i.population_2024 * (1 - i.acces_pct / 100))::numeric, 0)
FROM (SELECT "osm_relation_id",
             PERCENT_RANK() OVER (ORDER BY veg_m2_hab)   AS rv,
             PERCENT_RANK() OVER (ORDER BY parcs_m2_hab) AS rp
      FROM analytics.indicateurs) r
WHERE r."osm_relation_id" = i."osm_relation_id";

CREATE INDEX indicateurs_gix ON analytics.indicateurs USING GIST (geometry);
