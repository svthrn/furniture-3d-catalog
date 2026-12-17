package ru.furniture.validator.model;

import java.time.LocalDate;
import java.util.Objects;
import java.util.Set;

/**
 * Неизменяемая редакция требований площадки (profile_revisions + profile_required_formats).
 * Протокол проверки ссылается на конкретную редакцию, а не на «текущий» профиль.
 *
 * <p>{@code strictGlbVersion} — ожидаемая версия glTF в заголовке GLB; её передаёт в алгоритм 1
 * {@code GlbContentAndHeaderRule}. {@code validFrom}/{@code validTo} — включительные границы
 * действия редакции; null означает «без ограничения».
 */
public record ProfileRevision(
        Long id,
        String profileCode,
        int revisionNo,
        long maxFileSizeBytes,
        int strictGlbVersion,
        Set<ModelFormat> requiredFormats,
        LocalDate validFrom,
        LocalDate validTo,
        String sourceUrl,
        LocalDate checkedAt) {

    public ProfileRevision {
        requiredFormats = requiredFormats == null ? Set.of() : Set.copyOf(requiredFormats);
    }

    /** Действует ли редакция на дату: validFrom &lt;= date &lt;= validTo (границы включительные, null — открыта). */
    public boolean isEffectiveOn(LocalDate date) {
        Objects.requireNonNull(date, "date");
        return (validFrom == null || !date.isBefore(validFrom))
                && (validTo == null || !date.isAfter(validTo));
    }
}
