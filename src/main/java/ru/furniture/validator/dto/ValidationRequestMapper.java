package ru.furniture.validator.dto;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.databind.json.JsonMapper;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.EnumSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import ru.furniture.validator.model.DemoProfiles;
import ru.furniture.validator.model.MarketplaceProfile;
import ru.furniture.validator.model.Model3D;
import ru.furniture.validator.model.ModelFile;
import ru.furniture.validator.model.ModelFormat;
import ru.furniture.validator.model.ModelLifecycleStatus;
import ru.furniture.validator.model.ProfileRevision;

/**
 * Разбор и преобразование JSON-запроса {@code POST /api/validate} в доменные объекты валидатора.
 * Jackson строгий: неизвестные поля (в том числе {@code filePath}) отвергаются, содержимое файлов
 * принимается только как {@code contentBase64}. Поддерживаются режимы {@code platformKey}
 * (с необязательным ужесточением {@code requiredFormats}) и {@code profile} с явной {@code revision}.
 */
public final class ValidationRequestMapper {

    private final ObjectMapper jsonMapper;
    private final Map<String, MarketplaceProfile> profiles;

    public ValidationRequestMapper() {
        this(DemoProfiles.all());
    }

    public ValidationRequestMapper(Map<String, MarketplaceProfile> profiles) {
        this.profiles = Map.copyOf(profiles);
        this.jsonMapper = JsonMapper.builder()
                .addModule(new JavaTimeModule())
                .enable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
                .disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS)
                .build();
    }

    public ObjectMapper jsonMapper() {
        return jsonMapper;
    }

    public ValidationRequestDto parse(byte[] json) {
        return parse(json == null ? null : new String(json, StandardCharsets.UTF_8));
    }

    public ValidationRequestDto parse(String json) {
        if (json == null || json.isBlank()) {
            throw new InvalidRequestException("Пустое тело запроса");
        }
        try {
            ValidationRequestDto dto = jsonMapper.readValue(json, ValidationRequestDto.class);
            if (dto == null) {
                throw new InvalidRequestException("Пустое тело запроса");
            }
            return dto;
        } catch (JsonProcessingException e) {
            throw new InvalidRequestException("Некорректный JSON: " + e.getOriginalMessage(), e);
        }
    }

    public MappedRequest mapJson(byte[] json) {
        return map(parse(json));
    }

    public MappedRequest map(ValidationRequestDto dto) {
        if (dto == null) {
            throw new InvalidRequestException("Пустое тело запроса");
        }
        String platformKey = dto.platformKey() == null ? null : dto.platformKey().strip();
        boolean hasPlatformKey = platformKey != null && !platformKey.isEmpty();
        boolean hasProfile = dto.profile() != null;
        if (hasPlatformKey && hasProfile) {
            throw new InvalidRequestException("Укажите ровно один режим: platformKey или profile");
        }
        if (!hasPlatformKey && !hasProfile) {
            throw new InvalidRequestException("Укажите режим проверки: platformKey или profile");
        }
        Model3D model = mapModel(dto.model());
        if (hasProfile) {
            MarketplaceProfile profile = mapProfile(dto.profile());
            return new MappedRequest(model, profile.code(), profile);
        }
        Set<ModelFormat> extra = parseFormats(dto.requiredFormats(), "requiredFormats", false);
        MarketplaceProfile base = profiles.get(platformKey);
        if (base == null) {
            return new MappedRequest(model, platformKey, null);
        }
        return new MappedRequest(model, platformKey, tighten(base, extra));
    }

    private Model3D mapModel(ValidationRequestDto.ModelDto dto) {
        if (dto == null) {
            throw new InvalidRequestException("Поле 'model' обязательно");
        }
        Long modelId = dto.id();
        List<ModelFile> files = new ArrayList<>();
        if (dto.files() != null) {
            int index = 0;
            for (ValidationRequestDto.FileDto file : dto.files()) {
                files.add(mapFile(modelId, file, index));
                index++;
            }
        }
        return new Model3D(modelId, dto.variantId(), dto.sku(), dto.version(), dto.current(),
                parseLifecycle(dto.lifecycleStatus()), files);
    }

    private ModelFile mapFile(Long modelId, ValidationRequestDto.FileDto dto, int index) {
        if (dto == null) {
            throw new InvalidRequestException("Файл #" + index + " не задан");
        }
        return new ModelFile(dto.id(), modelId, dto.fileName(), dto.format(),
                RawSizeParser.parse(dto.sizeBytes()), decodeContent(dto.contentBase64(), index), dto.sha256Hash());
    }

    private static byte[] decodeContent(String contentBase64, int index) {
        if (contentBase64 == null || contentBase64.isBlank()) {
            return null;
        }
        try {
            return Base64.getDecoder().decode(contentBase64.replaceAll("\\s", ""));
        } catch (IllegalArgumentException e) {
            throw new InvalidRequestException("Файл #" + index + ": некорректное значение contentBase64", e);
        }
    }

    private static ModelLifecycleStatus parseLifecycle(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return ModelLifecycleStatus.valueOf(raw.strip().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException e) {
            throw new InvalidRequestException("Неизвестный lifecycleStatus: '" + raw + "'", e);
        }
    }

    private static MarketplaceProfile mapProfile(ValidationRequestDto.ProfileDto dto) {
        String code = dto.code() == null ? "" : dto.code().strip();
        if (code.isEmpty()) {
            throw new InvalidRequestException("Поле 'profile.code' обязательно");
        }
        if (dto.revision() == null) {
            throw new InvalidRequestException("Поле 'profile.revision' обязательно");
        }
        ProfileRevision revision = mapRevision(code, dto.revision());
        boolean active = dto.active() == null || dto.active();
        String name = dto.name() == null || dto.name().isBlank() ? code : dto.name();
        return new MarketplaceProfile(code, name, active, List.of(revision));
    }

    private static ProfileRevision mapRevision(String profileCode, ValidationRequestDto.RevisionDto dto) {
        Long maxSize = dto.maxFileSizeBytes();
        if (maxSize == null || maxSize <= 0) {
            throw new InvalidRequestException("Поле 'profile.revision.maxFileSizeBytes' должно быть больше нуля");
        }
        Set<ModelFormat> formats = parseFormats(dto.requiredFormats(),
                "profile.revision.requiredFormats", true);
        int revisionNo = dto.revisionNo() == null ? 1 : dto.revisionNo();
        int strictGlbVersion = dto.strictGlbVersion() == null ? 2 : dto.strictGlbVersion();
        return new ProfileRevision(dto.id(), profileCode, revisionNo, maxSize, strictGlbVersion, formats,
                dto.validFrom(), dto.validTo(), dto.sourceUrl(), dto.checkedAt());
    }

    private static Set<ModelFormat> parseFormats(List<String> raw, String field, boolean required) {
        if (raw == null || raw.isEmpty()) {
            if (required) {
                throw new InvalidRequestException("Поле '" + field + "' обязательно и не может быть пустым");
            }
            return Set.of();
        }
        Set<ModelFormat> formats = new LinkedHashSet<>();
        for (String value : raw) {
            formats.add(ModelFormat.parse(value).orElseThrow(() -> new InvalidRequestException(
                    "Неизвестный формат в поле '" + field + "': '" + value + "'")));
        }
        return formats;
    }

    private static MarketplaceProfile tighten(MarketplaceProfile base, Set<ModelFormat> extra) {
        if (extra.isEmpty()) {
            return base;
        }
        List<ProfileRevision> revisions = new ArrayList<>();
        for (ProfileRevision revision : base.revisions()) {
            Set<ModelFormat> merged = EnumSet.noneOf(ModelFormat.class);
            merged.addAll(revision.requiredFormats());
            merged.addAll(extra);
            revisions.add(new ProfileRevision(revision.id(), revision.profileCode(), revision.revisionNo(),
                    revision.maxFileSizeBytes(), revision.strictGlbVersion(), merged, revision.validFrom(),
                    revision.validTo(), revision.sourceUrl(), revision.checkedAt()));
        }
        return new MarketplaceProfile(base.code(), base.name(), base.active(), revisions);
    }

    /** Результат преобразования запроса. */
    public record MappedRequest(Model3D model, String platformKey, MarketplaceProfile profile) {

        /** true — использовать {@code MarketplaceValidatorService.validate(model, profile)}. */
        public boolean usesExplicitProfile() {
            return profile != null;
        }
    }
}
