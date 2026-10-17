package com.swingstockslens.api.query;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * The field names your queries can use, and the daily_metrics column each
 * one reads from. Matches the HLD's "Field names and their columns" table
 * exactly -- if a field is added to a query, it has to be added here too.
 */
public final class FieldCatalog {

    private static final Map<String, String> COLUMN_BY_NORMALIZED_NAME = new LinkedHashMap<>();
    private static final Map<String, String> DISPLAY_NAME_BY_NORMALIZED_NAME = new LinkedHashMap<>();

    private static void register(String displayName, String column) {
        String key = normalize(displayName);
        COLUMN_BY_NORMALIZED_NAME.put(key, column);
        DISPLAY_NAME_BY_NORMALIZED_NAME.put(key, displayName);
    }

    static {
        register("Current price", "close");
        register("High price all time", "high_all_time");
        register("Down from 52w high", "down_from_52w_high_pct");
        register("Market Capitalization", "market_cap_cr");
        register("Debt to equity", "debt_to_equity");
        register("Return on capital employed", "roce_pct");
        register("Return on equity", "roe_pct");
        register("Sales growth 3Years", "sales_cagr_3y_pct");
        register("Profit growth 3Years", "profit_cagr_3y_pct");
        register("Price to Earning", "pe");
        register("Promoter holding", "promoter_pct");
        register("Volume 1week average", "vol_avg_1w");
        register("Volume 1year average", "vol_avg_1y");
        register("Return over 1week", "return_1w_pct");
    }

    private FieldCatalog() {
    }

    /** Ignores case and collapses/trims whitespace, per the HLD's "Field names ... matched ignoring
     * upper/lower case and extra spaces" rule. */
    public static String normalize(String rawName) {
        return rawName.trim().toLowerCase().replaceAll("\\s+", " ");
    }

    public static boolean isKnown(String rawName) {
        return COLUMN_BY_NORMALIZED_NAME.containsKey(normalize(rawName));
    }

    /** @throws UnknownFieldException if rawName isn't in the catalog. */
    public static String columnFor(String rawName) {
        String column = COLUMN_BY_NORMALIZED_NAME.get(normalize(rawName));
        if (column == null) {
            throw new UnknownFieldException(rawName, closestMatch(rawName));
        }
        return column;
    }

    /** The catalog's known display name closest to `rawName`, or null if nothing is close enough
     * to be worth suggesting. Used for the HLD's "Did you mean '...'?" error message. */
    static String closestMatch(String rawName) {
        String target = normalize(rawName);
        String best = null;
        int bestDistance = Integer.MAX_VALUE;
        for (String candidate : DISPLAY_NAME_BY_NORMALIZED_NAME.keySet()) {
            int distance = levenshtein(target, candidate);
            if (distance < bestDistance) {
                bestDistance = distance;
                best = candidate;
            }
        }
        // Only suggest when the typo is small relative to the name's length --
        // otherwise a wildly different field would get a misleading suggestion.
        if (best == null || bestDistance > Math.max(3, best.length() / 3)) {
            return null;
        }
        return DISPLAY_NAME_BY_NORMALIZED_NAME.get(best);
    }

    private static int levenshtein(String a, String b) {
        int[] previous = new int[b.length() + 1];
        int[] current = new int[b.length() + 1];
        for (int j = 0; j <= b.length(); j++) {
            previous[j] = j;
        }
        for (int i = 1; i <= a.length(); i++) {
            current[0] = i;
            for (int j = 1; j <= b.length(); j++) {
                int cost = a.charAt(i - 1) == b.charAt(j - 1) ? 0 : 1;
                current[j] = Math.min(Math.min(previous[j] + 1, current[j - 1] + 1), previous[j - 1] + cost);
            }
            int[] swap = previous;
            previous = current;
            current = swap;
        }
        return previous[b.length()];
    }
}
