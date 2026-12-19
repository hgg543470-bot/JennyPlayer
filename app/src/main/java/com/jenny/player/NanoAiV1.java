package com.jenny.player;

import android.content.Context;
import android.os.Build;

import org.json.JSONObject;

import java.util.List;
import java.util.concurrent.TimeUnit;

/**
 * [FIX-NANO-AI-V1] Gemini Nano — ИИ Google прямо в телефоне (служба AICore), без интернета, ключа и VPN.
 * Просьба пользователя (19.12.2026): «давай добавим, если нет — то нет, пусть только пишет, что не судьба,
 * а не молчит». Есть не на всех телефонах: Google разрешает его только на части моделей (на телефоне
 * пользователя служба com.google.android.aicore стоит). Доступ — через официальную библиотеку ML Kit GenAI
 * (com.google.mlkit:genai-prompt). Вызывается из Python (claude_search_loader.py) через Chaquopy.
 * Все методы возвращают JSON-строку и никогда не бросают исключений: на старом Android (ниже 8.0, где
 * библиотека не работает) или без служб Google отвечают «unavailable» с причиной.
 */
public final class NanoAiV1 {
    private NanoAiV1() {}

    private static volatile Object modelV1 = null;                  // GenerativeModelFutures
    private static volatile long downloadedBytesV1 = 0L;
    private static volatile String downloadStateV1 = "";            // "", "downloading", "done", "failed: …"

    private static String err(String status, Throwable e) {
        try {
            JSONObject o = new JSONObject();
            o.put("status", status);
            String m = e == null ? "" : (e.getClass().getSimpleName() + ": " + String.valueOf(e.getMessage()));
            if (e instanceof com.google.mlkit.genai.common.GenAiException) {
                o.put("code", ((com.google.mlkit.genai.common.GenAiException) e).getErrorCode());
            }
            o.put("error", m.length() > 400 ? m.substring(0, 400) : m);
            return o.toString();
        } catch (Throwable t) {
            return "{\"status\":\"" + status + "\"}";
        }
    }

    private static com.google.mlkit.genai.prompt.java.GenerativeModelFutures model() {
        Object m = modelV1;
        if (m == null) {
            synchronized (NanoAiV1.class) {
                m = modelV1;
                if (m == null) {
                    m = com.google.mlkit.genai.prompt.java.GenerativeModelFutures.from(
                            com.google.mlkit.genai.prompt.Generation.INSTANCE.getClient());
                    modelV1 = m;
                }
            }
        }
        return (com.google.mlkit.genai.prompt.java.GenerativeModelFutures) m;
    }

    private static Throwable cause(Throwable e) {
        Throwable c = e;
        while (c instanceof java.util.concurrent.ExecutionException && c.getCause() != null) c = c.getCause();
        return c;
    }

    /** Состояние: available / downloadable / downloading / unavailable (+ причина). */
    public static String status(Context ctx) {
        if (Build.VERSION.SDK_INT < 26) return "{\"status\":\"unavailable\",\"error\":\"нужен Android 8.0 или новее\"}";
        try {
            Integer st = model().checkStatus().get(20, TimeUnit.SECONDS);
            String s;
            int v = st == null ? 0 : st;
            if (v == com.google.mlkit.genai.common.FeatureStatus.AVAILABLE) s = "available";
            else if (v == com.google.mlkit.genai.common.FeatureStatus.DOWNLOADABLE) s = "downloadable";
            else if (v == com.google.mlkit.genai.common.FeatureStatus.DOWNLOADING) s = "downloading";
            else s = "unavailable";
            JSONObject o = new JSONObject();
            o.put("status", s);
            o.put("bytes", downloadedBytesV1);
            o.put("download", downloadStateV1);
            if ("available".equals(s)) {
                try { o.put("model", String.valueOf(model().getBaseModelName().get(5, TimeUnit.SECONDS))); } catch (Throwable ignored) {}
            }
            return o.toString();
        } catch (Throwable e) {
            return err("unavailable", cause(e));
        }
    }

    /** Запустить скачивание модели (служба Google качает её сама; прогресс — в status()). */
    public static String download(Context ctx) {
        if (Build.VERSION.SDK_INT < 26) return "{\"status\":\"unavailable\",\"error\":\"нужен Android 8.0 или новее\"}";
        try {
            downloadStateV1 = "downloading";
            downloadedBytesV1 = 0L;
            model().download(new com.google.mlkit.genai.common.DownloadCallback() {
                @Override public void onDownloadStarted(long total) { downloadStateV1 = "downloading"; }
                @Override public void onDownloadProgress(long bytes) { downloadedBytesV1 = bytes; }
                @Override public void onDownloadCompleted() { downloadStateV1 = "done"; }
                @Override public void onDownloadFailed(com.google.mlkit.genai.common.GenAiException e) {
                    downloadStateV1 = "failed: " + e.getErrorCode() + " " + e.getMessage();
                }
            });
            return "{\"status\":\"downloading\"}";
        } catch (Throwable e) {
            downloadStateV1 = "failed: " + cause(e);
            return err("unavailable", cause(e));
        }
    }

    /** Вопрос модели; ответ — {"status":"ok","text":"…"} или {"status":"error",…}. */
    public static String ask(Context ctx, String prompt, int timeoutMs) {
        if (Build.VERSION.SDK_INT < 26) return "{\"status\":\"error\",\"error\":\"нужен Android 8.0 или новее\"}";
        try {
            com.google.mlkit.genai.prompt.GenerateContentResponse r =
                    model().generateContent(prompt).get(Math.max(3000, timeoutMs), TimeUnit.MILLISECONDS);
            StringBuilder sb = new StringBuilder();
            List<com.google.mlkit.genai.prompt.Candidate> cs = r == null ? null : r.getCandidates();
            if (cs != null && !cs.isEmpty() && cs.get(0) != null && cs.get(0).getText() != null) sb.append(cs.get(0).getText());
            JSONObject o = new JSONObject();
            o.put("status", "ok");
            o.put("text", sb.toString());
            return o.toString();
        } catch (Throwable e) {
            return err("error", cause(e));
        }
    }
}
