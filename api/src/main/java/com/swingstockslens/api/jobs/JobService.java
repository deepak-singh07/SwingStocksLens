package com.swingstockslens.api.jobs;

import jakarta.annotation.PostConstruct;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Function;

/**
 * Runs one button press at a time as a background job and lets the browser
 * follow it as a live event stream (the HLD's "Button calls return a job_id
 * straight away"). Jobs are recorded in SQLite; events are kept in memory
 * so a browser that connects late still sees everything from the start.
 */
@Service
public class JobService {

    public static final String INTERRUPTED = "Last job was interrupted. Run it again.";

    /** What a running job uses to report progress. */
    public interface JobContext {
        long jobId();

        void emit(String type, Object data);
    }

    public record Job(long id, String type, String status, Long runId, String startedAt, String endedAt, String message) {
    }

    private static final Map<String, String> LABELS = Map.of(
            "sync", "Sync Market Data", "swing", "Find Swing Picks", "recovery", "Find Recovery Picks",
            "validate", "Check Past Picks");

    private final JdbcClient jdbc;
    private final JsonMapper json;
    private final ExecutorService executor = Executors.newCachedThreadPool();
    private final Map<Long, Stream> streams = new ConcurrentHashMap<>();

    public JobService(JdbcClient jdbc, JsonMapper json) {
        this.jdbc = jdbc;
        this.json = json;
    }

    /** On startup nothing can really be running: whatever the last run left
     * "running" was cut off. What it already saved stays saved. */
    @PostConstruct
    public void recoverInterruptedJobs() {
        jdbc.sql("UPDATE jobs SET status = 'failed', ended_at = ?, message = ? WHERE status = 'running'")
                .params(now(), INTERRUPTED).update();
        jdbc.sql("UPDATE runs SET status = 'failed' WHERE status = 'running'").update();
    }

    /**
     * Starts a job if none is running. `prepare` runs first, on the caller's
     * thread, and returns the run id (or null) so the HTTP answer can carry
     * it; `work` then runs in the background and returns the final summary.
     * Throws JobBusyException for a second press while one job is running.
     */
    public Job launch(String type, Function<Long, Long> prepare, Function<JobContext, String> work) {
        long jobId;
        synchronized (this) {
            List<Map<String, Object>> running = jdbc.sql("SELECT type FROM jobs WHERE status = 'running'").query().listOfRows();
            if (!running.isEmpty()) {
                throw new JobBusyException(LABELS.getOrDefault((String) running.get(0).get("type"), "Another job")
                        + " is running, try again when it finishes.");
            }
            jobId = jdbc.sql("INSERT INTO jobs (type, status, started_at) VALUES (?, 'running', ?) RETURNING id")
                    .params(type, now()).query(Long.class).single();
        }
        Stream stream = new Stream();
        streams.put(jobId, stream);

        Long runId;
        try {
            runId = prepare.apply(jobId);
        } catch (RuntimeException e) {
            finish(jobId, stream, "failed", e.getMessage() == null ? e.toString() : e.getMessage());
            throw e;
        }
        if (runId != null) {
            jdbc.sql("UPDATE jobs SET run_id = ? WHERE id = ?").params(runId, jobId).update();
        }
        JobContext context = new JobContext() {
            public long jobId() {
                return jobId;
            }

            public void emit(String eventType, Object data) {
                stream.add(eventType, json.writeValueAsString(data));
            }
        };
        executor.submit(() -> {
            try {
                String summary = work.apply(context);
                finish(jobId, stream, "done", summary);
            } catch (Throwable e) {
                String message = e.getMessage() == null ? e.toString() : e.getMessage();
                finish(jobId, stream, "failed", message);
            }
        });
        return get(jobId);
    }

    private void finish(long jobId, Stream stream, String status, String message) {
        jdbc.sql("UPDATE jobs SET status = ?, ended_at = ?, message = ? WHERE id = ? AND status = 'running'")
                .params(status, now(), message, jobId).update();
        if (status.equals("done")) {
            stream.add("done", json.writeValueAsString(Map.of("summary", message == null ? "" : message)));
        } else {
            stream.add("error", json.writeValueAsString(Map.of("message", message, "fatal", true)));
        }
        stream.close();
    }

    public Job get(long jobId) {
        return jdbc.sql("SELECT * FROM jobs WHERE id = ?").param(jobId).query(this::toJob).optional().orElse(null);
    }

    public Job running() {
        return jdbc.sql("SELECT * FROM jobs WHERE status = 'running' ORDER BY id DESC LIMIT 1")
                .query(this::toJob).optional().orElse(null);
    }

    private Job toJob(java.sql.ResultSet rs, int row) throws java.sql.SQLException {
        long runId = rs.getLong("run_id");
        Long run = rs.wasNull() ? null : runId;  // must be asked right after reading the column
        return new Job(rs.getLong("id"), rs.getString("type"), rs.getString("status"), run,
                rs.getString("started_at"), rs.getString("ended_at"), rs.getString("message"));
    }

    /** Replays everything the job has said so far, then follows it live. */
    public SseEmitter subscribe(long jobId) {
        SseEmitter emitter = new SseEmitter(0L);
        Stream stream = streams.get(jobId);
        if (stream != null) {
            stream.subscribe(emitter);
            return emitter;
        }
        // No in-memory history (the app restarted): answer with the recorded outcome.
        Job job = get(jobId);
        try {
            if (job == null) {
                emitter.send(SseEmitter.event().name("error").data(
                        json.writeValueAsString(Map.of("message", "No such job.", "fatal", true)), MediaType.APPLICATION_JSON));
            } else if (job.status().equals("done")) {
                emitter.send(SseEmitter.event().name("done").data(
                        json.writeValueAsString(Map.of("summary", job.message() == null ? "" : job.message())), MediaType.APPLICATION_JSON));
            } else {
                emitter.send(SseEmitter.event().name("error").data(
                        json.writeValueAsString(Map.of("message", job.message() == null ? INTERRUPTED : job.message(), "fatal", true)),
                        MediaType.APPLICATION_JSON));
            }
        } catch (IOException ignored) {
            // the browser already left
        }
        emitter.complete();
        return emitter;
    }

    private static String now() {
        return Instant.now().toString();
    }

    /** A job's event history plus the browsers currently following it. */
    private static final class Stream {
        private final List<String[]> events = new ArrayList<>();
        private final List<SseEmitter> emitters = new ArrayList<>();
        private boolean closed;

        synchronized void add(String type, String data) {
            events.add(new String[]{type, data});
            emitters.removeIf(e -> !send(e, type, data));
        }

        synchronized void subscribe(SseEmitter emitter) {
            for (String[] event : events) {
                if (!send(emitter, event[0], event[1])) {
                    return;
                }
            }
            if (closed) {
                emitter.complete();
            } else {
                emitters.add(emitter);
                emitter.onCompletion(() -> remove(emitter));
                emitter.onTimeout(() -> remove(emitter));
            }
        }

        private synchronized void remove(SseEmitter emitter) {
            emitters.remove(emitter);
        }

        synchronized void close() {
            closed = true;
            emitters.forEach(SseEmitter::complete);
            emitters.clear();
        }

        private static boolean send(SseEmitter emitter, String type, String data) {
            try {
                emitter.send(SseEmitter.event().name(type).data(data, MediaType.APPLICATION_JSON));
                return true;
            } catch (IOException | IllegalStateException e) {
                return false;  // the browser went away
            }
        }
    }
}
