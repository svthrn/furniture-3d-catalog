package ru.furniture.validator.dto;

import java.time.Instant;
import java.util.List;
import ru.furniture.validator.model.ValidationReport;

/**
 * Ответ {@code POST /api/validate}: протокол проверки в виде, пригодном для сохранения в БД
 * (modelId, sku, revisionId, fileId у каждого результата, firstFailureRule). Байты содержимого не возвращаются.
 *
 * @param status           PASSED, FAILED или ERROR
 * @param firstFailureRule код первого проваленного правила; null, если провалов нет
 */
public record ValidationResponseDto(
        Long modelId,
        String sku,
        String platformKey,
        String platformName,
        Long revisionId,
        Integer revisionNo,
        Instant checkedAt,
        String status,
        String message,
        String firstFailureRule,
        List<CheckResultDto> results) {

    public ValidationResponseDto {
        results = results == null ? List.of() : List.copyOf(results);
    }

    /** @param fileId идентификатор файла из запроса; null для проверок всего комплекта и для файлов без id */
    public record CheckResultDto(String ruleCode, Long fileId, String fileName, String outcome, String details) {
    }

    public static ValidationResponseDto from(ValidationReport report) {
        List<CheckResultDto> results = report.results().stream()
                .map(r -> new CheckResultDto(r.ruleCode().name(), r.file() == null ? null : r.file().id(),
                        r.fileName(), r.outcome().name(), r.details()))
                .toList();
        String firstFailureRule = report.firstFailure().map(f -> f.ruleCode().name()).orElse(null);
        return new ValidationResponseDto(report.modelId(), report.sku(), report.platformKey(),
                report.platformName(), report.revisionId(), report.revisionNo(), report.checkedAt(),
                report.status().name(), report.message(), firstFailureRule, results);
    }
}
