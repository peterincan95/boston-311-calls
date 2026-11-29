# Boston 311 Calls

Explore Boston 311 requests from January 2022 through June 2026. The left panel plots requests by location. The right panel plots them by date against longitude or time of day, or as a day-of-week × hour grid. Filter by subject, reason or type, by neighborhood, and by date. Both dropdowns have a search box. Scroll to zoom and drag to pan either panel, and use Box select to filter to a box drawn on either one.

Built from the NYC 311 explorer (`../nyc-311-calls`); see `docs/building-a-311-app.md`.

## Branches and releases

- `dev` is the default branch. Feature branches start from `dev` and merge back into it by pull request.
- `main` is production. Every push to `main` builds the app and deploys it to GitHub Pages (see `.github/workflows/deploy-pages.yml`).
- To release, open a pull request from `dev` into `main` and merge it.

## Run the app

Requires Node 20 or later. The processed data is in the repo, so this is all you need:

```bash
npm install
npm run dev
```

## How it works

- **Request types:** Boston's types nest three deep: subject, then reason, then type. The code calls each reason (within its subject) a "subject" run, each subject a group, and each type a detail, the same roles NYC's complaint, category and detail played.
- **Data:** `public/data/calls.bin` stores 8 bytes per request. Requests are sorted by reason, then time, so reason and date filters select contiguous rows. `public/data/tags.bin` stores each request's type and neighborhood in 4 bytes, and the GPU uses them to hide requests that don't match. `public/data/meta.json` describes where each reason starts and which reasons sit under each subject.
- **Rendering:** a small WebGL2 renderer in `src/renderer.ts` adds every point into a density buffer, then turns density into light with a two-size glow. Both panels share one canvas and one copy of the data.
- **Dates:** times are Boston local time, and days and months begin at Boston midnight. The data starts on a winter-time midnight and spans several summers, which `summerTime` in `src/selection.ts` finds from the day lengths.

## Rebuild the data

The source data is too large for GitHub, so `data/` isn't in the repo. To rebuild, put these in `data/`:

- `boston-311-calls.csv`: the 311 export from Analyze Boston
- `boston_neighborhood_boundaries/`: the neighborhood boundary shapefile
- `boston_street_segments_sam_system/`: the SAM street segment shapefile

The scripts need Python with pandas, pyshp and shapely. Run them in order:

```bash
python scripts/prep_data.py
python scripts/export_binary.py
python scripts/build_boundaries.py
python scripts/build_streets.py
```

`prep_data.py` keeps requests from January 2022 through June 2026 (later months in the export are incomplete), drops requests with no coordinates or on the City Hall placeholder, and assigns each request a neighborhood from the boundary polygons. `export_binary.py` writes the files the app loads. The last two read the grid from `public/data/meta.json` and write the map's outlines, labels and streets.

## Hosting the data

The live site loads `public/data` from Cloudflare R2 (bucket `boston-311-data`, served at `boston-311-data.peteratwoodmaps.com`) instead of GitHub Pages. The deploy workflow sets `VITE_DATA_URL` to the bucket's folder and leaves the data out of the Pages upload. Local builds without that setting load the copy in `public/data`.

After changing the data, upload it to a new folder (needs a one-time `npx wrangler login`), then point `VITE_DATA_URL` in `.github/workflows/deploy-pages.yml` at that folder:

```powershell
.\scripts\upload_data.ps1 -Bucket boston-311-data -Version <new folder name>
```
