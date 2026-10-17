package com.swingstockslens.api.query;

/** The query text is malformed -- bad grammar, not an unknown field. Carries
 * a line number so the message can point at exactly where, per the HLD:
 * "Expected a number after '>' on line 2." */
public class QuerySyntaxException extends RuntimeException {

    public QuerySyntaxException(String message) {
        super(message);
    }
}
