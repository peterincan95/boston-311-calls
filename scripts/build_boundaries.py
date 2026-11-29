"""Build public/data/boundaries.json from the neighborhood boundary shapefile.

Coordinates use the same grid as the calls (see export_binary.py), so boundaries
and points always line up. Run export_binary.py first: this reads the grid's
bounds from public/data/meta.json.

    python scripts/build_boundaries.py

The file has the city's outline (the neighborhoods merged, drawn like the NYC
app's borough lines), each neighborhood's outline, and a label point for each
neighborhood.
"""

import json
import math
from pathlib import Path

import shapefile
from shapely.geometry import shape
from shapely.geometry.polygon import orient
from shapely.ops import polylabel, unary_union

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "boston_neighborhood_boundaries" / "Boston_Neighborhood_Boundaries"
META = ROOT / "public" / "data" / "meta.json"
OUTPUT = ROOT / "public" / "data" / "boundaries.json"

GRID_MAX = 65535
# About 3 m, far below what the map shows at its closest zoom.
SIMPLIFY_DEGREES = 0.00003
# Closes hairline gaps between neighboring polygons when merging them into the city.
MERGE_BUFFER_DEGREES = 0.00002
# Leaves out islets smaller than this share of a square degree from the city outline.
MIN_PART_AREA = 2e-7


def polygons(geometry):
    return list(geometry.geoms) if geometry.geom_type == "MultiPolygon" else [geometry]


def main():
    bounds = json.loads(META.read_text(encoding="utf-8"))["bounds"]
    lon_min, lon_max = bounds["lonMin"], bounds["lonMax"]
    lat_min, lat_max = bounds["latMin"], bounds["latMax"]
    # Ground distance per degree of longitude, relative to latitude.
    shrink = math.cos(math.radians((lat_min + lat_max) / 2))

    def grid_x(lon):
        return (lon - lon_min) / (lon_max - lon_min) * GRID_MAX

    def grid_y(lat):
        return (lat - lat_min) / (lat_max - lat_min) * GRID_MAX

    def rings(geometry):
        """Each ring as a flat [x, y, x, y, ...] list on the grid."""
        out = []
        for polygon in polygons(geometry.simplify(SIMPLIFY_DEGREES)):
            for ring in [polygon.exterior, *polygon.interiors]:
                flat = []
                for lon, lat in ring.coords:
                    flat += [round(grid_x(lon)), round(grid_y(lat))]
                out.append(flat)
        return out

    reader = shapefile.Reader(str(SOURCE))
    features = [
        (record["name"].strip(), shape(geometry.__geo_interface__).buffer(0))
        for record, geometry in zip(reader.records(), reader.shapes())
    ]

    city = unary_union([geometry.buffer(MERGE_BUFFER_DEGREES) for _, geometry in features])
    city = city.buffer(-MERGE_BUFFER_DEGREES)
    city_parts = [part for part in polygons(city) if part.area >= MIN_PART_AREA]
    city_rings = []
    for part in city_parts:
        city_rings += rings(part)

    neighborhood_rings = []
    labels = []
    for name, geometry in features:
        neighborhood_rings += rings(geometry)

        # The label sits at the point furthest from the edges of the largest part.
        largest = max(polygons(geometry), key=lambda polygon: polygon.area)
        center = polylabel(orient(largest), tolerance=0.0001)
        width_share = (lon_max - lon_min) * shrink
        height_share = lat_max - lat_min
        area = geometry.area * shrink / (width_share * height_share)
        labels.append(
            {
                "name": name,
                "x": round(grid_x(center.x)),
                "y": round(grid_y(center.y)),
                # Width of a square the same area, as a share of the city.
                "size": round(math.sqrt(area), 4),
                "residential": True,
            }
        )

    # Larger areas claim their label space first.
    labels.sort(key=lambda label: -label["size"])
    OUTPUT.write_text(
        json.dumps(
            {"city": city_rings, "neighborhoods": neighborhood_rings, "labels": labels},
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    count = sum(len(ring) // 2 for ring in city_rings + neighborhood_rings)
    print(f"{OUTPUT.name}: {count} points, {OUTPUT.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
