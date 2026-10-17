package com.swingstockslens.api.query;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

class FieldCatalogTest {

    @Test
    void known_field_resolves_to_its_column() {
        assertThat(FieldCatalog.columnFor("Current price")).isEqualTo("close");
        assertThat(FieldCatalog.columnFor("Sales growth 3Years")).isEqualTo("sales_cagr_3y_pct");
    }

    @Test
    void lookup_ignores_case_and_extra_whitespace() {
        assertThat(FieldCatalog.columnFor("  current    PRICE ")).isEqualTo("close");
    }

    @Test
    void unknown_field_throws_with_a_close_suggestion() {
        try {
            FieldCatalog.columnFor("Sales growth 3 Yrs");
        } catch (UnknownFieldException e) {
            assertThat(e.suggestion).isEqualTo("Sales growth 3Years");
            return;
        }
        throw new AssertionError("expected UnknownFieldException");
    }

    @Test
    void wildly_different_text_gets_no_suggestion() {
        try {
            FieldCatalog.columnFor("Zzzqqqxxx completely unrelated");
        } catch (UnknownFieldException e) {
            assertThat(e.suggestion).isNull();
            return;
        }
        throw new AssertionError("expected UnknownFieldException");
    }
}
