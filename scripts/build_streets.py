"""Build public/data/streets.bin and streets.json from Boston's street segments.

Reads the SAM street segment shapefile in data/boston_street_segments_sam_system/:

    python scripts/build_streets.py

Coordinates use the same grid as the calls (see export_binary.py), so run that
first: this reads the grid's bounds from public/data/meta.json.

Streets are sorted into three tiers by their Census feature class (CFCC), drawn
from the furthest zoom to the closest:
  1. Highways: limited-access highways (A1x) and their ramps (A63)
  2. Major roads: primary and secondary roads (A2x, A3x)
  3. Local streets: neighborhood roads (A4x), other special roads (A6x) and
     segments with no class
Walkways, alleys, stairs and other paths (A7x) are left out.

streets.bin holds, in order and each 4-byte aligned:
  line starts   uint32 x (lines + 1)   index of each line's first vertex
  vertices      uint16 x 2 per vertex  x, y on the grid
  anchors       uint16 x 4 per anchor  x, y, name index, tier
  anchor reach  int16 x 2 per anchor   half the label's chord, x and y on the grid
Lines run in tier order. streets.json gives the counts and the street names.
"""

import json
import math
import re
import struct
from collections import defaultdict
from pathlib import Path

import shapefile
from shapely.geometry import LineString, MultiLineString
from shapely.ops import clip_by_rect, linemerge

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "boston_street_segments_sam_system" / "Boston_Street_Segments_SAM_System"
META = ROOT / "public" / "data" / "meta.json"
OUTPUT_BIN = ROOT / "public" / "data" / "streets.bin"
OUTPUT_JSON = ROOT / "public" / "data" / "streets.json"

GRID_MAX = 65535
# About 3 m, far below what the map shows at its closest zoom.
SIMPLIFY_DEGREES = 0.00003

RAMP = "A63"

# A label is placed on each stretch of about this many meters, by tier. Curvy
# stretches are halved until they're nearly straight, down to MIN_LABEL_METERS.
LABEL_METERS = {1: 1600, 2: 800, 3: 400}
MIN_LABEL_METERS = 60
# Path length over chord length that still counts as straight.
STRAIGHTNESS = 1.08

# Street types as they're shown.
STREET_TYPES = {
    "ST": "St", "AVE": "Ave", "RD": "Rd", "PL": "Pl", "WAY": "Way", "BLVD": "Blvd",
    "TER": "Ter", "PKWY": "Pkwy", "CT": "Ct", "DR": "Dr", "HWY": "Hwy", "SQ": "Sq",
    "PARK": "Park", "LN": "Ln", "CIR": "Cir", "TPKE": "Tpke", "WHRF": "Wharf",
    "PATH": "Path", "ROW": "Row", "ALY": "Alley", "PLZ": "Plaza", "BRG": "Bridge",
    "MALL": "Mall", "DRWY": "Driveway", "CIRT": "Circuit", "GRN": "Green", "DM": "Dam",
    "EXT": "Ext", "XWY": "Expwy", "GDNS": "Gardens", "CRES": "Crescent", "TERS": "Terrace",
    "VW": "View", "PSGE": "Passage", "BCH": "Beach", "CTR": "Center", "GDN": "Garden",
    "CSWY": "Causeway",
}
GENERIC_NAMES = re.compile(r"^(Public Alley|Private Way|Unnamed)", re.IGNORECASE)


def tier_of(properties):
    """The tier a segment belongs to, or None to leave it out."""
    cfcc = properties["CFCC"] or ""
    if cfcc.startswith("A1") or cfcc == RAMP:
        return 1
    if cfcc.startswith(("A2", "A3")):
        return 2
    if cfcc.startswith("A7"):
        return None
    return 3


def display_name(properties):
    """'E Eighth ST' to 'E Eighth St', 'Interstate 93  S' to 'Interstate 93 S'."""
    street_type = properties["ST_TYPE"].strip()
    parts = [
        properties["PRE_DIR"],
        properties["ST_NAME"],
        STREET_TYPES.get(street_type, street_type.title()),
        properties["SUF_DIR"],
    ]
    return " ".join(" ".join(part.split()) for part in parts if part and part.strip())


def is_labeled(properties, name):
    return properties["CFCC"] != RAMP and bool(name) and not GENERIC_NAMES.search(name)


def read_features(path):
    reader = shapefile.Reader(str(path))
    for record, geometry in zip(reader.records(), reader.shapes()):
        yield record.as_dict(), geometry.__geo_interface__


