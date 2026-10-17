package com.swingstockslens.api.query;

/** A field name in the query text isn't in FieldCatalog. Per the HLD, the
 * parser "stops with a clear message instead of guessing": e.g. "Unknown
 * field 'Sales growth 3 Yrs'. Did you mean 'Sales growth 3Years'?" */
public class UnknownFieldException extends RuntimeException {

    public final String fieldName;
    public final String suggestion;

    public UnknownFieldException(String fieldName, String suggestion) {
        super(buildMessage(fieldName, suggestion));
        this.fieldName = fieldName;
        this.suggestion = suggestion;
    }

    private static String buildMessage(String fieldName, String suggestion) {
        String message = "Unknown field '" + fieldName + "'.";
        if (suggestion != null) {
            message += " Did you mean '" + suggestion + "'?";
        }
        return message;
    }
}
