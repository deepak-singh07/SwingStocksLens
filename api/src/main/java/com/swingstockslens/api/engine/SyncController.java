package com.swingstockslens.api.engine;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/** POST /api/data/sync -- the "Sync Market Data" button. Job locking
 * ("another job already running -> 409") isn't implemented yet; this
 * phase is a direct, synchronous proxy to the Python engine. */
@RestController
public class SyncController {

    private final EngineClient engineClient;

    public SyncController(EngineClient engineClient) {
        this.engineClient = engineClient;
    }

    @PostMapping("/api/data/sync")
    public EngineClient.SyncResult sync() {
        return engineClient.sync();
    }
}
