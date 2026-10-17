package com.swingstockslens.api.query;

import java.util.List;

/** A piece of SQL text plus the "?" placeholder values it needs, in order. */
public record SqlFragment(String sql, List<Object> params) {

    static SqlFragment of(String sql, Object... params) {
        return new SqlFragment(sql, List.of(params));
    }

    static SqlFragment combine(String sql, SqlFragment left, SqlFragment right) {
        return new SqlFragment(
                left.sql() + sql + right.sql(),
                java.util.stream.Stream.concat(left.params().stream(), right.params().stream()).toList()
        );
    }
}
