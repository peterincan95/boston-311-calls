"""Export the prepped requests to the compact files the web app loads.

Reads   data/boston-311-calls_prepped.csv, data/lookups/neighborhood.csv
Writes  public/data/calls.bin, public/data/tags.bin, public/data/meta.json

The request types nest three deep: subject, then reason, then type. The app's
data calls each reason within a subject a "subject" run (it's what the calls are
sorted by), each subject a group, and each type a detail. A reason listed under
two subjects becomes two runs.

calls.bin holds 8 bytes per call, little-endian:
  uint16 x      longitude scaled from bounds.lonMin..lonMax to 0..65535
  uint16 y      latitude scaled from bounds.latMin..latMax to 0..65535
  uint32 t      seconds since tStart

tags.bin holds one little-endian uint32 per call, in the same order:
  bits 0-9    type number within the call's reason
  bits 10-18  neighborhood id, 0 if outside every neighborhood

Calls are sorted by reason, then time, so any reason and time filter selects
contiguous rows. meta.json gives each reason's start row and count, and lists
the reasons under each subject.
"""
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PREPPED = ROOT / "data" / "boston-311-calls_prepped.csv"
LOOKUPS = ROOT / "data" / "lookups"
OUT = ROOT / "public" / "data"

BOSTON = ZoneInfo("America/New_York")
# Must match prep_data.py. The first month starts in winter time, which the app relies on.
FIRST_MONTH = (2022, 1)
END_MONTH = (2026, 7)

DETAIL_BITS = 10
NEIGHBORHOOD_SHIFT = 10


def local_midnight(year: int, month: int, day: int = 1) -> int:
    return int(datetime(year, month, day, tzinfo=BOSTON).timestamp())


def month_starts() -> list[tuple[int, int]]:
    year, month = FIRST_MONTH
    months = [(year, month)]
    while (year, month) != END_MONTH:
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        months.append((year, month))
    return months


def day_starts(t_start: int, t_end: int) -> list[int]:
    days = pd.date_range(
        datetime.fromtimestamp(t_start, BOSTON),
        datetime.fromtimestamp(t_end, BOSTON),
        freq="D",
    )
    return [int(day.timestamp()) - t_start for day in days]


def scale(values: pd.Series, low: float, high: float) -> np.ndarray:
    return np.rint((values - low) / (high - low) * 65535).astype("<u2")


def sort_key(name: str) -> str:
    return name.casefold()


def main():
    calls = pd.read_csv(PREPPED, dtype={"Timestamp": "int64", "Neighborhood_ID": "int64"})
    neighborhoods = pd.read_csv(LOOKUPS / "neighborhood.csv", keep_default_na=False)

    # One run per subject and reason, in alphabetical order.
    pairs = sorted(
        calls[["Subject", "Reason"]].drop_duplicates().itertuples(index=False),
        key=lambda pair: (sort_key(pair.Subject), sort_key(pair.Reason)),
    )
    run_ids = {(pair.Subject, pair.Reason): index + 1 for index, pair in enumerate(pairs)}
    calls["Run"] = [run_ids[key] for key in zip(calls["Subject"], calls["Reason"])]

    # Each run's types, numbered alphabetically from 1.
    types = calls[["Run", "Type"]].drop_duplicates()
    types = types.assign(key=types["Type"].map(sort_key)).sort_values(["Run", "key"])
    types["Number"] = types.groupby("Run").cumcount() + 1
    if types["Number"].max() >= 1 << DETAIL_BITS:
        raise ValueError("A reason has too many types for the tag format")
    calls = calls.merge(types[["Run", "Type", "Number"]], on=["Run", "Type"])
    calls["Tags"] = calls["Number"] | (calls["Neighborhood_ID"] * (1 << NEIGHBORHOOD_SHIFT))

    months = month_starts()
    t_start = local_midnight(*months[0])
    t_end = local_midnight(*months[-1])
    if calls["Timestamp"].min() < t_start or calls["Timestamp"].max() >= t_end:
        raise ValueError("Calls fall outside the expected date range")

    points = calls.sort_values(["Run", "Timestamp"], kind="stable")
    bounds = {
        "lonMin": float(points["Longitude"].min()),
        "lonMax": float(points["Longitude"].max()),
        "latMin": float(points["Latitude"].min()),
        "latMax": float(points["Latitude"].max()),
    }
    records = np.empty(len(points), dtype=[("x", "<u2"), ("y", "<u2"), ("t", "<u4")])
    records["x"] = scale(points["Longitude"], bounds["lonMin"], bounds["lonMax"])
    records["y"] = scale(points["Latitude"], bounds["latMin"], bounds["latMax"])
    records["t"] = points["Timestamp"] - t_start

    counts = points["Run"].value_counts()
    subjects, groups, start = [], {}, 0
    for (subject, reason), run in run_ids.items():
        count = int(counts[run])
        run_types = types[types["Run"] == run]
        details = [{"id": int(row.Number), "name": row.Type} for row in run_types.itertuples()]
        subjects.append(
            {
                "id": run,
                "name": reason,
                "start": start,
                "count": count,
                # One lone type adds nothing to filtering by the reason.
                "details": details if len(details) > 1 else [],
            }
        )
        groups.setdefault(subject, []).append(run)
        start += count

    meta = {
        "count": len(points),
        "bounds": bounds,
        "tStart": t_start,
        "tEnd": t_end,
        "months": [
            {"t": local_midnight(year, month) - t_start, "year": year, "month": month}
            for year, month in months
        ],
        "days": day_starts(t_start, t_end),
        "subjects": subjects,
        "groups": [{"name": name, "subjects": ids} for name, ids in groups.items()],
        "neighborhoods": [
            {"id": int(row.id), "name": row.name} for row in neighborhoods.itertuples()
        ],
    }

    OUT.mkdir(parents=True, exist_ok=True)
    records.tofile(OUT / "calls.bin")
    points["Tags"].to_numpy(dtype="<u4").tofile(OUT / "tags.bin")
    (OUT / "meta.json").write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8")
    print(
        f"{len(points):,} calls in {len(subjects)} reasons under {len(groups)} subjects, "
        f"{len(types)} types; {len(meta['days']) - 1} days"
    )


if __name__ == "__main__":
    main()
