package com.swingstockslens.api.jobs;

/** A button was pressed while another job runs (answered with 409). */
public class JobBusyException extends RuntimeException {

    public JobBusyException(String message) {
        super(message);
    }
}
