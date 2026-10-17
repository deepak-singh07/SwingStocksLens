package com.swingstockslens.api.query;

import org.antlr.v4.runtime.BaseErrorListener;
import org.antlr.v4.runtime.CharStream;
import org.antlr.v4.runtime.CharStreams;
import org.antlr.v4.runtime.CommonTokenStream;
import org.antlr.v4.runtime.RecognitionException;
import org.antlr.v4.runtime.Recognizer;
import org.springframework.stereotype.Component;

import java.sql.Connection;
import java.sql.Date;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;

/**
 * Turns Screener-style query text into SQL against daily_metrics and runs
 * it. See the HLD's "The query language" section -- this is the Spring
 * Boot side of it (parsing); FieldCatalog is the field-name-to-column map,
 * QuerySqlBuilder walks the parse tree.
 */
@Component
public class QueryEngine {

    private static final BaseErrorListener THROWING_LISTENER = new BaseErrorListener() {
        @Override
        public void syntaxError(
                Recognizer<?, ?> recognizer, Object offendingSymbol, int line,
                int charPositionInLine, String msg, RecognitionException e
        ) {
            throw new QuerySyntaxException("Syntax error on line " + line + ": " + msg);
        }
    };

    /** Parses and validates `queryText` without running it -- lets a bad
     * query in queries.yaml fail fast at startup instead of at run time. */
    public SqlFragment toSql(String queryText) {
        CharStream input = CharStreams.fromString(queryText);
        QueryLexer lexer = new QueryLexer(input);
        lexer.removeErrorListeners();
        lexer.addErrorListener(THROWING_LISTENER);

        CommonTokenStream tokens = new CommonTokenStream(lexer);
        QueryParser parser = new QueryParser(tokens);
        parser.removeErrorListeners();
        parser.addErrorListener(THROWING_LISTENER);

        QueryParser.QueryContext tree = parser.query();
        return new QuerySqlBuilder().visit(tree.expr());
    }

    /** Runs `queryText` against daily_metrics for one date, returning the
     * matching symbols. `connection` is expected to be read-only. */
    public List<String> run(Connection connection, String queryText, LocalDate asOfDate) throws SQLException {
        SqlFragment where = toSql(queryText);
        String sql = "SELECT symbol FROM daily_metrics WHERE date = ? AND (" + where.sql() + ")";

        try (PreparedStatement statement = connection.prepareStatement(sql)) {
            statement.setDate(1, Date.valueOf(asOfDate));
            int index = 2;
            for (Object param : where.params()) {
                statement.setObject(index++, param);
            }
            try (ResultSet resultSet = statement.executeQuery()) {
                List<String> symbols = new ArrayList<>();
                while (resultSet.next()) {
                    symbols.add(resultSet.getString("symbol"));
                }
                return symbols;
            }
        }
    }
}
