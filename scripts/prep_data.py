"""Prepare the raw Boston 311 export for the web app.

Reads   data/boston-311-calls.csv (never modified)
        data/boston_neighborhood_boundaries/Boston_Neighborhood_Boundaries.shp
Writes  data/boston-311-calls_prepped.csv
        data/lookups/neighborhood.csv, with columns: id,name

Each output row has the request's open time, its subject, reason and type, its
neighborhood id and its coordinates.

  * open_dt is Boston wall-clock time. It becomes a Unix timestamp (whole
    seconds). Times in the repeated fall-back hour are read as the first
    occurrence (EDT), and times in the skipped spring-forward hour move to 03:00.
  * Only requests opened from FIRST_DAY up to, but not including, END_DAY are
    kept. The export's last months are incomplete, so they're left out.
  * The export swapped commas for spaces, so a double space in a name becomes
    ", ". Underscores become spaces, and other whitespace is tidied.
  * Requests with no coordinates, or on the City Hall placeholder, are dropped.
  * The neighborhood comes from the boundary polygons, not the export's own
    neighborhood column, which mixes old and new names. Requests outside every
    polygon get id 0.
"""
from pathlib import Path

import numpy as np
import pandas as pd
import shapefile
import shapely
from shapely.geometry import shape

DATA = Path(__file__).resolve().parent.parent / "data"
SOURCE = DATA / "boston-311-calls.csv"
OUTPUT = DATA / "boston-311-calls_prepped.csv"
LOOKUPS = DATA / "lookups"
NEIGHBORHOODS = DATA / "boston_neighborhood_boundaries" / "Boston_Neighborhood_Boundaries"

COLUMNS = ["open_dt", "subject", "reason", "type", "latitude", "longitude"]
DATE_FORMAT = "%m/%d/%Y %H:%M:%S"
TIMEZONE = "America/New_York"
EPOCH = pd.Timestamp("1970-01-01", tz="UTC")
FIRST_DAY = pd.Timestamp("2022-01-01")
END_DAY = pd.Timestamp("2026-07-01")

# Requests the city couldn't place are put at City Hall.
PLACEHOLDER = (42.360294928623688, -71.058268)
PLACEHOLDER_TOLERANCE = 0.00001


def tidy(values: pd.Series) -> pd.Series:
    return (
        values.str.replace("  ", ", ", regex=False)
        .str.replace("_", " ", regex=False)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )


def to_timestamps(naive: pd.Series) -> pd.Series:
    local = naive.dt.tz_localize(
        TIMEZONE,
        ambiguous=np.ones(len(naive), dtype=bool),
        nonexistent="shift_forward",
    )
    return (local - EPOCH) // pd.Timedelta(seconds=1)


def read_neighborhoods():
    """(names sorted case-insensitively, matching shapes)."""
    reader = shapefile.Reader(str(NEIGHBORHOODS))
    pairs = [
        (record["name"].strip(), shape(geometry.__geo_interface__))
        for record, geometry in zip(reader.records(), reader.shapes())
    ]
    pairs.sort(key=lambda pair: pair[0].casefold())
    return [name for name, _ in pairs], [geometry for _, geometry in pairs]


def main():
    calls = pd.read_csv(
        SOURCE, usecols=COLUMNS, dtype=str, keep_default_na=False, encoding="utf-8-sig"
    )
    raw_count = len(calls)

    opened = pd.to_datetime(calls["open_dt"], format=DATE_FORMAT)
    in_range = (opened >= FIRST_DAY) & (opened < END_DAY)
    calls, opened = calls[in_range], opened[in_range]

    latitude = pd.to_numeric(calls["latitude"], errors="coerce")
    longitude = pd.to_numeric(calls["longitude"], errors="coerce")
    is_placeholder = ((latitude - PLACEHOLDER[0]).abs() < PLACEHOLDER_TOLERANCE) & (
        (longitude - PLACEHOLDER[1]).abs() < PLACEHOLDER_TOLERANCE
    )
    located = latitude.notna() & longitude.notna() & ~is_placeholder

    out = pd.DataFrame(
        {
            "Timestamp": to_timestamps(opened[located]),
            "Subject": tidy(calls.loc[located, "subject"]),
            "Reason": tidy(calls.loc[located, "reason"]),
            "Type": tidy(calls.loc[located, "type"]),
            "Latitude": latitude[located],
            "Longitude": longitude[located],
        }
    )

    names, shapes = read_neighborhoods()
    neighborhood = np.zeros(len(out), dtype="int32")
    x, y = out["Longitude"].to_numpy(), out["Latitude"].to_numpy()
    for index, geometry in enumerate(shapes, start=1):
        shapely.prepare(geometry)
        inside = shapely.contains_xy(geometry, x, y) & (neighborhood == 0)
        neighborhood[inside] = index
    out.insert(4, "Neighborhood_ID", neighborhood)

    LOOKUPS.mkdir(exist_ok=True)
    pd.DataFrame({"id": range(1, len(names) + 1), "name": names}).to_csv(
        LOOKUPS / "neighborhood.csv", index=False, encoding="utf-8", lineterminator="\n"
    )

    partial = OUTPUT.with_suffix(".csv.tmp")
    out.to_csv(partial, index=False, encoding="utf-8", lineterminator="\n")
    partial.replace(OUTPUT)

    print(f"{raw_count:,} rows in the export, {int(in_range.sum()):,} in the date range")
    print(f"dropped {int((~located).sum()):,} without usable coordinates "
          f"({int(is_placeholder.sum()):,} on the City Hall placeholder)")
    print(f"wrote {len(out):,} rows, {int((neighborhood == 0).sum()):,} outside every neighborhood")


if __name__ == "__main__":
    main()
