package com.swingstockslens.api.picks;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import com.swingstockslens.api.engine.EngineClient;
import com.swingstockslens.api.jobs.JobBusyException;
import com.swingstockslens.api.jobs.JobService;
import com.swingstockslens.api.query.QueryCatalog;
import com.swingstockslens.api.query.QueryEngine;
import com.swingstockslens.api.shortlist.ShortlistService;
import com.swingstockslens.api.store.AppDatabaseConfig;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.core.simple.JdbcClient;
import tools.jackson.databind.json.JsonMapper;

import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.Statement;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.function.Supplier;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

/** Find Swing Picks and Check Past Picks, end to end against a stub engine. */
class PicksFlowTest {

    private static final LocalDate AS_OF = LocalDate.of(2026, 10, 16);

    @TempDir
    Path tmp;

    StubEngine stub;
    JdbcClient jdbc;
    JsonMapper json = JsonMapper.builder().build();
    JobService jobs;
    PickStore store;
    DuckDbConnectionFactory duckdb;
    FindPicksService find;
    ValidateService validate;

    @BeforeEach
    void setUp() throws Exception {
        stub = new StubEngine();
        Path duck = tmp.resolve("market.duckdb");
        try (Connection c = DriverManager.getConnection("jdbc:duckdb:" + duck); Statement s = c.createStatement()) {
            s.execute("""
                CREATE TABLE daily_metrics (
                    symbol VARCHAR, date DATE, close DOUBLE, high_all_time DOUBLE,
                    market_cap_cr DOUBLE, debt_to_equity DOUBLE, roce_pct DOUBLE, roe_pct DOUBLE,
                    sales_cagr_3y_pct DOUBLE, profit_cagr_3y_pct DOUBLE, pe DOUBLE, promoter_pct DOUBLE,
                    vol_avg_1w DOUBLE, vol_avg_1y DOUBLE, return_1w_pct DOUBLE, down_from_52w_high_pct DOUBLE)
                """);
            s.execute("""
                INSERT INTO daily_metrics VALUES
                    ('AAA', '2026-10-16', 98, 100, 20000, 0.5, 15, 15, 0, 0, 0, 0, 600, 100, 8, 2),
                    ('BBB', '2026-10-16', 98, 100, 20000, 0.5, 15, 15, 0, 0, 0, 0, 100, 100, 1, 2),
                    ('CCC', '2026-10-16', 98, 100, 20000, 0.5, 15, 15, 0, 0, 0, 0, 100, 100, 2, 2)
                """);
            s.execute("CREATE TABLE daily_prices (symbol VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume DOUBLE)");
        }
        duckdb = new DuckDbConnectionFactory(duck.toString());
        jdbc = JdbcClient.create(new AppDatabaseConfig().appDataSource(tmp.resolve("app.db").toString()));
        jobs = new JobService(jdbc, json);
        store = new PickStore(jdbc, json);
        EngineClient engine = new EngineClient(stub.url(), json);
        QueryEngine queryEngine = new QueryEngine();
        ShortlistService shortlist = new ShortlistService(queryEngine, new QueryCatalog(new ClassPathResource("queries.yaml"), queryEngine), duckdb, 100);
        find = new FindPicksService(shortlist, duckdb, engine, store, jobs, json, 10);
        validate = new ValidateService(duckdb, engine, store, jobs, json);
    }

    @AfterEach
    void tearDown() {
        stub.close();
    }

    // ---- helpers ----

    static String pickReady(String symbol, int rank) {
        return """
            {"event":"pick_ready","symbol":"%s","rank":%d,"provider":"gemini","model":"gemini-flash-latest","fallback_reason":null,
             "judge_score":82,"low_confidence":false,
             "pick":{"rank":%d,"symbol":"%s","reason":"strong","sector":"IT","entry":98.0,"target":107.8,"stop":93.1,"window_days":20,
                     "note":"## Why\\nIt broke out. [M:%s:close]","signals":[{"name":"NEAR_ATH","warning":false,"evidence_ids":["M:%s:close"]}],
                     "judge_score":82,"score_parts":{"evidence":30},"unsupported_claims":[],"low_confidence":false,"judge_note":null,
                     "provider":"gemini","model":"gemini-flash-latest","fallback_reason":null,
                     "claims":[{"text":"It broke out.","ids":["M:%s:close"],"values":{"M:%s:close":98.0}}]}}
            """.replace("\n", "").formatted(symbol, rank, rank, symbol, symbol, symbol, symbol, symbol);
    }

