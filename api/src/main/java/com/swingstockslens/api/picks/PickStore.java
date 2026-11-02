package com.swingstockslens.api.picks;

import com.swingstockslens.api.shortlist.ShortlistEntry;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.time.Instant;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.TreeSet;

/** Every read and write of the app's own records (runs, shortlists, picks,
 * evidence) -- SQLite, owned by this service. */
@Repository
public class PickStore {

    /** Columns that hold JSON text and go to the browser as real JSON. */
    private static final Set<String> JSON_COLUMNS = Set.of("signals", "score_parts", "unsupported", "queries_passed", "notes", "models");
    private static final Set<String> BOOLEAN_COLUMNS = Set.of("low_confidence", "multi_query", "case_synced");

    private final JdbcClient jdbc;
    private final JsonMapper json;

    public PickStore(JdbcClient jdbc, JsonMapper json) {
        this.jdbc = jdbc;
        this.json = json;
    }

    // ---- runs ----

    public long createRun(String mode, LocalDate asOf) {
        return jdbc.sql("INSERT INTO runs (mode, data_as_of, status, created_at) VALUES (?, ?, 'running', ?) RETURNING id")
                .params(mode, asOf.toString(), Instant.now().toString()).query(Long.class).single();
    }

    /** An unfinished run of this mode at the same data-as-of date: pressing
     * the button again continues it instead of starting over. */
    public Optional<Long> findResumableRun(String mode, LocalDate asOf) {
        return jdbc.sql("SELECT id FROM runs WHERE mode = ? AND data_as_of = ? AND status = 'failed' ORDER BY id DESC LIMIT 1")
                .params(mode, asOf.toString()).query(Long.class).optional();
    }

    public void setRunStatus(long runId, String status) {
        jdbc.sql("UPDATE runs SET status = ? WHERE id = ?").params(status, runId).update();
    }

    public void finishRun(long runId, String status, String notesJson, String modelsJson) {
        jdbc.sql("UPDATE runs SET status = ?, notes = COALESCE(?, notes), models = COALESCE(?, models) WHERE id = ?")
                .params(status, notesJson, modelsJson, runId).update();
    }

    // ---- shortlist ----

    public int shortlistCount(long runId) {
        return jdbc.sql("SELECT COUNT(*) FROM shortlist WHERE run_id = ?").param(runId).query(Integer.class).single();
    }

    public void saveShortlist(long runId, List<ShortlistEntry> entries) {
        for (ShortlistEntry e : entries) {
            jdbc.sql("INSERT OR REPLACE INTO shortlist (run_id, symbol, queries_passed, multi_query, pre_score) VALUES (?, ?, ?, ?, ?)")
                    .params(runId, e.symbol(), json.writeValueAsString(new TreeSet<>(e.queriesPassed())),
                            e.multiQueryHit() ? 1 : 0, e.preScore()).update();
        }
        jdbc.sql("UPDATE runs SET shortlist_size = ? WHERE id = ?").params(entries.size(), runId).update();
    }

    public List<ShortlistEntry> loadShortlist(long runId) {
        return jdbc.sql("SELECT symbol, queries_passed, pre_score FROM shortlist WHERE run_id = ? ORDER BY pre_score DESC, symbol")
                .param(runId).query((rs, i) -> new ShortlistEntry(rs.getString("symbol"),
                        new TreeSet<>(json.readValue(rs.getString("queries_passed"), new tools.jackson.core.type.TypeReference<List<String>>() {
                        })), rs.getDouble("pre_score"))).list();
    }

    // ---- picks ----

    public Set<String> pickedSymbols(long runId) {
        return new TreeSet<>(jdbc.sql("SELECT symbol FROM picks WHERE run_id = ?").param(runId).query(String.class).list());
    }

