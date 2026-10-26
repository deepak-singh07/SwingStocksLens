package com.swingstockslens.api.status;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import com.swingstockslens.api.jobs.JobService;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.sql.SQLException;
import java.time.LocalDate;

/** GET /api/status, per the HLD's API table: "Data-as-of date, and the
 * running job if any." */
@RestController
public class StatusController {

    public record StatusResponse(LocalDate dataAsOf, JobService.Job runningJob) {
    }

    private final DuckDbConnectionFactory connections;
    private final JobService jobs;

    public StatusController(DuckDbConnectionFactory connections, JobService jobs) {
        this.connections = connections;
        this.jobs = jobs;
    }

    @GetMapping("/api/status")
    public StatusResponse status() throws SQLException {
        return new StatusResponse(connections.latestDataDate(), jobs.running());
    }
}
