package com.swingstockslens.api.status;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.sql.SQLException;
import java.time.LocalDate;

/** GET /api/status, per the HLD's API table: "Data-as-of date, and the
 * running job if any." Job tracking doesn't exist yet (no SQLite/job
 * layer this phase), so runningJob is always null for now. */
@RestController
public class StatusController {

    public record StatusResponse(LocalDate dataAsOf, String runningJob) {
    }

    private final DuckDbConnectionFactory connections;

    public StatusController(DuckDbConnectionFactory connections) {
        this.connections = connections;
    }

    @GetMapping("/api/status")
    public StatusResponse status() throws SQLException {
        return new StatusResponse(connections.latestDataDate(), null);
    }
}
