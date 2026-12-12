package ru.furniture.validator.http;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import ru.furniture.validator.dto.InvalidRequestException;
import ru.furniture.validator.dto.ValidationRequestDto;
import ru.furniture.validator.dto.ValidationRequestMapper;
import ru.furniture.validator.dto.ValidationResponseDto;
import ru.furniture.validator.model.ValidationReport;
import ru.furniture.validator.validation.MarketplaceValidatorService;

/**
 * Минимальный HTTP-сервер валидатора: {@code GET /health} и {@code POST /api/validate}.
 * Точные пути (подпути дают 404), неверный метод — 405 с {@code Allow}, тело длиннее лимита
 * (по умолчанию 80 МиБ) — 413 с {@code Connection: close}. Проверка всегда идёт в строгом режиме
 * {@link MarketplaceValidatorService#forRealFiles()}.
 */
public final class ValidatorHttpServer implements AutoCloseable {

    public static final String HOST = "127.0.0.1";
    public static final int DEFAULT_PORT = 8081;
    public static final long DEFAULT_MAX_BODY_BYTES = 80L * 1024L * 1024L;

    private static final String HEALTH_PATH = "/health";
    private static final String VALIDATE_PATH = "/api/validate";
    private static final String JSON_CONTENT_TYPE = "application/json; charset=utf-8";
    private static final int READ_BUFFER = 8192;

    private final int requestedPort;
    private final long maxBodyBytes;
    private final MarketplaceValidatorService service;
    private final ValidationRequestMapper mapper;
    private final ObjectMapper json;
    private final ExecutorService executor;

    private HttpServer server;

    public ValidatorHttpServer() {
        this(DEFAULT_PORT, DEFAULT_MAX_BODY_BYTES);
    }

    public ValidatorHttpServer(int port) {
        this(port, DEFAULT_MAX_BODY_BYTES);
    }

    public ValidatorHttpServer(int port, long maxBodyBytes) {
        if (maxBodyBytes <= 0) {
            throw new IllegalArgumentException("maxBodyBytes должен быть положительным");
        }
        this.requestedPort = port;
        this.maxBodyBytes = maxBodyBytes;
        this.service = MarketplaceValidatorService.forRealFiles();
        this.mapper = new ValidationRequestMapper();
        this.json = mapper.jsonMapper();
        // A Base64 file occupies one JSON string. The HTTP body limit already bounds it.
        var factory = this.json.getFactory();
        factory.setStreamReadConstraints(factory.streamReadConstraints().rebuild()
                .maxStringLength((int) Math.min(maxBodyBytes, Integer.MAX_VALUE))
                .build());
        this.executor = Executors.newCachedThreadPool();
    }

    /** Запускает сервер и возвращает его же (для try-with-resources). */
    public ValidatorHttpServer start() throws IOException {
        if (server != null) {
            throw new IllegalStateException("Сервер уже запущен");
        }
        HttpServer created = HttpServer.create(new InetSocketAddress(HOST, requestedPort), 0);
        created.createContext(HEALTH_PATH, new HealthHandler());
        created.createContext(VALIDATE_PATH, new ValidateHandler());
        created.createContext("/", new NotFoundHandler());
        created.setExecutor(executor);
        created.start();
        this.server = created;
        return this;
    }

    public int port() {
        HttpServer current = server;
        return current == null ? requestedPort : current.getAddress().getPort();
    }

    public String baseUrl() {
        return "http://" + HOST + ":" + port();
    }

    public void stop() {
        HttpServer current = server;
        if (current != null) {
            current.stop(0);
            server = null;
        }
        executor.shutdownNow();
    }

    @Override
    public void close() {
        stop();
    }

    public static void main(String[] args) throws IOException {
        int port = args.length > 0 ? Integer.parseInt(args[0]) : DEFAULT_PORT;
        ValidatorHttpServer server = new ValidatorHttpServer(port).start();
        System.out.println("Валидатор 3D-моделей слушает " + server.baseUrl());
        System.out.println("  GET  " + HEALTH_PATH);
        System.out.println("  POST " + VALIDATE_PATH);
    }

    private final class HealthHandler implements HttpHandler {

