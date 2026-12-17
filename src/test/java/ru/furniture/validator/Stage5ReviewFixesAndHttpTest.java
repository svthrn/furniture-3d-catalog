package ru.furniture.validator;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.net.Socket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import ru.furniture.validator.dto.InvalidRequestException;
import ru.furniture.validator.dto.ValidationRequestMapper;
import ru.furniture.validator.http.ValidatorHttpServer;
import ru.furniture.validator.model.ModelFile;

/**
 * Этап 5: исправления ревью (строгий запрос без {@code filePath}, оба режима, учёт
 * {@code modelId}/{@code sku}/{@code fileId}/{@code firstFailureRule}) и сквозные HTTP-сценарии
 * сервера валидатора (200, 400, 404, 405, 413, несовпадение размера файла).
 */
class Stage5ReviewFixesAndHttpTest {

    private static final ObjectMapper JSON = new ObjectMapper();
    private static final HttpClient CLIENT = HttpClient.newHttpClient();

    private static Map<String, Object> file(long id, String name, String format, Object size, byte[] content) {
        Map<String, Object> file = new LinkedHashMap<>();
        file.put("id", id);
        file.put("fileName", name);
        file.put("format", format);
        file.put("sizeBytes", size);
        if (content != null) {
            file.put("contentBase64", Base64.getEncoder().encodeToString(content));
        }
        return file;
    }

    private static Map<String, Object> model(Long id, String sku, List<Map<String, Object>> files) {
        Map<String, Object> model = new LinkedHashMap<>();
        if (id != null) {
            model.put("id", id);
        }
        if (sku != null) {
            model.put("sku", sku);
        }
        model.put("files", files);
        return model;
    }

    private static Map<String, Object> platformRequest(String platformKey, Map<String, Object> model) {
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("platformKey", platformKey);
        request.put("model", model);
        return request;
    }

    private static String body(Map<String, Object> request) {
        try {
            return JSON.writeValueAsString(request);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException(e);
        }
    }

