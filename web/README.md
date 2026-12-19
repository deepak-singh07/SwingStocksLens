# web

The browser app (React + TypeScript, built with Vite). It only ever talks to
the Spring Boot service (`/api/...`); in development Vite forwards those calls
to `http://localhost:8080`.

## What you can do

- **Four actions:** the home page highlights Find Swing Picks and Find
  Recovery Picks, with Sync Market Data and Check Past Picks as secondary
  actions. They are disabled while a job runs (even after a page reload), and
  a stale-data warning ("Data is 3 days old. Sync first?") appears before a
  Find run. The header includes the SwingStocksLens magnifier mark and data
  freshness.
- **Live view of a job:** the step it is on, the shortlist size, each note as it
  is written, and every pick as it is saved with its judge score and which AI
  model wrote it.
- **Runs and open picks** on the home page; a run page with its picks and the
  whole shortlist.
- **Pick page:** short first. A summary card (why it could move, evidence
  against, what to watch, the fired signals), the plan with entry, target and stop,
  and the price chart are always shown. The full note, the evidence behind it and
  the reviewer's scores are collapsed until opened. The full note is shown crisp:
  at most 3 short points per section (2 for "Cause and effect"), the lead sentence
  first, each point cut to about 28 words, with "Show full wording" for the
  complete text the model wrote. Each point has a small "i": hover for the
  measurements behind it, click to open the evidence table at those rows. The
  reviewer's list of unsupported claims is kept to about 180 words. Then the outcome once closed, and thumbs up/down.

## Files

- **`src/App.tsx`** — page layout, buttons, routing (`#/`, `#/run/ID`, `#/pick/ID`).
- **`src/api.ts`** — every call to the server, and the live event stream.
- **`src/types.ts`**, **`src/format.ts`** — data shapes and display helpers.
- **`src/components/`** — `JobPanel` (live job), `Lists` (tables), `RunView`,
  `PickView`, `Evidence` (the grouped, numbered table of what the note cites),
  `PriceChart` (plain SVG, no chart library), `Markdown` (the note with footnotes).
- **`src/notes.ts`** — pure helpers for a note: the summary sentences, the
  footnote numbers, readable labels and groups for measurements.
  `ErrorBoundary` (a message and Reload button if a page fails to draw).
- **`src/styles.css`** — all styling, with a dark theme that follows your system.

## Running it

    cd web
    npm install
    npm run dev      # http://localhost:5173, needs the Spring Boot service on :8080
    npm run build    # type-check and build into dist/
