package com.swingstockslens.api.shortlist;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import com.swingstockslens.api.query.QueryCatalog;
import com.swingstockslens.api.query.QueryEngine;
import org.junit.jupiter.api.Test;
import org.springframework.core.io.ClassPathResource;

import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.sql.Statement;
import java.time.LocalDate;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

class ShortlistServiceTest {

    private static final LocalDate AS_OF = LocalDate.of(2026, 10, 16);

    private ShortlistService buildServiceOver(Path dbFile, int cap) throws SQLException {
        try (Connection setup = DriverManager.getConnection("jdbc:duckdb:" + dbFile);
             Statement statement = setup.createStatement()) {
            statement.execute("""
                CREATE TABLE daily_metrics (
                    symbol VARCHAR, date DATE, close DOUBLE, high_all_time DOUBLE,
                    market_cap_cr DOUBLE, debt_to_equity DOUBLE, roce_pct DOUBLE, roe_pct DOUBLE,
                    sales_cagr_3y_pct DOUBLE, profit_cagr_3y_pct DOUBLE, pe DOUBLE, promoter_pct DOUBLE,
                    vol_avg_1w DOUBLE, vol_avg_1y DOUBLE, return_1w_pct DOUBLE, down_from_52w_high_pct DOUBLE
                )
                """);
            // MULTI: passes both M1 (near all-time high) and M3 (volume spike, positive week).
            statement.execute("""
                INSERT INTO daily_metrics VALUES
                    ('MULTI', '2026-10-16', 98, 100, 20000, 0.5, 15, 15, 0, 0, 0, 0, 600, 100, 8, 2),
                    ('M1ONLY', '2026-10-16', 98, 100, 20000, 0.5, 15, 15, 0, 0, 0, 0, 100, 100, 1, 2),
                    ('NEITHER', '2026-10-16', 50, 100, 20000, 0.5, 15, 15, 0, 0, 0, 0, 100, 100, 1, 50)
                """);
        }
        DuckDbConnectionFactory connections = new DuckDbConnectionFactory(dbFile.toString());
        return new ShortlistService(new QueryEngine(), new QueryCatalog(new ClassPathResource("queries.yaml"), new QueryEngine()), connections, cap);
    }

    @Test
    void flags_a_stock_that_passes_more_than_one_query(@org.junit.jupiter.api.io.TempDir Path tmp) throws SQLException {
        ShortlistService service = buildServiceOver(tmp.resolve("test1.duckdb"), 100);

        List<ShortlistEntry> shortlist = service.build("swing", AS_OF);

        ShortlistEntry multi = shortlist.stream().filter(e -> e.symbol().equals("MULTI")).findFirst().orElseThrow();
        assertThat(multi.multiQueryHit()).isTrue();
        assertThat(multi.queriesPassed()).contains("M1", "M3");

        ShortlistEntry single = shortlist.stream().filter(e -> e.symbol().equals("M1ONLY")).findFirst().orElseThrow();
        assertThat(single.multiQueryHit()).isFalse();

        assertThat(shortlist).extracting(ShortlistEntry::symbol).doesNotContain("NEITHER");
    }

    @Test
    void caps_the_shortlist_at_the_configured_size(@org.junit.jupiter.api.io.TempDir Path tmp) throws SQLException {
        ShortlistService service = buildServiceOver(tmp.resolve("test2.duckdb"), 1);

        List<ShortlistEntry> shortlist = service.build("swing", AS_OF);

        assertThat(shortlist).hasSize(1);
    }
}
