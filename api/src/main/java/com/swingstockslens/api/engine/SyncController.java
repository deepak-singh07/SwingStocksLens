package com.swingstockslens.api.engine;

import com.swingstockslens.api.jobs.JobService;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

/** POST /api/data/sync -- the "Sync Market Data" button. Answers at once
 * with a job id; the engine does the (long) sync in the background and the
 * browser follows it on /api/jobs/{id}/stream. */
@RestController
public class SyncController {

    private final EngineClient engineClient;
    private final JobService jobs;

    public SyncController(EngineClient engineClient, JobService jobs) {
        this.engineClient = engineClient;
        this.jobs = jobs;
    }

    @PostMapping("/api/data/sync")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public Map<String, Long> sync() {
        JobService.Job job = jobs.launch("sync", id -> null, ctx -> {
            ctx.emit("progress", Map.of("step", "Syncing market data (this can take several minutes)", "done", 0, "total", 1));
            EngineClient.SyncResult result = engineClient.sync();
            if (!result.ok()) {
                throw new IllegalStateException(result.message());
            }
            return result.message();
        });
        return Map.of("jobId", job.id());
    }
}