    static final String DONE = "{\"event\":\"done\",\"result\":{\"notes\":[\"a note\"],\"models\":{\"n2_rank\":{\"provider\":\"gemini\"}}}}";

    void awaitJob(long jobId) throws InterruptedException {
        until(() -> !"running".equals(jobs.get(jobId).status()));
    }

    static void until(Supplier<Boolean> condition) throws InterruptedException {
        for (int i = 0; i < 200 && !condition.get(); i++) {
            Thread.sleep(25);
        }
        assertThat(condition.get()).as("condition became true in time").isTrue();
    }

    void insertPrices(String symbol, LocalDate firstDay, double[]... ohlc) throws Exception {
        try (Connection c = DriverManager.getConnection("jdbc:duckdb:" + tmp.resolve("market.duckdb")); Statement s = c.createStatement()) {
            for (int i = 0; i < ohlc.length; i++) {
                s.execute("INSERT INTO daily_prices VALUES ('%s', '%s', %f, %f, %f, %f, 1000)".formatted(
                        symbol, firstDay.plusDays(i), ohlc[i][0], ohlc[i][1], ohlc[i][2], ohlc[i][3]));
            }
        }
    }

    private long savedPick(String symbol, int rank) throws Exception {
        stub.research = body -> List.of(pickReady(symbol, rank), DONE);
        JobService.Job job = find.start("swing", null);
        awaitJob(job.id());
        return ((Number) store.picks(null, job.runId()).get(0).get("id")).longValue();
    }

    // ---- Find Swing Picks ----

    @Test
    void saves_the_shortlist_then_each_pick_as_the_engine_reports_it() throws Exception {
        stub.research = body -> List.of("{\"event\":\"pick_start\",\"symbol\":\"AAA\"}",
                "{\"event\":\"text\",\"symbol\":\"AAA\",\"text\":\"hello\"}", pickReady("AAA", 1), pickReady("BBB", 2), DONE);

        JobService.Job job = find.start("swing", null);
        awaitJob(job.id());

        assertThat(jobs.get(job.id()).status()).isEqualTo("done");
        assertThat(jobs.get(job.id()).message()).isEqualTo("2 picks saved");
        Map<String, Object> run = store.run(job.runId()).orElseThrow();
        assertThat(run.get("status")).isEqualTo("done");
        assertThat((List<?>) run.get("shortlist")).hasSize(3);
        assertThat((List<?>) run.get("picks")).hasSize(2);

        long pickId = ((Number) ((Map<?, ?>) ((List<?>) run.get("picks")).get(0)).get("id")).longValue();
        Map<String, Object> pick = store.pick(pickId).orElseThrow();
        assertThat(pick).containsEntry("symbol", "AAA").containsEntry("status", "open").containsEntry("provider", "gemini");
        assertThat((String) pick.get("plan")).contains("98.00").contains("107.80").contains("93.10");
        assertThat((List<?>) pick.get("evidence")).hasSize(1);

        // the engine got the whole shortlist with how many queries each stock passed
        assertThat(stub.researchRequests.get(0)).contains("\"AAA\":2").contains("\"as_of\":\"2026-10-16\"").doesNotContain("max_picks");
    }

