package com.swingstockslens.api.query;

import org.junit.jupiter.api.Test;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.core.io.ClassPathResource;

import java.nio.charset.StandardCharsets;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class QueryCatalogTest {

    @Test
    void the_real_queries_yaml_loads_and_every_query_parses() {
        QueryCatalog catalog = new QueryCatalog(new ClassPathResource("queries.yaml"), new QueryEngine());

        List<QueryDefinition> swing = catalog.forMode("swing");
        List<QueryDefinition> recovery = catalog.forMode("recovery");

        assertThat(swing).extracting(QueryDefinition::name).containsExactly("M1", "M2", "M3");
        assertThat(recovery).extracting(QueryDefinition::name).containsExactly("R1");
    }

    @Test
    void mode_lookup_ignores_case() {
        QueryCatalog catalog = new QueryCatalog(new ClassPathResource("queries.yaml"), new QueryEngine());
        assertThat(catalog.forMode("SWING")).hasSize(3);
    }

    @Test
    void a_broken_query_fails_at_load_time_not_at_query_time() {
        String badYaml = """
                queries:
                  - mode: swing
                    name: BAD
                    version: 1
                    description: broken on purpose
                    text: "Not A Real Field > 10"
                """;
        ByteArrayResource resource = new ByteArrayResource(badYaml.getBytes(StandardCharsets.UTF_8));

        assertThatThrownBy(() -> new QueryCatalog(resource, new QueryEngine()))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("swing/BAD")
                .hasMessageContaining("Unknown field");
    }
}
