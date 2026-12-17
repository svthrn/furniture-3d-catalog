package ru.furniture.validator.dto;

import java.math.BigDecimal;
import java.math.BigInteger;

/**
 * Разбор «сырого» значения размера файла из JSON в {@code Long}.
 *
 * <p>Принимаются целые типы ({@code Byte}, {@code Short}, {@code Integer}, {@code Long}),
 * {@link BigInteger} и целые {@link BigDecimal} (например, {@code 1000}, {@code 1000.0}, {@code 1E+3}),
 * если значение помещается в {@code long}. Всё остальное (null, логическое, строка, {@code Double},
 * {@code Float}, дробное, не помещающееся в long) даёт {@code null}: такой размер считается не указанным.
 * Отрицательные целые возвращаются как есть — их бракует {@code FileSizeRule}.
 */
public final class RawSizeParser {

    /** Максимум десятичных разрядов целой части, которые может иметь значение типа long. */
    private static final long MAX_LONG_DIGITS = 19;

    private RawSizeParser() {
    }

    public static Long parse(Object raw) {
        if (raw instanceof Byte || raw instanceof Short || raw instanceof Integer || raw instanceof Long) {
            return ((Number) raw).longValue();
        }
        if (raw instanceof BigInteger value) {
            return value.bitLength() < Long.SIZE ? value.longValue() : null;
        }
        if (raw instanceof BigDecimal value) {
            return fromBigDecimal(value);
        }
        return null;
    }

    private static Long fromBigDecimal(BigDecimal value) {
        if (value.signum() == 0) {
            return 0L;
        }
        // Без trailing-нулей: 1000.0 -> 1E+3 (целое), 10.5 и 1E-9 остаются дробными.
        BigDecimal stripped = value.stripTrailingZeros();
        if (stripped.scale() > 0) {
            return null;
        }
        // Отсекаем огромные порядки до материализации числа (защита от 1E+1000000000).
        if ((long) stripped.precision() - stripped.scale() > MAX_LONG_DIGITS) {
            return null;
        }
        try {
            return stripped.toBigIntegerExact().longValueExact();
        } catch (ArithmeticException e) {
            return null;
        }
    }
}
