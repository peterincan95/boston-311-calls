# Boston 311 Calls

## Branches and releases

- `dev` is the default branch; `main` is production and deploys to GitHub Pages
  on every push. Branch feature work from `dev` and open PRs into `dev`.
  Releases are a `dev` → `main` PR. Never commit or push straight to `main`.
- Commit, push and open PRs only when the user asks.
- When the user asks for a release, do all of it:
  1. Open a `dev` → `main` PR listing the PRs going live, and merge it with a
     merge commit, without deleting `dev`.
  2. Wait for the "Deploy to GitHub Pages" workflow run to finish, then check
     the live site (new code served, data loads, filters and timeline work).
  3. Sync the release merge commit back with a `main` → `dev` PR, merged
     without deleting `main` (so no `--delete-branch`), then pull `dev`
     locally. This keeps the next release PR showing only new work.
- Everything in `public/` goes live on release, so don't put local-only tools
  or secrets there.

## Working agreements

- On new features, outline the plan and open questions first; write no code
  until the user replies. When asked for options or recommendations, recommend
  and wait.
- Mockups set the layout, not the details.
- Don't write user-facing copy unless asked. Use Lorem ipsum placeholders kept
  in one place, such as the `COPY` object in `src/InfoPanel.tsx`.
- Never commit the raw data in `data/` or the ArcGIS project in `gis/`. The
  processed files in `public/data` are committed.
- The menu hierarchy is Subject → Reason → Type. In the code a reason is a
  "subject" run, a subject is a group, and a type is a detail (see README).
