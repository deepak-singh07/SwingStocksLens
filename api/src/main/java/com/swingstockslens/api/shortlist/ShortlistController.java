package com.swingstockslens.api.shortlist;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.sql.SQLException;
import java.time.LocalDate;
import java.util.List;

/**
 * The Find Swing/Recovery Picks buttons. This phase stops at "run the
 * queries, merge, cap, return the shortlist" -- the research step (ranking,
 * write-ups, saving picks) is later phases, once features/signals (Phase 4)
 * and the LLM pipeline (Phase 6) exist. No job locking or SSE streaming
 * yet either, so this is a plain synchronous call.
 */
@RestController
public class ShortlistController {

    private final ShortlistService shortlistService;
    private final DuckDbConnectionFactory connections;

    public ShortlistController(ShortlistService shortlistService, DuckDbConnectionFactory connections) {
        this.shortlistService = shortlistService;
        this.connections = connections;
    }

    @PostMapping("/api/picks/swing")
    public List<ShortlistEntry> swing(@RequestParam(required = false) LocalDate asOf) throws SQLException {
        return shortlistService.build("swing", resolveAsOf(asOf));
    }

    @PostMapping("/api/picks/recovery")
    public List<ShortlistEntry> recovery(@RequestParam(required = false) LocalDate asOf) throws SQLException {
        return shortlistService.build("recovery", resolveAsOf(asOf));
    }

    private LocalDate resolveAsOf(LocalDate requested) throws SQLException {
        if (requested != null) {
            return requested;
        }
        LocalDate latest = connections.latestDataDate();
        if (latest == null) {
            throw new IllegalStateException("No data yet -- run Sync Market Data first.");
        }
        return latest;
    }
}
