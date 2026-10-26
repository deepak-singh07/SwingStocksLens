# shortlist

Combines a mode's queries (e.g. M1, M2, M3 for Find Swing Picks) into one
shortlist, per the HLD's "Merging and the 100 cap" section.

- **`ShortlistEntry.java`** — one stock on the shortlist: its symbol,
  which queries it passed, and a score used for ranking.
- **`ShortlistService.java`** — runs every query for a mode, merges the
  results, flags a stock that passed more than one query as a stronger
  candidate, and keeps only the top stocks (100 by default) if more
  passed than that. The ranking score used here is a simple stand-in for
  the HLD's real one (which needs Nifty index data this project doesn't
  fetch yet) — clearly commented in the code as such.

The buttons that use this live in `../picks/`.