    @Test
    void a_pick_the_judge_could_not_score_is_saved_with_no_score() throws Exception {
        String unjudged = pickReady("AAA", 1).replace("\"judge_score\":82", "\"judge_score\":null")
                .replace("\"low_confidence\":false", "\"low_confidence\":true");
        stub.research = body -> List.of(unjudged, DONE);

        JobService.Job job = find.start("swing", null);
        awaitJob(job.id());

        assertThat(jobs.get(job.id()).status()).isEqualTo("done");
        Map<String, Object> pick = store.picks(null, job.runId()).get(0);
        assertThat(pick.get("judgeScore")).isNull();
        assertThat(pick.get("lowConfidence")).isEqualTo(true);
    }

    @Test
    void a_failed_run_is_resumed_and_only_the_missing_stocks_are_researched() throws Exception {
        stub.research = body -> List.of(pickReady("AAA", 1), "{\"event\":\"error\",\"message\":\"boom\"}");
        JobService.Job first = find.start("swing", null);
        awaitJob(first.id());
        assertThat(jobs.get(first.id()).status()).isEqualTo("failed");
        assertThat(jobs.get(first.id()).message()).contains("boom");
        assertThat(store.run(first.runId()).orElseThrow().get("status")).isEqualTo("failed");
        assertThat(store.pickedSymbols(first.runId())).containsExactly("AAA");  // saved before the failure

        stub.research = body -> List.of(pickReady("BBB", 2), DONE);
        JobService.Job second = find.start("swing", null);
        awaitJob(second.id());

        assertThat(second.runId()).isEqualTo(first.runId());  // same run, not a new one
        assertThat(store.pickedSymbols(first.runId())).containsExactly("AAA", "BBB");
        String resumeRequest = stub.researchRequests.get(1);
        assertThat(resumeRequest).doesNotContain("\"AAA\"").contains("\"BBB\"").contains("\"max_picks\":9");
        assertThat(store.run(first.runId()).orElseThrow().get("status")).isEqualTo("done");
    }

    @Test
    void a_second_button_while_a_job_runs_is_refused_with_the_running_jobs_name() throws Exception {
        CountDownLatch release = new CountDownLatch(1);
        jobs.launch("sync", id -> null, ctx -> {
            try {
                release.await();
            } catch (InterruptedException e) {
                throw new RuntimeException(e);
            }
            return "synced";
        });
        assertThatThrownBy(() -> find.start("swing", null))
                .isInstanceOf(JobBusyException.class).hasMessage("Sync Market Data is running, try again when it finishes.");
        release.countDown();
    }

    @Test
    void the_engine_being_down_fails_the_job_in_plain_words_and_keeps_the_shortlist() throws Exception {
        stub.healthy = false;
        JobService.Job job = find.start("swing", null);
        awaitJob(job.id());
        assertThat(jobs.get(job.id()).status()).isEqualTo("failed");
        assertThat(jobs.get(job.id()).message()).isEqualTo("Research engine isn't running. Start it and try again.");
        assertThat((List<?>) store.run(job.runId()).orElseThrow().get("shortlist")).hasSize(3);
    }

    @Test
    void no_stocks_passing_ends_the_run_cleanly() throws Exception {
        try (Connection c = DriverManager.getConnection("jdbc:duckdb:" + tmp.resolve("market.duckdb")); Statement s = c.createStatement()) {
            s.execute("DELETE FROM daily_metrics");
            s.execute("INSERT INTO daily_metrics VALUES ('ZZZ','2026-10-16',50,100,20000,0.5,15,15,0,0,0,0,100,100,1,50)");
        }
        JobService.Job job = find.start("swing", null);
        awaitJob(job.id());
        assertThat(jobs.get(job.id()).status()).isEqualTo("done");
        assertThat(jobs.get(job.id()).message()).isEqualTo("No stocks passed today's queries.");
        assertThat(stub.researchRequests).isEmpty();
    }

