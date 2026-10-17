package com.swingstockslens.api.shortlist;

import java.util.Set;

/** One stock on a Find Swing/Recovery Picks shortlist. `queriesPassed` is
 * which of the mode's queries (e.g. "M1", "M3") matched it -- passing more
 * than one is the HLD's MULTI_QUERY_HIT signal. */
public record ShortlistEntry(String symbol, Set<String> queriesPassed, double preScore) {

    public boolean multiQueryHit() {
        return queriesPassed.size() > 1;
    }
}
