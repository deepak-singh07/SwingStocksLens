package com.swingstockslens.api.jobs;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.util.Map;

@RestController
public class JobsController {

    private final JobService jobs;

    public JobsController(JobService jobs) {
        this.jobs = jobs;
    }

    @GetMapping("/api/jobs/{jobId}")
    public JobService.Job job(@PathVariable long jobId) {
        JobService.Job job = jobs.get(jobId);
        if (job == null) {
            throw new IllegalArgumentException("No such job.");
        }
        return job;
    }

    /** Live events for one job: progress, shortlist_ready, step_start, text,
     * pick_ready, judge_score, error, done (the HLD's event table). */
    @GetMapping(value = "/api/jobs/{jobId}/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter stream(@PathVariable long jobId) {
        return jobs.subscribe(jobId);
    }

    /** Every failure reaches the browser as plain words, never a stack trace. */
    @RestControllerAdvice
    public static class Errors {

        @ExceptionHandler(JobBusyException.class)
        @org.springframework.web.bind.annotation.ResponseStatus(HttpStatus.CONFLICT)
        public Map<String, String> busy(JobBusyException e) {
            return Map.of("message", e.getMessage());
        }

        @ExceptionHandler(IllegalStateException.class)
        @org.springframework.web.bind.annotation.ResponseStatus(HttpStatus.CONFLICT)
        public Map<String, String> notReady(IllegalStateException e) {
            return Map.of("message", e.getMessage());
        }

        @ExceptionHandler(IllegalArgumentException.class)
        @org.springframework.web.bind.annotation.ResponseStatus(HttpStatus.BAD_REQUEST)
        public Map<String, String> bad(IllegalArgumentException e) {
            return Map.of("message", e.getMessage());
        }
    }
}
