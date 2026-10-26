package com.swingstockslens.api.picks;

import com.swingstockslens.api.jobs.JobService;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

import java.sql.SQLException;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/** The pick buttons and everything the browser reads about runs and picks
 * (the HLD's "Browser -> Spring Boot" table). Buttons answer at once with a
 * job id; progress follows on GET /api/jobs/{id}/stream. */
@RestController
public class PicksController {

    public record Started(long jobId, Long runId) {
    }

    public record Feedback(Integer rating) {
    }

    private final FindPicksService findPicks;
    private final ValidateService validate;
    private final PickStore store;

    public PicksController(FindPicksService findPicks, ValidateService validate, PickStore store) {
        this.findPicks = findPicks;
        this.validate = validate;
        this.store = store;
    }

    @PostMapping("/api/picks/swing")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public Started swing(@RequestParam(required = false) LocalDate asOf) throws SQLException {
        return started(findPicks.start("swing", asOf));
    }

    @PostMapping("/api/picks/recovery")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public Started recovery(@RequestParam(required = false) LocalDate asOf) throws SQLException {
        return started(findPicks.start("recovery", asOf));
    }

    @PostMapping("/api/picks/validate")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public Started validate() {
        return started(validate.start());
    }

    @GetMapping("/api/runs")
    public List<Map<String, Object>> runs() {
        return store.runs();
    }

    @GetMapping("/api/runs/{runId}")
    public Map<String, Object> run(@PathVariable long runId) {
        return store.run(runId).orElseThrow(() -> new IllegalArgumentException("No such run."));
    }

    @GetMapping("/api/picks")
    public List<Map<String, Object>> picks(@RequestParam(required = false) String status) {
        return store.picks(status, null);
    }

    @GetMapping("/api/picks/{pickId}")
    public Map<String, Object> pick(@PathVariable long pickId) {
        return store.pick(pickId).orElseThrow(() -> new IllegalArgumentException("No such pick."));
    }

    /** Thumbs up (1), thumbs down (-1), or 0 / null to clear. */
    @PostMapping("/api/picks/{pickId}/feedback")
    public Map<String, Object> feedback(@PathVariable long pickId, @RequestBody Feedback body) {
        Integer rating = body.rating() == null || body.rating() == 0 ? null : body.rating();
        if (rating != null && rating != 1 && rating != -1) {
            throw new IllegalArgumentException("rating must be 1 (thumbs up), -1 (thumbs down) or 0 (clear).");
        }
        if (!store.setRating(pickId, rating)) {
            throw new IllegalArgumentException("No such pick.");
        }
        return Map.of("pickId", pickId, "rating", rating == null ? 0 : rating);
    }

    private static Started started(JobService.Job job) {
        return new Started(job.id(), job.runId());
    }
}
