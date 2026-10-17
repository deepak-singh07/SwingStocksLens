package com.swingstockslens.api.query;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.Resource;
import org.springframework.stereotype.Component;
import org.yaml.snakeyaml.Yaml;

import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

/**
 * Loads queries.yaml once at startup and makes sure every query in it still
 * parses -- a typo in the file should fail the moment the app starts, not
 * the first time someone presses a button.
 */
@Component
public class QueryCatalog {

    private final List<QueryDefinition> definitions;

    public QueryCatalog(@Value("classpath:queries.yaml") Resource queriesYaml, QueryEngine queryEngine) {
        this.definitions = load(queriesYaml);
        for (QueryDefinition definition : definitions) {
            try {
                queryEngine.toSql(definition.text());
            } catch (RuntimeException e) {
                throw new IllegalStateException(
                        "queries.yaml: " + definition.mode() + "/" + definition.name() + " doesn't parse: "
                                + e.getMessage(), e
                );
            }
        }
    }

    public List<QueryDefinition> forMode(String mode) {
        return definitions.stream().filter(d -> d.mode().equalsIgnoreCase(mode)).toList();
    }

    @SuppressWarnings("unchecked")
    private static List<QueryDefinition> load(Resource resource) {
        try (InputStream in = resource.getInputStream()) {
            Map<String, Object> root = new Yaml().load(in);
            List<Map<String, Object>> rows = (List<Map<String, Object>>) root.get("queries");
            return rows.stream().map(QueryCatalog::toDefinition).collect(Collectors.toList());
        } catch (IOException e) {
            throw new IllegalStateException("Could not read queries.yaml", e);
        }
    }

    private static QueryDefinition toDefinition(Map<String, Object> row) {
        return new QueryDefinition(
                (String) row.get("mode"),
                (String) row.get("name"),
                (Integer) row.get("version"),
                (String) row.get("description"),
                ((String) row.get("text")).trim().replaceAll("\\s+", " ")
        );
    }
}