    @Test
    void jobs_left_running_by_a_restart_are_marked_failed() {
        jdbc.sql("INSERT INTO jobs (type, status, started_at) VALUES ('swing', 'running', 'x')").update();
        jdbc.sql("INSERT INTO runs (mode, data_as_of, status, created_at) VALUES ('swing', '2026-10-16', 'running', 'x')").update();
        new JobService(jdbc, json).recoverInterruptedJobs();
        assertThat(jdbc.sql("SELECT status || ': ' || message FROM jobs").query(String.class).single())
                .isEqualTo("failed: Last job was interrupted. Run it again.");
        assertThat(jdbc.sql("SELECT status FROM runs").query(String.class).single()).isEqualTo("failed");
    }

    // ---- Check Past Picks ----

    @Test
    void closes_wins_and_losses_saves_each_one_and_sends_them_to_the_engine() throws Exception {
        long aaa = savedPick("AAA", 1);
        long bbb = savedPick("BBB", 1);

        LocalDate d = AS_OF.plusDays(1);
        insertPrices("AAA", d, new double[]{98, 110, 97, 108});   // high 110 >= 107.8 -> win on day 1
        insertPrices("BBB", d, new double[]{98, 99, 92, 93});     // low 92 <= 93.1 -> loss on day 1
        stub.cases = body -> "{\"synced\": [\"" + aaa + "\", \"" + bbb + "\"]}";

        JobService.Job job = validate.start();
        awaitJob(job.id());

        assertThat(jobs.get(job.id()).message()).isEqualTo("2 open picks: 1 win, 1 loss.");
        Map<String, Object> a = store.pick(aaa).orElseThrow();
        assertThat(a).containsEntry("status", "win").containsEntry("daysTaken", 1).containsEntry("closedOn", d.toString())
                .containsEntry("caseSynced", true);
        assertThat(store.pick(bbb).orElseThrow()).containsEntry("status", "loss");
        assertThat(stub.casesRequests.get(0)).contains("\"status\":\"win\"").contains("\"signals\":[\"NEAR_ATH\"]").contains("\"judge_score\":82");
        assertThat(store.openPicks()).isEmpty();
    }

    @Test
    void picks_whose_window_is_not_over_stay_open_and_engine_failures_are_retried_next_time() throws Exception {
        long aaa = savedPick("AAA", 1);
        insertPrices("AAA", AS_OF.plusDays(1), new double[]{98, 100, 97, 99});

        JobService.Job job = validate.start();
        awaitJob(job.id());
        assertThat(jobs.get(job.id()).message()).isEqualTo("1 open pick: 1 still open.");
        assertThat(store.pick(aaa).orElseThrow()).containsEntry("status", "open");
        assertThat(stub.casesRequests).isEmpty();

        // now it hits the stop, but the engine is unreachable for the cases step
        insertPrices("AAA", AS_OF.plusDays(2), new double[]{98, 99, 90, 91});
        stub.close();
        JobService.Job second = validate.start();
        awaitJob(second.id());
        assertThat(jobs.get(second.id()).status()).isEqualTo("done");
        assertThat(jobs.get(second.id()).message()).contains("1 loss").contains("next time");
        assertThat(store.pick(aaa).orElseThrow()).containsEntry("status", "loss").containsEntry("caseSynced", false);
        assertThat(store.unsyncedClosed()).hasSize(1);  // the next press retries just this one
    }

    @Test
    void a_thumbs_down_on_a_closed_pick_queues_it_for_the_engine_again() throws Exception {
        long aaa = savedPick("AAA", 1);
        jdbc.sql("UPDATE picks SET status = 'win', case_synced = 1 WHERE id = ?").param(aaa).update();
        assertThat(store.setRating(aaa, -1)).isTrue();
        assertThat(store.pick(aaa).orElseThrow()).containsEntry("rating", -1).containsEntry("caseSynced", false);
        assertThat(store.setRating(9999, 1)).isFalse();
    }

    @Test
    void summary_reads_like_the_hlds_example() {
        assertThat(ValidateService.summary(12, Map.of("win", 3, "loss", 1), 8)).isEqualTo("12 open picks: 3 wins, 1 loss, 8 still open.");
        assertThat(ValidateService.summary(0, Map.of(), 0)).isEqualTo("No open picks to check.");
    }
}