    /** Saves one finished pick (and the claims behind its thesis) the moment
     * the engine reports it. Saving the same stock twice keeps the first. */
    public long savePick(long runId, String mode, LocalDate asOf, JsonNode pick) {
        String symbol = pick.path("symbol").asString();
        Optional<Long> existing = jdbc.sql("SELECT id FROM picks WHERE run_id = ? AND symbol = ?")
                .params(runId, symbol).query(Long.class).optional();
        if (existing.isPresent()) {
            return existing.get();
        }
        double entry = pick.path("entry").asDouble();
        double target = pick.path("target").asDouble();
        double stop = pick.path("stop").asDouble();
        int window = pick.path("window_days").asInt();
        String plan = String.format("Entry ₹%.2f, target ₹%.2f (+10%%), stop ₹%.2f (-5%%), within %d trading days.",
                entry, target, stop, window);
        long pickId = jdbc.sql("""
                INSERT INTO picks (run_id, symbol, mode, rank, pick_date, entry, target, stop, window_days, thesis, plan, reason,
                                   sector, signals, judge_score, score_parts, unsupported, low_confidence, judge_note,
                                   provider, model, fallback_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                RETURNING id
                """).params(runId, symbol, mode, pick.path("rank").asInt(), asOf.toString(), entry, target, stop, window,
                text(pick, "note"), plan, text(pick, "reason"), text(pick, "sector"),
                json.writeValueAsString(pick.path("signals")), pick.path("judge_score").isNull() ? null : pick.path("judge_score").asInt(),
                json.writeValueAsString(pick.path("score_parts")), json.writeValueAsString(pick.path("unsupported_claims")),
                pick.path("low_confidence").asBoolean() ? 1 : 0, text(pick, "judge_note"),
                text(pick, "provider"), text(pick, "model"), text(pick, "fallback_reason")).query(Long.class).single();

        for (JsonNode claim : pick.path("claims")) {
            for (JsonNode id : claim.path("ids")) {
                JsonNode value = claim.path("values").path(id.asString());
                jdbc.sql("INSERT INTO pick_evidence (pick_id, claim, cited_id, cited_value) VALUES (?, ?, ?, ?)")
                        .params(pickId, claim.path("text").asString(), id.asString(),
                                value.isMissingNode() || value.isNull() ? null : value.asString()).update();
            }
        }
        return pickId;
    }

    private static String text(JsonNode node, String key) {
        JsonNode value = node.path(key);
        return value.isMissingNode() || value.isNull() ? null : value.asString();
    }

    // ---- outcomes ----

    public List<Map<String, Object>> openPicks() {
        return jdbc.sql("SELECT id, symbol, mode, pick_date, entry, window_days FROM picks WHERE status = 'open' ORDER BY id")
                .query().listOfRows();
    }

    public void closePick(long pickId, OutcomeLabeler.Outcome outcome, LocalDate noDataDate) {
        LocalDate closedOn = outcome.closedOn() != null ? outcome.closedOn() : noDataDate;
        jdbc.sql("""
                UPDATE picks SET status = ?, closed_on = ?, days_taken = ?, max_gain_pct = ?, max_drop_pct = ?,
                                 end_return_pct = ?, case_synced = 0
                WHERE id = ?
                """).params(outcome.status(), closedOn == null ? null : closedOn.toString(), outcome.daysTaken(),
                outcome.maxGainPct(), outcome.maxDropPct(), outcome.endReturnPct(), pickId).update();
    }

    /** Closed picks whose result has not reached the engine's `cases` yet. */
    public List<Map<String, Object>> unsyncedClosed() {
        return jdbc.sql("""
                SELECT id, mode, sector, signals, judge_score, status, end_return_pct, rating, low_confidence
                FROM picks WHERE status != 'open' AND case_synced = 0 ORDER BY id
                """).query().listOfRows();
    }

    public void markSynced(Set<String> pickIds) {
        for (String id : pickIds) {
            jdbc.sql("UPDATE picks SET case_synced = 1 WHERE id = ?").param(Long.parseLong(id)).update();
        }
    }

    public boolean setRating(long pickId, Integer rating) {
        int changed = jdbc.sql("""
                UPDATE picks SET rating = ?, case_synced = CASE WHEN status = 'open' THEN case_synced ELSE 0 END WHERE id = ?
                """).params(rating, pickId).update();
        return changed > 0;
    }

    // ---- reads for the browser ----

    public List<Map<String, Object>> runs() {
        return rows(jdbc.sql("""
                SELECT r.id, r.mode, r.data_as_of, r.status, r.shortlist_size, r.created_at,
                       (SELECT COUNT(*) FROM picks p WHERE p.run_id = r.id) AS pick_count
                FROM runs r ORDER BY r.id DESC
                """).query().listOfRows());
    }

