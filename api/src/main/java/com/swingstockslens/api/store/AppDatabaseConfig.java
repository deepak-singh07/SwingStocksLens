package com.swingstockslens.api.store;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.sqlite.SQLiteDataSource;

import javax.sql.DataSource;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.sql.Statement;

/**
 * The app's own records live in one SQLite file (the HLD's app.db). The
 * tables are created here, before anything else can use the database, and
 * only if they are missing -- so an existing file is never touched.
 */
@Configuration
public class AppDatabaseConfig {

    private static final String[] SCHEMA = {
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                run_id INTEGER,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                message TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mode TEXT NOT NULL,
                data_as_of TEXT NOT NULL,
                status TEXT NOT NULL,
                shortlist_size INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                notes TEXT,
                models TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS shortlist (
                run_id INTEGER NOT NULL,
                symbol TEXT NOT NULL,
                queries_passed TEXT NOT NULL,
                multi_query INTEGER NOT NULL,
                pre_score REAL NOT NULL,
                PRIMARY KEY (run_id, symbol)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS picks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                symbol TEXT NOT NULL,
                mode TEXT NOT NULL,
                rank INTEGER,
                pick_date TEXT NOT NULL,
                entry REAL NOT NULL,
                target REAL NOT NULL,
                stop REAL NOT NULL,
                window_days INTEGER NOT NULL,
                thesis TEXT,
                plan TEXT,
                reason TEXT,
                sector TEXT,
                signals TEXT,
                judge_score INTEGER,
                score_parts TEXT,
                unsupported TEXT,
                low_confidence INTEGER NOT NULL DEFAULT 0,
                judge_note TEXT,
                provider TEXT,
                model TEXT,
                fallback_reason TEXT,
                status TEXT NOT NULL DEFAULT 'open',
                closed_on TEXT,
                days_taken INTEGER,
                max_gain_pct REAL,
                max_drop_pct REAL,
                end_return_pct REAL,
                rating INTEGER,
                case_synced INTEGER NOT NULL DEFAULT 0,
                UNIQUE (run_id, symbol)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS pick_evidence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pick_id INTEGER NOT NULL,
                claim TEXT NOT NULL,
                cited_id TEXT NOT NULL,
                cited_value TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_picks_status ON picks (status)",
            "CREATE INDEX IF NOT EXISTS idx_evidence_pick ON pick_evidence (pick_id)",
    };

    @Bean
    public DataSource appDataSource(@Value("${app.sqlite-path}") String path) throws IOException, SQLException {
        Path file = Path.of(path).toAbsolutePath();
        if (file.getParent() != null) {
            Files.createDirectories(file.getParent());
        }
        SQLiteDataSource dataSource = new SQLiteDataSource();
        // WAL lets the browser read while a job writes; busy_timeout makes two writers wait instead of failing.
        dataSource.setUrl("jdbc:sqlite:" + file + "?journal_mode=WAL&busy_timeout=5000");
        try (Connection connection = dataSource.getConnection(); Statement statement = connection.createStatement()) {
            for (String sql : SCHEMA) {
                statement.execute(sql);
            }
        }
        return dataSource;
    }
}
