package com.swingstockslens.api.picks;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import com.swingstockslens.api.engine.EngineClient;
import com.swingstockslens.api.jobs.JobService;
import com.swingstockslens.api.shortlist.ShortlistEntry;
import com.swingstockslens.api.shortlist.ShortlistService;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.sql.SQLException;
import java.time.LocalDate;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;

/**
 * The Find Swing / Find Recovery Picks buttons (the HLD's flow 2): run the
 * queries, save the shortlist at once, then hand it to the Python engine and
 * save each pick the moment the engine reports it. A run that failed part
 * way is resumed by pressing the button again: only the missing picks are
 * asked for, nothing already saved is redone.
 */
@Service
public class FindPicksService {

    private final ShortlistService shortlistService;
    private final DuckDbConnectionFactory duckdb;
    private final EngineClient engine;
    private final PickStore store;
    private final JobService jobs;
    private final JsonMapper json;
    private final int maxPicks;

    public FindPicksService(ShortlistService shortlistService, DuckDbConnectionFactory duckdb, EngineClient engine,
                            PickStore store, JobService jobs, JsonMapper json, @Value("${app.max-picks}") int maxPicks) {
        this.shortlistService = shortlistService;
        this.duckdb = duckdb;
        this.engine = engine;
        this.store = store;
        this.jobs = jobs;
        this.json = json;
        this.maxPicks = maxPicks;
    }

    public JobService.Job start(String mode, LocalDate asOfOverride) throws SQLException {
        LocalDate asOf = asOfOverride != null ? asOfOverride : duckdb.latestDataDate();
        if (asOf == null) {
            throw new IllegalStateException("No data yet -- run Sync Market Data first.");
        }
        long[] runId = new long[1];
        return jobs.launch(mode, jobId -> {
            Optional<Long> resumable = store.findResumableRun(mode, asOf);
            runId[0] = resumable.orElseGet(() -> store.createRun(mode, asOf));
            store.setRunStatus(runId[0], "running");
            return runId[0];
        }, ctx -> {
            try {
                return execute(ctx, mode, asOf, runId[0]);
            } catch (Throwable e) {
                store.setRunStatus(runId[0], "failed");  // what was already saved stays saved
                throw e instanceof RuntimeException re ? re : new RuntimeException(e);
            }
        });
    }

    private String execute(JobService.JobContext ctx, String mode, LocalDate asOf, long runId) throws SQLException {
        ctx.emit("progress", Map.of("step", "Running the " + mode + " queries", "done", 0, "total", 3));

        List<ShortlistEntry> shortlist;
        if (store.shortlistCount(runId) == 0) {
            shortlist = shortlistService.build(mode, asOf);
            store.saveShortlist(runId, shortlist);
        } else {
            shortlist = store.loadShortlist(runId);
        }
        long multi = shortlist.stream().filter(ShortlistEntry::multiQueryHit).count();
        ctx.emit("shortlist_ready", Map.of("count", shortlist.size(), "multi_query", multi));

        if (shortlist.isEmpty()) {
            store.finishRun(runId, "done", null, null);
            return "No stocks passed today's queries.";
        }
        Set<String> alreadyPicked = store.pickedSymbols(runId);
        int remaining = maxPicks - alreadyPicked.size();
        Map<String, Integer> toResearch = new LinkedHashMap<>();
        shortlist.stream().filter(e -> !alreadyPicked.contains(e.symbol()))
                .forEach(e -> toResearch.put(e.symbol(), e.queriesPassed().size()));
        if (toResearch.isEmpty() || remaining <= 0) {
            store.finishRun(runId, "done", null, null);
            return "All picks for this run are already saved.";
        }

        if (!engine.isUp()) {
            throw new EngineClient.EngineException(EngineClient.ENGINE_DOWN);
        }
        ctx.emit("progress", Map.of("step", "Researching " + toResearch.size() + " stocks", "done", 1, "total", 3));

        Set<String> retried = new HashSet<>();
        int[] saved = {0};
        JsonNode[] result = {null};
        engine.research(mode, toResearch, asOf.toString(), alreadyPicked.isEmpty() ? null : remaining, event -> {
            String type = event.path("event").asString();
            String symbol = event.path("symbol").asString();
            switch (type) {
                case "pick_start" -> ctx.emit("step_start", Map.of("step", "N3", "symbol", symbol, "restart", false));
                case "pick_restart" -> {
                    retried.add(symbol);
                    ctx.emit("step_start", Map.of("step", "N3", "symbol", symbol, "restart", true));
                }
                case "text" -> ctx.emit("text", Map.of("symbol", symbol, "text", event.path("text").asString()));
                case "text_reset" -> ctx.emit("text_reset", Map.of("symbol", symbol));
                case "pick_declined" -> ctx.emit("error", Map.of("message", symbol + ": " + event.path("message").asString(), "fatal", false));
                case "pick_ready" -> {
                    long pickId = store.savePick(runId, mode, asOf, event.path("pick"));
                    saved[0]++;
                    Map<String, Object> ready = new LinkedHashMap<>();
                    ready.put("pick_id", pickId);
                    ready.put("symbol", symbol);
                    ready.put("provider", event.path("provider").isNull() ? null : event.path("provider").asString());
                    ready.put("model", event.path("model").isNull() ? null : event.path("model").asString());
                    ready.put("fallback_reason", event.path("fallback_reason").isNull() ? null : event.path("fallback_reason").asString());
                    ctx.emit("pick_ready", ready);
                    if (event.path("judge_score").isNull()) {
                        ctx.emit("error", Map.of("message", symbol + ": saved without a judge score (AI providers were rate limited)",
                                "fatal", false));
                    } else {
                        ctx.emit("judge_score", Map.of("symbol", symbol, "score", event.path("judge_score").asInt(),
                                "retried", retried.contains(symbol)));
                    }
                }
                case "done" -> result[0] = event.path("result");
                case "error" -> throw new EngineClient.EngineException(
                        "Research couldn't finish: " + event.path("message").asString());
                default -> {
                    // events this app doesn't show
                }
            }
        });
        if (result[0] == null) {
            throw new EngineClient.EngineException("Research couldn't finish: the engine's stream ended early.");
        }
        store.finishRun(runId, "done", json.writeValueAsString(result[0].path("notes")),
                json.writeValueAsString(result[0].path("models")));
        return saved[0] + " picks saved";
    }
}