    public Optional<Map<String, Object>> run(long runId) {
        List<Map<String, Object>> found = rows(jdbc.sql("SELECT * FROM runs WHERE id = ?").param(runId).query().listOfRows());
        if (found.isEmpty()) {
            return Optional.empty();
        }
        Map<String, Object> run = found.get(0);
        run.put("shortlist", rows(jdbc.sql("""
                SELECT s.symbol, s.queries_passed, s.multi_query, s.pre_score, p.id AS pick_id
                FROM shortlist s LEFT JOIN picks p ON p.run_id = s.run_id AND p.symbol = s.symbol
                WHERE s.run_id = ? ORDER BY s.pre_score DESC, s.symbol
                """).param(runId).query().listOfRows()));
        run.put("picks", picks(null, runId));
        return Optional.of(run);
    }

    /** Pick summaries (no thesis text), optionally for one status or run. */
    public List<Map<String, Object>> picks(String status, Long runId) {
        StringBuilder sql = new StringBuilder("""
                SELECT id, run_id, symbol, mode, rank, pick_date, entry, target, stop, window_days, reason, sector,
                       judge_score, low_confidence, provider, model, fallback_reason, status, closed_on, days_taken,
                       max_gain_pct, max_drop_pct, end_return_pct, rating
                FROM picks WHERE 1 = 1
                """);
        List<Object> params = new ArrayList<>();
        if (status != null) {
            sql.append(" AND status = ?");
            params.add(status);
        }
        if (runId != null) {
            sql.append(" AND run_id = ?");
            params.add(runId);
        }
        sql.append(" ORDER BY run_id DESC, rank, id");
        return rows(jdbc.sql(sql.toString()).params(params).query().listOfRows());
    }

    public Optional<Map<String, Object>> pick(long pickId) {
        List<Map<String, Object>> found = rows(jdbc.sql("SELECT * FROM picks WHERE id = ?").param(pickId).query().listOfRows());
        if (found.isEmpty()) {
            return Optional.empty();
        }
        Map<String, Object> pick = found.get(0);
        // Claims grouped: one entry per sentence with the numbers / announcements it cites.
        Map<String, Map<String, Object>> byClaim = new LinkedHashMap<>();
        for (Map<String, Object> row : jdbc.sql("SELECT claim, cited_id, cited_value FROM pick_evidence WHERE pick_id = ? ORDER BY id")
                .param(pickId).query().listOfRows()) {
            Map<String, Object> claim = byClaim.computeIfAbsent((String) row.get("claim"), c -> {
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("claim", c);
                m.put("cites", new ArrayList<Map<String, Object>>());
                return m;
            });
            Map<String, Object> cite = new LinkedHashMap<>();
            cite.put("id", row.get("cited_id"));
            cite.put("value", row.get("cited_value"));
            @SuppressWarnings("unchecked")
            List<Map<String, Object>> cites = (List<Map<String, Object>>) claim.get("cites");
            cites.add(cite);
        }
        pick.put("evidence", new ArrayList<>(byClaim.values()));
        return Optional.of(pick);
    }

    /** snake_case columns -> camelCase keys, JSON text -> JSON, 0/1 -> booleans. */
    private List<Map<String, Object>> rows(List<Map<String, Object>> raw) {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> row : raw) {
            Map<String, Object> converted = new LinkedHashMap<>();
            row.forEach((column, value) -> {
                Object v = value;
                if (v instanceof String s && JSON_COLUMNS.contains(column)) {
                    v = json.readTree(s);
                } else if (BOOLEAN_COLUMNS.contains(column) && v instanceof Number n) {
                    v = n.intValue() != 0;
                }
                converted.put(camel(column), v);
            });
            out.add(converted);
        }
        return out;
    }

    private static String camel(String snake) {
        StringBuilder out = new StringBuilder();
        boolean upper = false;
        for (char c : snake.toCharArray()) {
            if (c == '_') {
                upper = true;
            } else {
                out.append(upper ? Character.toUpperCase(c) : c);
                upper = false;
            }
        }
        return out.toString();
    }
}
