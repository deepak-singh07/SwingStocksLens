# web

The browser app (React + TypeScript, built with Vite). It only ever talks to
the Spring Boot service (`/api/...`); in development Vite forwards those calls
to `http://localhost:8080`.

## What you can do

- **Four buttons:** Sync Market Data, Find Swing Picks, Find Recovery Picks,
  Check Past Picks. They are disabled while a job runs (even after a page
  reload), and a stale-data warning ("Data is 3 days old. Sync first?") appears
  before a Find run.
- **Live view of a job:** the step it is on, the shortlist size, each note as it
  is written, and every pick as it is saved with its judge score and which AI
  model wrote it.
- **Runs and open picks** on the home page; a run page with its picks and the
  whole shortlist.
- **Pick page:** price chart with the entry, target and stop levels, the plan,
  fired signals, the thesis with evidence chips (hover a chip to see the
  number or announcement it cites), the reviewer's score breakdown and any
  claims it could not support, the outcome once closed, and thumbs up/down.

## Files

- **`src/App.tsx`** — page layout, buttons, routing (`#/`, `#/run/ID`, `#/pick/ID`).
- **`src/api.ts`** — every call to the server, and the live event stream.
- **`src/types.ts`**, **`src/format.ts`** — data shapes and display helpers.
- **`src/components/`** — `JobPanel` (live job), `Lists` (tables), `RunView`,
  `PickView`, `PriceChart` (plain SVG, no chart library), `Markdown` (thesis
  with evidence chips).
  `ErrorBoundary` (a message and Reload button if a page fails to draw).
- **`src/styles.css`** — all styling, with a dark theme that follows your system.

## Running it

    cd web
    npm install
    npm run dev      # http://localhost:5173, needs the Spring Boot service on :8080
    npm run build    # type-check and build into dist/
