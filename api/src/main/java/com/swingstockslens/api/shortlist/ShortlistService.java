package com.swingstockslens.api.shortlist;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import com.swingstockslens.api.query.QueryCatalog;
import com.swingstockslens.api.query.QueryDefinition;
import com.swingstockslens.api.query.QueryEngine;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.sql.Connection;
import java.sql.Date;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.stream.Collectors;

/**
 * Runs a mode's queries, merges the results, flags stocks that passed
 * more than one query, and keeps at most `cap` by a pre-score -- the HLD's
 * "Merging and the 100 cap" section.
 */
@Service
public class ShortlistService {

    private final QueryEngine queryEngine;
    private final QueryCatalog queryCatalog;
    private final DuckDbConnectionFactory connections;
    private final int cap;

    public ShortlistService(
            QueryEngine queryEngine, QueryCatalog queryCatalog, DuckDbConnectionFactory connections,
            @Value("${app.shortlist-cap}") int cap
    ) {
        this.queryEngine = queryEngine;
        this.queryCatalog = queryCatalog;
        this.connections = connections;
        this.cap = cap;
    }

    public List<ShortlistEntry> build(String mode, LocalDate asOfDate) throws SQLException {
        List<QueryDefinition> definitions = queryCatalog.forMode(mode);
        if (definitions.isEmpty()) {
            throw new IllegalArgumentException("Unknown mode '" + mode + "'");
        }

        try (Connection connection = connections.openReadOnly()) {
            Map<String, Set<String>> queriesBySymbol = new LinkedHashMap<>();
            for (QueryDefinition definition : definitions) {
                for (String symbol : queryEngine.run(connection, definition.text(), asOfDate)) {
                    queriesBySymbol.computeIfAbsent(symbol, s -> new TreeSet<>()).add(definition.name());
                }
            }

            Map<String, Double> preScores = preScores(connection, mode, queriesBySymbol.keySet(), asOfDate);

            List<ShortlistEntry> entries = queriesBySymbol.entrySet().stream()
                    .map(e -> new ShortlistEntry(e.getKey(), e.getValue(), preScores.getOrDefault(e.getKey(), 0.0)))
                    .sorted(Comparator.comparingDouble(ShortlistEntry::preScore).reversed())
                    .collect(Collectors.toList());

            return entries.size() > cap ? entries.subList(0, cap) : entries;
        }
    }

    /**
     * A crude stand-in for the HLD's real pre-score (relative strength vs
     * Nifty for Momentum, a quality score for Recovery) -- that needs
     * index_prices, which Phase 1/2 deliberately deferred (see engine's
     * README). Using 1-week return and avg(ROCE, ROE) instead, as an
     * honestly-labelled placeholder, not a finished ranking.
     */
    private Map<String, Double> preScores(
            Connection connection, String mode, Set<String> symbols, LocalDate asOfDate
    ) throws SQLException {
        if (symbols.isEmpty()) {
            return Map.of();
        }
        String scoreExpression = mode.equalsIgnoreCase("recovery") ? "(roce_pct + roe_pct) / 2" : "return_1w_pct";
        String placeholders = symbols.stream().map(s -> "?").collect(Collectors.joining(","));
        String sql = "SELECT symbol, " + scoreExpression + " AS score FROM daily_metrics "
                + "WHERE date = ? AND symbol IN (" + placeholders + ")";

        try (PreparedStatement statement = connection.prepareStatement(sql)) {
            statement.setDate(1, Date.valueOf(asOfDate));
            int index = 2;
            for (String symbol : symbols) {
                statement.setString(index++, symbol);
            }
            try (ResultSet resultSet = statement.executeQuery()) {
                Map<String, Double> scores = new HashMap<>();
                while (resultSet.next()) {
                    Object score = resultSet.getObject("score");
                    scores.put(resultSet.getString("symbol"), score == null ? 0.0 : ((Number) score).doubleValue());
                }
                return scores;
            }
        }
    }
}
