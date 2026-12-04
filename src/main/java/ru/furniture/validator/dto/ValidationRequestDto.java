package ru.furniture.validator.dto;

import java.time.LocalDate;
import java.util.List;

/**
 * Тело запроса {@code POST /api/validate}.
 *
 * <p>Два режима (взаимоисключающие):
 * <ul>
 *   <li>{@code platformKey} — встроенные демо-профили; необязательный верхнеуровневый
 *       {@code requiredFormats} может только ужесточить проверку;</li>
 *   <li>{@code profile} с {@code revision} — проверка строго по переданной редакции.</li>
 * </ul>
 * Опциональные числовые и логические поля профиля — обёртки, чтобы пропуск поля в JSON
 * не превращался в {@code false} или {@code 0}. Неизвестные поля (в том числе {@code filePath})
 * отвергаются при разборе.
 */
public record ValidationRequestDto(
        String platformKey,
        List<String> requiredFormats,
        ProfileDto profile,
        ModelDto model) {

    /** @param active null означает true */
    public record ProfileDto(String code, String name, Boolean active, RevisionDto revision) {
    }

    /**
     * @param revisionNo       null означает 1
     * @param maxFileSizeBytes обязателен, строго больше нуля
     * @param strictGlbVersion null означает 2
     * @param requiredFormats  обязателен, не пуст, все форматы известны
     */
    public record RevisionDto(
            Long id,
            Integer revisionNo,
            Long maxFileSizeBytes,
            Integer strictGlbVersion,
            List<String> requiredFormats,
            LocalDate validFrom,
            LocalDate validTo,
            String sourceUrl,
            LocalDate checkedAt) {
    }

    /** Версия модели; все идентификаторы необязательны (нужны для сохранения протокола в БД). */
    public record ModelDto(
            Long id,
            Long variantId,
            String sku,
            Integer version,
            boolean current,
            String lifecycleStatus,
            List<FileDto> files) {
    }

    /**
     * Файл модели. Содержимое передаётся только как {@code contentBase64}; пути к файлам на диске
     * не поддерживаются. {@code sizeBytes} — «сырое» значение, разбирается {@link RawSizeParser}.
     */
    public record FileDto(
            Long id,
            String fileName,
            String format,
            Object sizeBytes,
            String contentBase64,
            String sha256Hash) {
    }
}