def main():
    bounds = json.loads(META.read_text(encoding="utf-8"))["bounds"]
    lon_min, lon_max = bounds["lonMin"], bounds["lonMax"]
    lat_min, lat_max = bounds["latMin"], bounds["latMax"]
    middle = math.radians((lat_min + lat_max) / 2)
    meters_x = 111_320 * math.cos(middle)
    meters_y = 110_540

    def grid(lon, lat):
        return (
            (lon - lon_min) / (lon_max - lon_min) * GRID_MAX,
            (lat - lat_min) / (lat_max - lat_min) * GRID_MAX,
        )

    def meters(a, b):
        return math.hypot((b[0] - a[0]) * meters_x, (b[1] - a[1]) * meters_y)

    # Segments grouped by what they'll be merged into: same tier, labeling and name.
    groups = defaultdict(list)
    for properties, geometry in read_features(SOURCE):
        tier = tier_of(properties)
        if tier is None or not geometry["coordinates"]:
            continue
        name = display_name(properties)
        key = (tier, is_labeled(properties, name), name)
        parts = geometry["coordinates"]
        if geometry["type"] == "LineString":
            parts = [parts]
        for part in parts:
            if len(part) >= 2:
                groups[key].append(LineString(part))

    names = []
    name_index = {}
    lines = []  # (tier, [(lon, lat), ...])
    anchors = []  # (tier, -length, x, y, dx, dy, name)

    def add_anchors(tier, name, coords):
        """Places labels along a line, on stretches straight enough for straight text."""
        lengths = [0.0]
        for a, b in zip(coords, coords[1:]):
            lengths.append(lengths[-1] + meters(a, b))
        total = lengths[-1]
        if total < MIN_LABEL_METERS:
            return

        def point_at(distance):
            for index in range(1, len(lengths)):
                if lengths[index] >= distance:
                    a, b = coords[index - 1], coords[index]
                    span = lengths[index] - lengths[index - 1]
                    t = 0 if span == 0 else (distance - lengths[index - 1]) / span
                    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            return coords[-1]

        def place(start, end):
            a, b = point_at(start), point_at(end)
            chord = meters(a, b)
            length = end - start
            if length > 2 * MIN_LABEL_METERS and (chord == 0 or length / chord > STRAIGHTNESS):
                middle = (start + end) / 2
                place(start, middle)
                place(middle, end)
                return
            if chord < MIN_LABEL_METERS:
                return
            center = grid(*point_at((start + end) / 2))
            ga, gb = grid(*a), grid(*b)
            if name not in name_index:
                name_index[name] = len(names)
                names.append(name)
            anchors.append((
                tier, -chord, round(center[0]), round(center[1]),
                round((gb[0] - ga[0]) / 2), round((gb[1] - ga[1]) / 2), name_index[name],
            ))

        count = max(1, round(total / LABEL_METERS[tier]))
        step = total / count
        for index in range(count):
            place(index * step, (index + 1) * step)

    for (tier, labeled, raw_name), parts in groups.items():
        merged = linemerge(MultiLineString(parts))
        # The grid only covers the calls' bounds, so streets are cut at its edges.
        clipped = clip_by_rect(merged, lon_min, lat_min, lon_max, lat_max)
        if clipped.is_empty:
            continue
        pieces = clipped.geoms if hasattr(clipped, "geoms") else [clipped]
        for piece in pieces:
            if piece.geom_type != "LineString" or len(piece.coords) < 2:
                continue
            coords = list(piece.coords)
            simplified = list(piece.simplify(SIMPLIFY_DEGREES).coords)
            lines.append((tier, simplified))
            if labeled and raw_name:
                add_anchors(tier, raw_name, coords)

    lines.sort(key=lambda line: line[0])
    # More important streets, then longer labels, claim their space first.
    anchors.sort(key=lambda anchor: (anchor[0], anchor[1]))

    tier_line_counts = [sum(1 for tier, _ in lines if tier == t) for t in (1, 2, 3)]
    line_starts = [0]
    vertices = []
    for _, coords in lines:
        for lon, lat in coords:
            x, y = grid(lon, lat)
            vertices += [round(x), round(y)]
        line_starts.append(len(vertices) // 2)

    def padded(data):
        return data + b"\0" * (-len(data) % 4)

    with open(OUTPUT_BIN, "wb") as out:
        out.write(padded(struct.pack(f"<{len(line_starts)}I", *line_starts)))
        out.write(padded(struct.pack(f"<{len(vertices)}H", *vertices)))
        flat = []
        reach = []
        for tier, _, x, y, dx, dy, name in anchors:
            flat += [x, y, name, tier]
            reach += [dx, dy]
        out.write(padded(struct.pack(f"<{len(flat)}H", *flat)))
        out.write(padded(struct.pack(f"<{len(reach)}h", *reach)))

    OUTPUT_JSON.write_text(
        json.dumps(
            {
                "lineCount": len(lines),
                "vertexCount": len(vertices) // 2,
                "anchorCount": len(anchors),
                "tierLineCounts": tier_line_counts,
                "names": names,
            },
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    print(
        f"{len(lines)} lines ({tier_line_counts}), {len(vertices) // 2} vertices, "
        f"{len(anchors)} labels, {len(names)} names; "
        f"{OUTPUT_BIN.name} {OUTPUT_BIN.stat().st_size / 1e6:.2f} MB, "
        f"{OUTPUT_JSON.name} {OUTPUT_JSON.stat().st_size / 1e6:.2f} MB"
    )


if __name__ == "__main__":
    main()