        @Override
        public void handle(HttpExchange exchange) throws IOException {
            try {
                if (!HEALTH_PATH.equals(exchange.getRequestURI().getPath())) {
                    sendNotFound(exchange);
                } else if (!"GET".equalsIgnoreCase(exchange.getRequestMethod())) {
                    sendMethodNotAllowed(exchange, "GET");
                } else {
                    send(exchange, 200, "{\"status\":\"ok\",\"service\":\"furniture-3d-catalog-validator\"}"
                            .getBytes(StandardCharsets.UTF_8));
                }
            } finally {
                exchange.close();
            }
        }
    }

    private final class ValidateHandler implements HttpHandler {

        @Override
        public void handle(HttpExchange exchange) throws IOException {
            try {
                if (!VALIDATE_PATH.equals(exchange.getRequestURI().getPath())) {
                    sendNotFound(exchange);
                } else if (!"POST".equalsIgnoreCase(exchange.getRequestMethod())) {
                    sendMethodNotAllowed(exchange, "POST");
                } else {
                    validate(exchange);
                }
            } finally {
                exchange.close();
            }
        }

        private void validate(HttpExchange exchange) throws IOException {
            if (declaredContentLength(exchange) > maxBodyBytes) {
                sendPayloadTooLarge(exchange);
                return;
            }
            byte[] body = readBody(exchange);
            if (body == null) {
                sendPayloadTooLarge(exchange);
                return;
            }
            ValidationReport report;
            try {
                ValidationRequestDto request = mapper.parse(body);
                ValidationRequestMapper.MappedRequest mapped = mapper.map(request);
                report = mapped.usesExplicitProfile()
                        ? service.validate(mapped.model(), mapped.profile())
                        : service.validate(mapped.model(), mapped.platformKey());
            } catch (InvalidRequestException e) {
                sendError(exchange, 400, e.getMessage());
                return;
            }
            send(exchange, 200, json.writeValueAsBytes(ValidationResponseDto.from(report)));
        }
    }

    private final class NotFoundHandler implements HttpHandler {

        @Override
        public void handle(HttpExchange exchange) throws IOException {
            try {
                sendNotFound(exchange);
            } finally {
                exchange.close();
            }
        }
    }

    private byte[] readBody(HttpExchange exchange) throws IOException {
        try (InputStream in = exchange.getRequestBody()) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[READ_BUFFER];
            long total = 0;
            int read;
            while ((read = in.read(buffer)) != -1) {
                total += read;
                if (total > maxBodyBytes) {
                    return null;
                }
                out.write(buffer, 0, read);
            }
            return out.toByteArray();
        }
    }

    private static long declaredContentLength(HttpExchange exchange) {
        String header = exchange.getRequestHeaders().getFirst("Content-Length");
        if (header == null) {
            return -1;
        }
        try {
            return Long.parseLong(header.strip());
        } catch (NumberFormatException e) {
            return -1;
        }
    }

    private void send(HttpExchange exchange, int status, byte[] body) throws IOException {
        exchange.getResponseHeaders().set("Content-Type", JSON_CONTENT_TYPE);
        exchange.sendResponseHeaders(status, body.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(body);
        }
    }

    private void sendError(HttpExchange exchange, int status, String message) throws IOException {
        Map<String, Object> error = new LinkedHashMap<>();
        error.put("status", status);
        error.put("error", message == null ? "" : message);
        send(exchange, status, json.writeValueAsBytes(error));
    }

    private void sendNotFound(HttpExchange exchange) throws IOException {
        sendError(exchange, 404, "Ресурс не найден: " + exchange.getRequestURI().getPath());
    }

    private void sendMethodNotAllowed(HttpExchange exchange, String allow) throws IOException {
        exchange.getResponseHeaders().set("Allow", allow);
        sendError(exchange, 405, "Метод " + exchange.getRequestMethod() + " не поддерживается, ожидается " + allow);
    }

    private void sendPayloadTooLarge(HttpExchange exchange) throws IOException {
        exchange.getResponseHeaders().set("Connection", "close");
        sendError(exchange, 413, "Тело запроса превышает лимит " + maxBodyBytes + " байт");
    }
}
