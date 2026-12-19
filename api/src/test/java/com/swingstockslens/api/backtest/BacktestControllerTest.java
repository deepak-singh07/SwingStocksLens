package com.swingstockslens.api.backtest;

import com.swingstockslens.api.shortlist.ShortlistEntry;
import com.swingstockslens.api.shortlist.ShortlistService;
import org.junit.jupiter.api.Test;
import org.springframework.test.web.servlet.MockMvc;

import java.time.LocalDate;
import java.util.List;
import java.util.Set;

import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import static org.springframework.test.web.servlet.setup.MockMvcBuilders.standaloneSetup;

class BacktestControllerTest {

    @Test
    void returns_the_historical_shortlist_as_json_without_starting_a_research_job() throws Exception {
        LocalDate asOf = LocalDate.of(2026, 10, 16);
        ShortlistService shortlistService = mock(ShortlistService.class);
        when(shortlistService.build("swing", asOf))
                .thenReturn(List.of(new ShortlistEntry("AAA", Set.of("M1", "M3"), 8.0)));
        MockMvc mvc = standaloneSetup(new BacktestController(shortlistService)).build();

        mvc.perform(get("/api/backtest/shortlists/swing").param("asOf", asOf.toString()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$[0].symbol").value("AAA"))
                .andExpect(jsonPath("$[0].queriesPassed.length()").value(2))
                .andExpect(jsonPath("$[0].preScore").value(8.0));

        verify(shortlistService).build("swing", asOf);
    }
}
