package com.jenny.player;

import android.content.pm.PackageManager;
import android.os.Handler;
import android.os.Looper;

import java.io.ByteArrayOutputStream;
import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.concurrent.ConcurrentLinkedQueue;

import rikka.shizuku.Shizuku;

/**
 * [FIX-YTM-EXO-SHIZUKU] Мост к Shizuku для «Ловли блох».
 *
 * Демон расшифровки раньше жил в Termux и ходил к файлам YouTube Music через `rish`.
 * Внутри JennyPlayer `rish` недоступен (он лежит в приватной папке Termux), поэтому
 * команды с правами shell (uid 2000) выполняются здесь, через Shizuku API.
 * Python вызывает эти статические методы через Chaquopy: jclass("com.jenny.player.ShizukuBridge").
 */
public final class ShizukuBridge {
    private static final int REQ_CODE = 4242;
    private static volatile Process streamProc = null;
    private static final ConcurrentLinkedQueue<String> streamLines = new ConcurrentLinkedQueue<>();
    private static volatile String lastError = "";

    private ShizukuBridge() {}

    /** Shizuku-сервер запущен и прислал приложению связь. */
    public static boolean isRunning() {
        try { return Shizuku.pingBinder(); } catch (Throwable t) { lastError = String.valueOf(t); return false; }
    }

    /** Пользователь уже разрешил JennyPlayer доступ в Shizuku. */
    public static boolean hasPermission() {
        try {
            if (!Shizuku.pingBinder()) return false;
            if (Shizuku.isPreV11()) return false;
            return Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED;
        } catch (Throwable t) { lastError = String.valueOf(t); return false; }
    }

    /** Показать окно Shizuku «Разрешить JennyPlayer?». */
    public static void requestPermission() {
        new Handler(Looper.getMainLooper()).post(() -> {
            try {
                if (Shizuku.pingBinder() && !hasPermission()) Shizuku.requestPermission(REQ_CODE);
            } catch (Throwable t) { lastError = String.valueOf(t); }
        });
    }

    public static String getLastError() { return lastError; }

    /* Shizuku.newProcess в API 13 закрыт (private), но именно им пользуется сам rish. */
    private static Process newProcess(String cmd) throws Exception {
        Method m = Shizuku.class.getDeclaredMethod("newProcess", String[].class, String[].class, String.class);
        m.setAccessible(true);
        return (Process) m.invoke(null, new String[]{"sh", "-c", cmd}, null, null);
    }

    private static byte[] readAll(InputStream in) throws Exception {
        ByteArrayOutputStream bo = new ByteArrayOutputStream();
        byte[] buf = new byte[65536];
        int n;
        while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
        return bo.toByteArray();
    }

    /** Выполнить команду с правами shell и вернуть её вывод (stdout). Ошибка → null. */
    public static byte[] run(String cmd, long timeoutMs) {
        if (!hasPermission()) { lastError = "no shizuku permission"; return null; }
        Process p = null;
        try {
            p = newProcess(cmd);
            final Process fp = p;
            // stderr вычитываем отдельно, чтобы процесс не застрял на полном буфере
            new Thread(() -> { try { readAll(fp.getErrorStream()); } catch (Throwable ignored) {} }).start();
            byte[] out = readAll(p.getInputStream());
            p.waitFor(); // вывод уже прочитан до конца — процесс завершился (timeoutMs оставлен на будущее)
            return out;
        } catch (Throwable t) {
            lastError = String.valueOf(t);
            return null;
        } finally {
            if (p != null) try { p.destroy(); } catch (Throwable ignored) {}
        }
    }

    /** Запустить долгую команду (logcat) и складывать её строки в очередь. */
    public static boolean startStream(String cmd) {
        stopStream();
        if (!hasPermission()) { lastError = "no shizuku permission"; return false; }
        try {
            final Process p = newProcess(cmd);
            streamProc = p;
            new Thread(() -> {
                try (BufferedReader r = new BufferedReader(new InputStreamReader(p.getInputStream(), "UTF-8"))) {
                    String line;
                    while ((line = r.readLine()) != null) {
                        streamLines.add(line);
                        while (streamLines.size() > 4000) streamLines.poll();
                    }
                } catch (Throwable t) {
                    lastError = String.valueOf(t);
                } finally {
                    if (streamProc == p) streamProc = null;
                }
            }, "jenny-exo-logcat").start();
            return true;
        } catch (Throwable t) {
            lastError = String.valueOf(t);
            return false;
        }
    }

    public static boolean isStreamAlive() { return streamProc != null; }

    /** Забрать накопленные строки (очередь очищается). */
    public static String[] drainStream() {
        ArrayList<String> out = new ArrayList<>();
        String s;
        while ((s = streamLines.poll()) != null) out.add(s);
        return out.toArray(new String[0]);
    }

    public static void stopStream() {
        Process p = streamProc;
        streamProc = null;
        if (p != null) try { p.destroy(); } catch (Throwable ignored) {}
    }
}
