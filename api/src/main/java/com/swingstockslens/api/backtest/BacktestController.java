package com.swingstockslens.api.backtest;

import com.swingstockslens.api.shortlist.ShortlistEntry;
import com.swingstockslens.api.shortlist.ShortlistService;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.sql.SQLException;
import java.time.LocalDate;
import java.util.List;

/** Read-only historical shortlist endpoint used by the Python backtest. */
@RestController
public class BacktestController {

    private final ShortlistService shortlistService;

    public BacktestController(ShortlistService shortlistService) {
        this.shortlistService = shortlistService;
    }

    @GetMapping("/api/backtest/shortlists/{mode}")
    public List<ShortlistEntry> shortlist(@PathVariable String mode, @RequestParam LocalDate asOf)
            throws SQLException {
        return shortlistService.build(mode, asOf);
    }
}
