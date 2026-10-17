package com.swingstockslens.api.query;

/** One query from queries.yaml. `mode` is "swing" or "recovery", matching
 * the HLD's two Find buttons. The version travels with every run that
 * uses this query, so old results stay explainable after the query text
 * changes. */
public record QueryDefinition(String mode, String name, int version, String description, String text) {
}
