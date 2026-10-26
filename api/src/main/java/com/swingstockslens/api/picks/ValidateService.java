package com.swingstockslens.api.picks;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import com.swingstockslens.api.engine.EngineClient;
import com.swingstockslens.api.jobs.JobService;
import org.springframework.stereotype.Service;
import tools.jackson.databind.json.JsonMapper;

import java.sql.Connection;
import java.sql.Date;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * The Check Past Picks button (the HLD's flow 3): walk every open pick
 * forward through the price data, one at a time, saving each result at once;
 * then send newly closed picks to the engine so its `cases` learn from them.
 * Both halves are safe to repeat after a failure -- closed picks are no
 * longer open, and picks not yet confirmed by the engine stay unsynced.
 */
@Service
public class ValidateService {

    private final DuckDbConnectionFactory duckdb;
    private final EngineClient engine;
    private final PickStore store;
    private final JobService jobs;
    private final JsonMapper json;

    public ValidateService(DuckDbConnectionFactory duckdb, EngineClient engine, PickStore store, JobService jobs, JsonMapper json) {
        this.duckdb = duckdb;
        this.engine = engine;
        this.store = store;
        this.jobs = jobs;
        this.json = json;
    }

    public JobService.Job start() {
        return jobs.launch("validate", id -> null, this::execute);
    }

    private String execute(JobService.JobContext ctx) {
        List<Map<String, Object>> open = store.openPicks();
        Map<String, Integer> counts = new LinkedHashMap<>();
        int stillOpen = 0;

        if (!open.isEmpty()) {
            try (Connection connection = duckdb.openReadOnly()) {
                LocalDate latest = latestPriceDate(connection);
                for (int i = 0; i < open.size(); i++) {
                    Map<String, Object> pick = open.get(i);
                    String symbol = (String) pick.get("symbol");
                    ctx.emit("progress", Map.of("step", "Checking " + symbol, "done", i, "total", open.size()));

                    long pickId = ((Number) pick.get("id")).longValue();
                    int window = ((Number) pick.get("window_days")).intValue();
                    double entry = ((Number) pick.get("entry")).doubleValue();
                    LocalDate pickDate = LocalDate.parse((String) pick.get("pick_date"));

                    List<OutcomeLabeler.Bar> bars = barsAfter(connection, symbol, pickDate, window);
                    boolean stopped = latest != null && !hasPrice(connection, symbol, latest);
                    OutcomeLabeler.Outcome outcome = OutcomeLabeler.label(entry, bars, window, stopped);
                    if (outcome.status().equals("open")) {
                        stillOpen++;
                    } else {
                        store.closePick(pickId, outcome, latest);  // saved before the next pick is looked at
                        counts.merge(outcome.status(), 1, Integer::sum);
                    }
                }
            } catch (SQLException e) {
                throw new IllegalStateException("Couldn't read prices: " + e.getMessage(), e);
            }
        }

        String sync = syncCases(ctx);
        return summary(open.size(), counts, stillOpen) + sync;
    }

    /** Tells the engine about closed picks it hasn't confirmed yet. */
    private String syncCases(JobService.JobContext ctx) {
        List<Map<String, Object>> unsynced = store.unsyncedClosed();
        if (unsynced.isEmpty()) {
            return "";
        }
        List<Map<String, Object>> payload = new ArrayList<>();
        for (Map<String, Object> row : unsynced) {
            Map<String, Object> c = new LinkedHashMap<>();
            c.put("pick_id", String.valueOf(row.get("id")));
            c.put("mode", row.get("mode"));
            c.put("sector", row.get("sector"));
            List<String> signals = new ArrayList<>();
            if (row.get("signals") != null) {
                json.readTree((String) row.get("signals")).forEach(s -> signals.add(s.path("name").asString()));
            }
            c.put("signals", signals);
            c.put("judge_score", row.get("judge_score") == null ? 0 : row.get("judge_score"));
            c.put("status", row.get("status"));
            c.put("end_return_pct", row.get("end_return_pct"));
            c.put("rating", row.get("rating"));
            c.put("low_confidence", ((Number) row.get("low_confidence")).intValue() != 0);
            payload.add(c);
        }
        ctx.emit("progress", Map.of("step", "Sending " + payload.size() + " results to the research engine", "done", 0, "total", payload.size()));
        try {
            Set<String> synced = engine.updateCases(payload);
            store.markSynced(synced);
            return synced.size() == payload.size() ? "" : " " + (payload.size() - synced.size()) + " result(s) will be sent next time.";
        } catch (EngineClient.EngineException e) {
            ctx.emit("error", Map.of("message", "Results were saved but couldn't be sent to the research engine yet (" + e.getMessage()
                    + "). They will be sent next time.", "fatal", false));
            return " Results will be sent to the research engine next time.";
        }
    }

    static String summary(int checked, Map<String, Integer> counts, int stillOpen) {
        if (checked == 0) {
            return "No open picks to check.";
        }
        List<String> parts = new ArrayList<>();
        int wins = counts.getOrDefault("win", 0);
        int losses = counts.getOrDefault("loss", 0);
        int timeouts = counts.getOrDefault("timeout", 0);
        int noData = counts.getOrDefault("no_data", 0);
        if (wins > 0) parts.add(wins + (wins == 1 ? " win" : " wins"));
        if (losses > 0) parts.add(losses + (losses == 1 ? " loss" : " losses"));
        if (timeouts > 0) parts.add(timeouts + (timeouts == 1 ? " time-out" : " time-outs"));
        if (noData > 0) parts.add(noData + " with no data");
        if (stillOpen > 0) parts.add(stillOpen + " still open");
        return checked + (checked == 1 ? " open pick: " : " open picks: ") + String.join(", ", parts) + ".";
    }

    private static LocalDate latestPriceDate(Connection connection) throws SQLException {
        try (var statement = connection.createStatement(); ResultSet rs = statement.executeQuery("SELECT max(date) FROM daily_prices")) {
            return rs.next() ? rs.getObject(1, LocalDate.class) : null;
        }
    }

    private static boolean hasPrice(Connection connection, String symbol, LocalDate day) throws SQLException {
        try (PreparedStatement statement = connection.prepareStatement("SELECT 1 FROM daily_prices WHERE symbol = ? AND date = ?")) {
            statement.setString(1, symbol);
            statement.setDate(2, Date.valueOf(day));
            try (ResultSet rs = statement.executeQuery()) {
                return rs.next();
            }
        }
    }

    private static List<OutcomeLabeler.Bar> barsAfter(Connection connection, String symbol, LocalDate after, int window) throws SQLException {
        String sql = "SELECT date, open, high, low, close FROM daily_prices WHERE symbol = ? AND date > ? ORDER BY date LIMIT ?";
        try (PreparedStatement statement = connection.prepareStatement(sql)) {
            statement.setString(1, symbol);
            statement.setDate(2, Date.valueOf(after));
            statement.setInt(3, window);
            try (ResultSet rs = statement.executeQuery()) {
                List<OutcomeLabeler.Bar> bars = new ArrayList<>();
                while (rs.next()) {
                    bars.add(new OutcomeLabeler.Bar(rs.getObject(1, LocalDate.class), rs.getDouble(2), rs.getDouble(3),
                            rs.getDouble(4), rs.getDouble(5)));
                }
                return bars;
            }
        }
    }
}
