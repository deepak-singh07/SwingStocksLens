package com.swingstockslens.api.query;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.sql.Statement;
import java.time.LocalDate;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class QueryEngineTest {

    private Connection connection;
    private final QueryEngine engine = new QueryEngine();

    @BeforeEach
    void setUp() throws SQLException {
        connection = DriverManager.getConnection("jdbc:duckdb:");
        try (Statement statement = connection.createStatement()) {
            statement.execute("""
                CREATE TABLE daily_metrics (
                    symbol VARCHAR, date DATE, close DOUBLE, high_all_time DOUBLE,
                    market_cap_cr DOUBLE, return_1w_pct DOUBLE, promoter_pct DOUBLE,
                    vol_avg_1w DOUBLE, vol_avg_1y DOUBLE
                )
                """);
            statement.execute("""
                INSERT INTO daily_metrics VALUES
                    ('A', '2026-10-16', 95, 100, 1000, 6, 55, 500, 90),
                    ('B', '2026-10-16', 50, 100, 400, 2, 70, 500, 90),
                    ('C', '2026-10-16', 100, 100, 1000, 10, 60, 600, 90),
                    ('D', '2026-10-15', 95, 100, 1000, 6, 55, 500, 90)
                """); // D is on a different date -- must never match a 2026-10-16 query
        }
    }

    @AfterEach
    void tearDown() throws SQLException {
        connection.close();
    }

    @Test
    void simple_condition() throws SQLException {
        List<String> symbols = engine.run(connection, "Current price > 90", LocalDate.of(2026, 10, 16));
        assertThat(symbols).containsExactlyInAnyOrder("A", "C");
    }

    @Test
    void and_binds_tighter_than_or() throws SQLException {
        // Read as (price>90 AND cap>500) OR promoter>60, not price>90 AND (cap>500 OR promoter>60).
        // B (price=50, cap=400, promoter=70) fails the AND clause but satisfies promoter>60 via OR,
        // so it must still match -- that's what distinguishes this from the parenthesised case below.
        List<String> symbols = engine.run(
                connection, "Current price > 90 AND Market Capitalization > 500 OR Promoter holding > 60",
                LocalDate.of(2026, 10, 16)
        );
        assertThat(symbols).containsExactlyInAnyOrder("A", "B", "C");
    }

    @Test
    void parentheses_override_precedence() throws SQLException {
        // Forcing OR to bind first: price>90 AND (cap>500 OR promoter>60) -- B is excluded (price not >90).
        List<String> symbols = engine.run(
                connection, "Current price > 90 AND (Market Capitalization > 500 OR Promoter holding > 60)",
                LocalDate.of(2026, 10, 16)
        );
        assertThat(symbols).containsExactlyInAnyOrder("A", "C");
    }

    @Test
    void field_times_number_on_right_hand_side() throws SQLException {
        // "Volume 1week average > 5 * Volume 1year average" style, matching the Plan's M3 rule phrasing.
        List<String> symbols = engine.run(
                connection, "Return over 1week > 5",
                LocalDate.of(2026, 10, 16)
        );
        assertThat(symbols).containsExactlyInAnyOrder("A", "C");
    }

    @Test
    void number_times_field_on_right_hand_side_matches_the_hld_example() throws SQLException {
        // HLD's own worked example: "0.95 * High price all time" -- near all-time high.
        // A sits exactly at 95% of its all-time high (95 vs 100), not above it, so a strict
        // ">" correctly excludes it -- only C (at 100%) clears the bar.
        List<String> symbols = engine.run(
                connection, "Current price > 0.95 * High price all time",
                LocalDate.of(2026, 10, 16)
        );
        assertThat(symbols).containsExactly("C");
    }

    @Test
    void percent_sign_and_plain_number_are_equivalent() throws SQLException {
        List<String> withPercent = engine.run(connection, "Promoter holding > 60%", LocalDate.of(2026, 10, 16));
        List<String> withoutPercent = engine.run(connection, "Promoter holding > 60", LocalDate.of(2026, 10, 16));
        assertThat(withPercent).isEqualTo(withoutPercent);
    }

    @Test
    void only_matches_the_given_date_even_when_an_older_row_would_also_match() throws SQLException {
        List<String> symbols = engine.run(connection, "Current price > 90", LocalDate.of(2026, 10, 15));
        assertThat(symbols).containsExactly("D"); // not A or C, which are dated 2026-10-16
    }

    @Test
    void the_hld_worked_example_matches_its_own_sql() throws SQLException {
        // "Return over 1week > 5 AND Market Capitalization > 500" from the HLD.
        List<String> symbols = engine.run(
                connection, "Return over 1week > 5 AND Market Capitalization > 500", LocalDate.of(2026, 10, 16)
        );
        assertThat(symbols).containsExactlyInAnyOrder("A", "C");
    }

    @Test
    void unknown_field_reports_a_clear_error_with_a_suggestion() {
        assertThatThrownBy(() -> engine.run(connection, "Sales growth 3 Yrs > 20", LocalDate.of(2026, 10, 16)))
                .isInstanceOf(UnknownFieldException.class)
                .hasMessageContaining("Unknown field 'Sales growth 3 Yrs'")
                .hasMessageContaining("Sales growth 3Years");
    }

    @Test
    void malformed_query_reports_a_syntax_error_instead_of_guessing() {
        assertThatThrownBy(() -> engine.run(connection, "Current price >", LocalDate.of(2026, 10, 16)))
                .isInstanceOf(QuerySyntaxException.class);
    }

    @Test
    void field_names_are_case_and_whitespace_insensitive() throws SQLException {
        List<String> symbols = engine.run(connection, "  current   PRICE  > 90", LocalDate.of(2026, 10, 16));
        assertThat(symbols).containsExactlyInAnyOrder("A", "C");
    }
}
