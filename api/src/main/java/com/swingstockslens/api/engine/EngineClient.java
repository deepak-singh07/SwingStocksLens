package com.swingstockslens.api.engine;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.net.ConnectException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Consumer;
import java.util.stream.Stream;

/** Talks to the Python engine service. All AI and data-fetching work stays
 * there; Spring Boot only asks (the HLD: "Spring Boot never calls Claude
 * directly"). */
@Component
public class EngineClient {

    public static final String ENGINE_DOWN = "Research engine isn't running. Start it and try again.";

    public record SyncResult(boolean ok, String message) {
    }

    /** The engine could not be reached or answered with an error. */
    public static class EngineException extends RuntimeException {
        public EngineException(String message) {
            super(message);
        }
    }

    private final String baseUrl;
    private final RestClient restClient;
    private final HttpClient http = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)  // uvicorn doesn't take the h2c upgrade and drops the body
            .connectTimeout(Duration.ofSeconds(3)).build();
    private final JsonMapper json;

    public EngineClient(@Value("${app.engine-base-url}") String baseUrl, JsonMapper json) {
        this.baseUrl = baseUrl;
        this.restClient = RestClient.create(baseUrl);
        this.json = json;
    }

    public SyncResult sync() {
        try {
            return restClient.post().uri("/engine/sync").retrieve().body(SyncResult.class);
        } catch (org.springframework.web.client.ResourceAccessException e) {
            throw new EngineException(ENGINE_DOWN);
        }
    }

    /** Is the Python service up? */
    public boolean isUp() {
        try {
            HttpResponse<Void> response = http.send(
                    HttpRequest.newBuilder(URI.create(baseUrl + "/engine/health")).timeout(Duration.ofSeconds(3)).build(),
                    HttpResponse.BodyHandlers.discarding());
            return response.statusCode() == 200;
        } catch (IOException e) {
            return false;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        }
    }

    /**
     * Runs the research pipeline and hands every event to `onEvent` as it
     * arrives (the engine streams server-sent events). Returns when the
     * stream ends. `maxPicks` is only set when resuming a run that already
     * has some picks saved.
     */
    public void research(String mode, Map<String, Integer> queriesPassed, String asOf, Integer maxPicks, Consumer<JsonNode> onEvent) {
        Map<String, Object> body = new HashMap<>();
        body.put("mode", mode);
        body.put("queries_passed", queriesPassed);
        body.put("as_of", asOf);
        if (maxPicks != null) {
            body.put("max_picks", maxPicks);
        }
        HttpRequest request = HttpRequest.newBuilder(URI.create(baseUrl + "/engine/research"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(body)))
                .build();
        try {
            HttpResponse<Stream<String>> response = http.send(request, HttpResponse.BodyHandlers.ofLines());
            if (response.statusCode() != 200) {
                String detail = response.body().reduce("", String::concat);
                throw new EngineException("Research engine answered " + response.statusCode() + ": " + detail);
            }
            try (Stream<String> lines = response.body()) {
                lines.filter(line -> line.startsWith("data: "))
                        .forEach(line -> onEvent.accept(json.readTree(line.substring(6))));
            }
        } catch (ConnectException e) {
            throw new EngineException(ENGINE_DOWN);
        } catch (IOException e) {
            throw new EngineException(e instanceof java.net.http.HttpConnectTimeoutException ? ENGINE_DOWN
                    : "Lost the connection to the research engine: " + e.getMessage());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new EngineException("Interrupted while waiting for the research engine.");
        }
    }

    /** Sends closed picks and their outcomes; returns the pick ids the
     * engine confirmed (the rest are retried next time). */
    public Set<String> updateCases(List<Map<String, Object>> cases) {
        HttpRequest request = HttpRequest.newBuilder(URI.create(baseUrl + "/engine/cases/update"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(json.writeValueAsString(Map.of("cases", cases))))
                .build();
        try {
            HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() != 200) {
                throw new EngineException("Research engine answered " + response.statusCode() + ": " + response.body());
            }
            List<String> synced = new ArrayList<>();
            json.readTree(response.body()).path("synced").forEach(n -> synced.add(n.asString()));
            return Set.copyOf(synced);
        } catch (IOException e) {
            throw new EngineException(ENGINE_DOWN);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new EngineException("Interrupted while waiting for the research engine.");
        }
    }
}
