package ru.furniture.validator.dto;

/** Некорректный запрос клиента (HTTP 400): сообщение безопасно показывать в ответе. */
public final class InvalidRequestException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public InvalidRequestException(String message) {
        super(message);
    }

    public InvalidRequestException(String message, Throwable cause) {
        super(message, cause);
    }
}
