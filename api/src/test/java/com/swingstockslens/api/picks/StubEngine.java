package com.swingstockslens.api.picks;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Function;

/** A stand-in for the Python engine's HTTP interface, so the Spring side can
 * be tested end to end without Python or any LLM. */
class StubEngine implements AutoCloseable {

    final HttpServer server;
    /** Request bodies received on /engine/research, in order. */
    final List<String> researchRequests = new ArrayList<>();
    final List<String> casesRequests = new ArrayList<>();
    /** Given the research request body, returns the SSE data lines to stream back. */
    volatile Function<String, List<String>> research = body -> List.of();
    /** Given the cases request body, returns the JSON answer. */
    volatile Function<String, String> cases = body -> "{\"synced\": []}";
    volatile boolean healthy = true;

    StubEngine() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/engine/health", exchange ->
                respond(exchange, healthy ? 200 : 503, "application/json", "{\"status\":\"ok\"}"));
        server.createContext("/engine/research", exchange -> {
            String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            researchRequests.add(body);
            StringBuilder out = new StringBuilder();
            for (String event : research.apply(body)) {
                out.append("data: ").append(event).append("\n\n");
            }
            respond(exchange, 200, "text/event-stream", out.toString());
        });
        server.createContext("/engine/cases/update", exchange -> {
            String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            casesRequests.add(body);
            respond(exchange, 200, "application/json", cases.apply(body));
        });
        server.start();
    }

    String url() {
        return "http://127.0.0.1:" + server.getAddress().getPort();
    }

    private static void respond(HttpExchange exchange, int status, String type, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("Content-Type", type);
        exchange.sendResponseHeaders(status, bytes.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(bytes);
        }
    }

    @Override
    public void close() {
        server.stop(0);
    }
}
