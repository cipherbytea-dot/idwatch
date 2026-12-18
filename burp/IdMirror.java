import burp.api.montoya.BurpExtension;
import burp.api.montoya.MontoyaApi;
import burp.api.montoya.core.ToolSource;
import burp.api.montoya.core.ToolType;
import burp.api.montoya.extension.ExtensionUnloadingHandler;
import burp.api.montoya.http.handler.HttpHandler;
import burp.api.montoya.http.handler.HttpRequestToBeSent;
import burp.api.montoya.http.handler.HttpResponseReceived;
import burp.api.montoya.http.handler.RequestToBeSentAction;
import burp.api.montoya.http.handler.ResponseReceivedAction;
import burp.api.montoya.http.message.requests.HttpRequest;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse.BodyHandlers;
import java.time.Duration;
import java.time.Instant;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/**
 * IdMirror: dumb mirror Burp extension (Montoya API, Burp 2023.x+).
 * Hooks every request/response Burp processes and POSTs a JSON event to the
 * local idwatch ingest (127.0.0.1:9000/ingest). No business logic.
 * Non-blocking: work runs on a single daemon worker with a short timeout;
 * failures are ignored so browsing never stalls.
 *
 * Compile (target Java 17 to match montoya-api.jar):
 *   cd burp
 *   javac --release 17 -cp montoya-api.jar IdMirror.java
 *   jar cf IdMirror.jar IdMirror*.class META-INF/services/burp.api.montoya.BurpExtension
 * Load: Burp Suite > Extensions > Add > Java > select burp/IdMirror.jar
 */
public class IdMirror implements BurpExtension {
    private static final String INGEST_URL = "http://127.0.0.1:9000/ingest";
    private static final int MAX_BODY = 64 * 1024;

    private final HttpClient client = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(1))
            .build();

    // Bounded queue + discard policy: if ingest is slow, drop mirror events, never block Burp.
    private final ThreadPoolExecutor worker = new ThreadPoolExecutor(
            1, 1, 0L, TimeUnit.MILLISECONDS, new ArrayBlockingQueue<>(1000),
            r -> {
                Thread t = new Thread(r, "idwatch-mirror");
                t.setDaemon(true);
                return t;
            },
            new ThreadPoolExecutor.DiscardPolicy());

    @Override
    public void initialize(MontoyaApi api) {
        api.extension().setName("IdMirror");
        api.http().registerHttpHandler(new HttpHandler() {
            @Override
            public RequestToBeSentAction handleHttpRequestToBeSent(HttpRequestToBeSent request) {
                return RequestToBeSentAction.continueWith(request);
            }

            @Override
            public ResponseReceivedAction handleHttpResponseReceived(HttpResponseReceived response) {
                try {
                    mirror(response);
                } catch (Exception ignored) {
                    // Never let mirroring break Burp traffic handling.
                }
                return ResponseReceivedAction.continueWith(response);
            }
        });
        api.extension().registerUnloadingHandler(new ExtensionUnloadingHandler() {
            @Override
            public void extensionUnloaded() {
                worker.shutdownNow();
            }
        });
    }

    private void mirror(HttpResponseReceived response) {
        HttpRequest req = response.initiatingRequest();
        String method = req.method();
        String url = req.url();
        int status = response.statusCode();
        int respLen = response.body().length();
        String timestamp = Instant.now().toString();

        String contentType = req.headerValue("Content-Type");
        // Body only when request Content-Type is JSON (application/json or */*+json)
        // and the raw body fits MAX_BODY. Otherwise body = null.
        String body = null;
        if (contentType != null && isJson(contentType) && req.body().length() <= MAX_BODY) {
            body = req.bodyToString();
        }

        String source = mapSource(response.toolSource());

        StringBuilder sb = new StringBuilder(256);
        sb.append('{');
        sb.append("\"method\":").append(jsonString(method)).append(',');
        sb.append("\"url\":").append(jsonString(url)).append(',');
        sb.append("\"status\":").append(status).append(',');
        sb.append("\"resp_len\":").append(respLen).append(',');
        sb.append("\"timestamp\":").append(jsonString(timestamp)).append(',');
        sb.append("\"content_type\":").append(jsonString(contentType)).append(',');
        sb.append("\"body\":").append(jsonString(body)).append(',');
        sb.append("\"source\":").append(jsonString(source));
        sb.append('}');

        String payload = sb.toString();
        worker.submit(() -> {
            try {
                java.net.http.HttpRequest post = java.net.http.HttpRequest.newBuilder()
                        .uri(URI.create(INGEST_URL))
                        .timeout(Duration.ofSeconds(2))
                        .header("Content-Type", "application/json")
                        .POST(BodyPublishers.ofString(payload))
                        .build();
                client.send(post, BodyHandlers.discarding());
            } catch (Exception ignored) {
                // Ingest down or slow: ignore.
            }
        });
    }

    private static boolean isJson(String contentType) {
        String base = contentType.split(";", 2)[0].trim().toLowerCase();
        return base.equals("application/json") || base.endsWith("+json");
    }

    private static String mapSource(ToolSource toolSource) {
        if (toolSource == null) return "other";
        ToolType type = toolSource.toolType();
        if (type == ToolType.PROXY) return "proxy";
        if (type == ToolType.REPEATER) return "repeater";
        if (type == ToolType.INTRUDER) return "intruder";
        return "other";
    }

    private static String jsonString(String s) {
        if (s == null) return "null";
        StringBuilder sb = new StringBuilder(s.length() + 2);
        sb.append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\b': sb.append("\\b"); break;
                case '\f': sb.append("\\f"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                default:
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
            }
        }
        sb.append('"');
        return sb.toString();
    }
}
