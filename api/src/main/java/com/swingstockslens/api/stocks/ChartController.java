package com.swingstockslens.api.stocks;

import com.swingstockslens.api.db.DuckDbConnectionFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** GET /api/stocks/{symbol}/chart: daily prices with the 50 and 200 day
 * averages, for the pick detail chart. Averages are null until the stock
 * has enough history -- never guessed. */
@RestController
public class ChartController {

    public record Point(LocalDate date, double open, double high, double low, double close, double volume,
                        Double ma50, Double ma200) {
    }

    private final DuckDbConnectionFactory duckdb;
    private final int defaultDays;

    public ChartController(DuckDbConnectionFactory duckdb, @Value("${app.chart-default-days}") int defaultDays) {
        this.duckdb = duckdb;
        this.defaultDays = defaultDays;
    }

    @GetMapping("/api/stocks/{symbol}/chart")
    public Map<String, Object> chart(@PathVariable String symbol, @RequestParam(required = false) Integer days) throws SQLException {
        int shown = days == null ? defaultDays : Math.max(1, Math.min(days, 2500));
        String sql = "SELECT date, open, high, low, close, volume FROM daily_prices WHERE symbol = ? ORDER BY date DESC LIMIT ?";
        List<double[]> rows = new ArrayList<>();
        List<LocalDate> dates = new ArrayList<>();
        try (Connection connection = duckdb.openReadOnly(); PreparedStatement statement = connection.prepareStatement(sql)) {
            statement.setString(1, symbol.toUpperCase());
            statement.setInt(2, shown + 199);  // 199 extra days so the 200-day average is ready on the first shown day
            try (ResultSet rs = statement.executeQuery()) {
                while (rs.next()) {
                    dates.add(rs.getObject(1, LocalDate.class));
                    rows.add(new double[]{rs.getDouble(2), rs.getDouble(3), rs.getDouble(4), rs.getDouble(5), rs.getDouble(6)});
                }
            }
        }
        Collections.reverse(dates);
        Collections.reverse(rows);

        List<Point> points = new ArrayList<>();
        for (int i = Math.max(0, rows.size() - shown); i < rows.size(); i++) {
            double[] r = rows.get(i);
            points.add(new Point(dates.get(i), r[0], r[1], r[2], r[3], r[4], average(rows, i, 50), average(rows, i, 200)));
        }
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("symbol", symbol.toUpperCase());
        body.put("points", points);
        return body;
    }

    private static Double average(List<double[]> rows, int end, int length) {
        if (end + 1 < length) {
            return null;
        }
        double sum = 0;
        for (int i = end - length + 1; i <= end; i++) {
            sum += rows.get(i)[3];
        }
        return sum / length;
    }
}
