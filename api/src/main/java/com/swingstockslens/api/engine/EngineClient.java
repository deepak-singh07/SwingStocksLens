package com.swingstockslens.api.engine;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

/** Talks to the Python engine service -- the only thing Spring Boot ever
 * asks it to do so far is run a sync (see the HLD: "Spring Boot never
 * calls Claude directly" -- all AI/data-fetching work stays in Python). */
@Component
public class EngineClient {

    public record SyncResult(boolean ok, String message) {
    }

    private final RestClient restClient;

    public EngineClient(@Value("${app.engine-base-url}") String baseUrl) {
        this.restClient = RestClient.create(baseUrl);
    }

    public SyncResult sync() {
        return restClient.post()
                .uri("/engine/sync")
                .retrieve()
                .body(SyncResult.class);
    }
}
