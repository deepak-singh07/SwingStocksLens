package com.swingstockslens.api.db;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.time.LocalDate;
import java.util.Properties;

/**
 * Opens connections to market.duckdb, the file the Python engine writes
 * and Spring Boot only ever reads (see the HLD's "DuckDB locking rule").
 * Always read-only: DuckDB allows one writer at a time, and the Python
 * sync is that writer.
 */
@Component
public class DuckDbConnectionFactory {

    private final String url;

    public DuckDbConnectionFactory(@Value("${app.duckdb-path}") String path) {
        this.url = "jdbc:duckdb:" + path;
    }

    public Connection openReadOnly() throws SQLException {
        Properties properties = new Properties();
        properties.setProperty("duckdb.read_only", "true");
        return DriverManager.getConnection(url, properties);
    }

    /** The "Data as of" date shown next to Sync Market Data: the newest
     * date daily_metrics actually has, or null if a sync has never run. */
    public LocalDate latestDataDate() throws SQLException {
        try (Connection connection = openReadOnly();
             Statement statement = connection.createStatement();
             ResultSet resultSet = statement.executeQuery("SELECT max(date) FROM daily_metrics")) {
            return resultSet.next() ? resultSet.getObject(1, LocalDate.class) : null;
        }
    }
}