    private static HttpResponse<String> post(ValidatorHttpServer server, String path, String body)
            throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(URI.create(server.baseUrl() + path))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body, StandardCharsets.UTF_8))
                .build();
        return CLIENT.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
    }

    private static HttpResponse<String> get(ValidatorHttpServer server, String path)
            throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(URI.create(server.baseUrl() + path)).GET().build();
        return CLIENT.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
    }

    private static String raw(ValidatorHttpServer server, String rawRequest) throws IOException {
        try (Socket socket = new Socket("127.0.0.1", server.port())) {
            socket.setSoTimeout(10000);
            socket.getOutputStream().write(rawRequest.getBytes(StandardCharsets.US_ASCII));
            socket.getOutputStream().flush();
            return new String(socket.getInputStream().readAllBytes(), StandardCharsets.US_ASCII);
        }
    }

    private static JsonNode read(HttpResponse<String> response) throws IOException {
        return JSON.readTree(response.body());
    }

    private static JsonNode resultByRule(JsonNode node, String ruleCode) {
        for (JsonNode result : node.get("results")) {
            if (ruleCode.equals(result.get("ruleCode").asText())) {
                return result;
            }
        }
        return null;
    }

    @Test
    void healthReturnsOk() throws Exception {
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            HttpResponse<String> response = get(server, "/health");
            assertEquals(200, response.statusCode());
            assertEquals("ok", read(response).get("status").asText());
        }
    }

    @Test
    void healthRejectsPostWithAllowHeader() throws Exception {
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            String response = raw(server,
                    "POST /health HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
            assertTrue(response.startsWith("HTTP/1.1 405"), response);
            assertTrue(response.toLowerCase().contains("allow: get"), response);
        }
    }

    @Test
    void validateRejectsGetWithAllowHeader() throws Exception {
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            String response = raw(server,
                    "GET /api/validate HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n");
            assertTrue(response.startsWith("HTTP/1.1 405"), response);
            assertTrue(response.toLowerCase().contains("allow: post"), response);
        }
    }

    @Test
    void healthSubPathIsNotFound() throws Exception {
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            assertEquals(404, get(server, "/health/ping").statusCode());
        }
    }

    @Test
    void validateSubPathIsNotFound() throws Exception {
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            assertEquals(404, post(server, "/api/validate/extra", "{}").statusCode());
        }
    }

    @Test
    void unknownPathIsNotFound() throws Exception {
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            assertEquals(404, get(server, "/nope").statusCode());
        }
    }

    @Test
    void validateReturnsPassedReportWithIdentifiers() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> model = model(5L, "CHAIR-SK-01-GREY", List.of(
                file(10, "chair.glb", "GLB", glb.length, glb),
                file(11, "chair.usdz", "USDZ", 1000, null)));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            HttpResponse<String> response = post(server, "/api/validate",
                    body(platformRequest("wildberries", model)));
            assertEquals(200, response.statusCode());
            JsonNode node = read(response);
            assertEquals("PASSED", node.get("status").asText());
            assertEquals(5L, node.get("modelId").asLong());
            assertEquals("CHAIR-SK-01-GREY", node.get("sku").asText());
            assertEquals("wildberries", node.get("platformKey").asText());
            assertEquals(3L, node.get("revisionId").asLong());
            assertTrue(node.get("firstFailureRule").isNull());
            assertEquals(10L, resultByRule(node, "GLB_CONTENT").get("fileId").asLong());
            assertTrue(resultByRule(node, "FORMATS_COMPLETE").get("fileId").isNull());
        }
    }

    @Test
    void validateReportsFailedOnFileSizeMismatch() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> model = model(7L, "MISMATCH", List.of(
                file(20, "chair.glb", "GLB", 1000, glb),
                file(21, "chair.usdz", "USDZ", 1000, null)));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            HttpResponse<String> response = post(server, "/api/validate",
                    body(platformRequest("wildberries", model)));
            assertEquals(200, response.statusCode());
            JsonNode node = read(response);
            assertEquals("FAILED", node.get("status").asText());
            assertEquals("FILE_SIZE", node.get("firstFailureRule").asText());
            assertTrue(resultByRule(node, "FILE_SIZE").get("details").asText().contains("не совпадает"));
        }
    }

    @Test
    void validateRejectsUnknownFieldFilePath() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> glbFile = file(10, "chair.glb", "GLB", glb.length, glb);
        glbFile.put("filePath", "/tmp/chair.glb");
        Map<String, Object> model = model(1L, "X", List.of(glbFile));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            assertEquals(400, post(server, "/api/validate",
                    body(platformRequest("wildberries", model))).statusCode());
        }
    }

    @Test
    void validateRejectsBothModes() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> profile = Map.of("code", "p",
                "revision", Map.of("maxFileSizeBytes", 1000, "requiredFormats", List.of("GLB")));
        Map<String, Object> request = platformRequest("wildberries",
                model(1L, "X", List.of(file(1, "a.glb", "GLB", glb.length, glb))));
        request.put("profile", profile);
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            assertEquals(400, post(server, "/api/validate", body(request)).statusCode());
        }
    }

    @Test
    void validateRejectsInvalidJson() throws Exception {
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            assertEquals(400, post(server, "/api/validate", "{ not json ").statusCode());
        }
    }

    @Test
    void validateRejectsUnknownFormatInRevision() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("profile", Map.of("code", "p",
                "revision", Map.of("maxFileSizeBytes", 1000, "requiredFormats", List.of("OBJ"))));
        request.put("model", model(1L, "X", List.of(file(1, "a.glb", "GLB", glb.length, glb))));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            assertEquals(400, post(server, "/api/validate", body(request)).statusCode());
        }
    }

    @Test
    void validateRejectsMissingRevision() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("profile", Map.of("code", "p"));
        request.put("model", model(1L, "X", List.of(file(1, "a.glb", "GLB", glb.length, glb))));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            assertEquals(400, post(server, "/api/validate", body(request)).statusCode());
        }
    }

    @Test
    void platformRequiredFormatsTighten() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> request = platformRequest("own_web_store",
                model(1L, "OWN", List.of(file(1, "a.glb", "GLB", glb.length, glb))));
        request.put("requiredFormats", List.of("GLB", "USDZ"));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            JsonNode node = read(post(server, "/api/validate", body(request)));
            assertEquals("FAILED", node.get("status").asText());
            assertEquals("FORMATS_COMPLETE", node.get("firstFailureRule").asText());
        }
    }

    @Test
    void requestFormatsCannotRelaxPlatformRequirement() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> request = platformRequest("wildberries",
                model(1L, "WB", List.of(file(1, "a.glb", "GLB", glb.length, glb))));
        request.put("requiredFormats", List.of("GLB"));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            JsonNode node = read(post(server, "/api/validate", body(request)));
            assertEquals("FAILED", node.get("status").asText());
            assertEquals("FORMATS_COMPLETE", node.get("firstFailureRule").asText());
        }
    }

    @Test
    void explicitProfileRevisionIsUsed() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> revision = new LinkedHashMap<>();
        revision.put("id", 99L);
        revision.put("revisionNo", 4);
        revision.put("maxFileSizeBytes", 1000);
        revision.put("requiredFormats", List.of("GLB"));
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("profile", Map.of("code", "custom", "name", "Custom", "active", true, "revision", revision));
        request.put("model", model(3L, "CUSTOM", List.of(file(1, "a.glb", "GLB", glb.length, glb))));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            JsonNode node = read(post(server, "/api/validate", body(request)));
            assertEquals("PASSED", node.get("status").asText());
            assertEquals(99L, node.get("revisionId").asLong());
            assertEquals(4, node.get("revisionNo").asInt());
            assertEquals("custom", node.get("platformKey").asText());
        }
    }

    @Test
    void unknownPlatformGivesErrorReport() throws Exception {
        byte[] glb = TestData.validGlb();
        Map<String, Object> model = model(1L, "X", List.of(file(1, "a.glb", "GLB", glb.length, glb)));
        try (ValidatorHttpServer server = new ValidatorHttpServer(0).start()) {
            JsonNode node = read(post(server, "/api/validate", body(platformRequest("nope", model))));
            assertEquals("ERROR", node.get("status").asText());
            assertTrue(node.get("firstFailureRule").isNull());
            assertNotNull(node.get("message").asText());
        }
    }

    @Test
    void bodyOverLimitReturns413WithConnectionClose() throws Exception {
        try (ValidatorHttpServer server = new ValidatorHttpServer(0, 256).start()) {
            String payload = "x".repeat(400);
            String response = raw(server, "POST /api/validate HTTP/1.1\r\n"
                    + "Host: 127.0.0.1\r\n"
                    + "Content-Type: application/json\r\n"
                    + "Content-Length: " + payload.length() + "\r\n"
                    + "Connection: close\r\n\r\n" + payload);
            assertTrue(response.startsWith("HTTP/1.1 413"), response);
            assertTrue(response.toLowerCase().contains("connection: close"), response);
        }
    }

    @Test
    void defaultLimitsMatchSpecification() {
        assertEquals("127.0.0.1", ValidatorHttpServer.HOST);
        assertEquals(8081, ValidatorHttpServer.DEFAULT_PORT);
        assertEquals(80L * 1024L * 1024L, ValidatorHttpServer.DEFAULT_MAX_BODY_BYTES);
    }

    @Test
    void mapperCarriesModelSkuAndFileIds() {
        ValidationRequestMapper mapper = new ValidationRequestMapper();
        byte[] glb = TestData.validGlb();
        Map<String, Object> request = platformRequest("wildberries",
                model(5L, "SKU-1", List.of(file(10, "a.glb", "GLB", glb.length, glb))));
        ValidationRequestMapper.MappedRequest mapped = mapper.map(mapper.parse(body(request)));
        assertEquals(5L, mapped.model().id());
        assertEquals("SKU-1", mapped.model().sku());
        assertEquals(10L, mapped.model().files().get(0).id());
        assertEquals(5L, mapped.model().files().get(0).modelId());
        assertEquals("wildberries", mapped.platformKey());
        assertTrue(mapped.usesExplicitProfile());
    }

    @Test
    void mapperKeepsPlatformPathForUnknownProfile() {
        ValidationRequestMapper mapper = new ValidationRequestMapper();
        byte[] glb = TestData.validGlb();
        Map<String, Object> request = platformRequest("nope",
                model(1L, "X", List.of(file(1, "a.glb", "GLB", glb.length, glb))));
        ValidationRequestMapper.MappedRequest mapped = mapper.map(mapper.parse(body(request)));
        assertNull(mapped.profile());
        assertEquals("nope", mapped.platformKey());
    }

    @Test
    void mapperDecodesContentAndTreatsStringSizeAsAbsent() {
        ValidationRequestMapper mapper = new ValidationRequestMapper();
        byte[] glb = TestData.validGlb();
        Map<String, Object> request = platformRequest("wildberries",
                model(1L, "X", List.of(file(1, "a.glb", "GLB", "48", glb))));
        ModelFile file = mapper.map(mapper.parse(body(request))).model().files().get(0);
        assertNull(file.sizeBytes());
        assertArrayEquals(glb, file.contentBytes());
    }

    @Test
    void mapperRejectsFilePath() {
        ValidationRequestMapper mapper = new ValidationRequestMapper();
        String json = "{\"platformKey\":\"wildberries\",\"model\":{\"files\":["
                + "{\"fileName\":\"a.glb\",\"format\":\"GLB\",\"sizeBytes\":48,\"filePath\":\"/x\"}]}}";
        assertThrows(InvalidRequestException.class, () -> mapper.parse(json));
    }

    @Test
    void mapperRejectsMissingMode() {
        ValidationRequestMapper mapper = new ValidationRequestMapper();
        assertThrows(InvalidRequestException.class,
                () -> mapper.map(mapper.parse("{\"model\":{\"files\":[]}}")));
    }

    @Test
    void mapperRejectsBothModes() {
        ValidationRequestMapper mapper = new ValidationRequestMapper();
        String json = "{\"platformKey\":\"wildberries\",\"profile\":{\"code\":\"p\",\"revision\":"
                + "{\"maxFileSizeBytes\":10,\"requiredFormats\":[\"GLB\"]}},\"model\":{\"files\":[]}}";
        assertThrows(InvalidRequestException.class, () -> mapper.map(mapper.parse(json)));
    }

    @Test
    void mapperRejectsMissingModel() {
        ValidationRequestMapper mapper = new ValidationRequestMapper();
        assertThrows(InvalidRequestException.class,
                () -> mapper.map(mapper.parse("{\"platformKey\":\"wildberries\"}")));
    }
}



