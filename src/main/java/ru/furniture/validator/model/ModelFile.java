package ru.furniture.validator.model;

import java.util.Locale;
import java.util.Optional;
import java.util.OptionalLong;

/**
 * Файл 3D-модели (таблица model_files).
 *
 * <p>Размер хранится как {@code Long}: null («не указан») и отрицательное значение считаются
 * некорректными и бракуются правилом размера. Нецелые и нечисловые значения из внешнего ввода
 * отсеиваются раньше, при разборе запроса (см. {@code RawSizeParser}). Формат хранится строкой:
 * отсутствующий или неизвестный формат не должен приводить к исключению.
 * Массив байт копируется при создании и при чтении.
 */
public record ModelFile(
        Long id,
        Long modelId,
        String fileName,
        String formatRaw,
        Long sizeBytes,
        byte[] contentBytes,
        String sha256Hash) {

    public ModelFile {
        fileName = (fileName == null || fileName.isEmpty()) ? "model_file" : fileName;
        formatRaw = formatRaw == null ? "" : formatRaw;
        contentBytes = contentBytes == null ? null : contentBytes.clone();
    }

    public static ModelFile of(String fileName, String format, Long sizeBytes, byte[] contentBytes) {
        return new ModelFile(null, null, fileName, format, sizeBytes, contentBytes, null);
    }

    /** Фабрика для int-размеров (длина массива, литералы). */
    public static ModelFile of(String fileName, String format, int sizeBytes, byte[] contentBytes) {
        return of(fileName, format, Long.valueOf(sizeBytes), contentBytes);
    }

    @Override
    public byte[] contentBytes() {
        return contentBytes == null ? null : contentBytes.clone();
    }

    public boolean hasContent() {
        return contentBytes != null;
    }

    /** Формат в верхнем регистре; пустая строка, если формат не указан. */
    public String formatName() {
        return formatRaw.toUpperCase(Locale.ROOT);
    }

    public Optional<ModelFormat> format() {
        return ModelFormat.parse(formatRaw);
    }

    /** Корректный размер: число не меньше нуля. null и отрицательное значение — пусто. */
    public OptionalLong validSize() {
        return sizeBytes != null && sizeBytes >= 0 ? OptionalLong.of(sizeBytes) : OptionalLong.empty();
    }

    /**
     * Согласован ли заявленный размер с переданным содержимым: если байт нет, сравнивать не с чем
     * (true); иначе размер должен быть указан и равен длине массива.
     */
    public boolean isSizeConsistentWithContent() {
        if (contentBytes == null) {
            return true;
        }
        return sizeBytes != null && sizeBytes == contentBytes.length;
    }
}
