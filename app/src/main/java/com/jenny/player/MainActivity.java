package com.jenny.player;
import android.view.WindowManager;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.Settings;
import android.system.Os;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import android.database.Cursor;
import android.provider.OpenableColumns;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.InputStream;
import org.json.JSONObject;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import java.io.ByteArrayInputStream;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;
import org.json.JSONArray;

public class MainActivity extends AppCompatActivity {
    private static final int REQ_PERM_STORAGE = 1;
    private static final int REQ_PERM_NOTIF = 2;
    private static final int REQ_PICK_FOLDER = 42;
    private static final int REQ_PICK_TORRENT = 43;
    private static final int REQ_OVERLAY_PERM = 44;
    // === BEGIN JENNY_V238_DIRECT_MEDIA_FIELDS ===
    private static final AtomicLong directMediaHitsV238 = new AtomicLong(0L);
    // [FIX-DIRECT-MEDIA-SWITCH-V434] Выключатель «прямой отдачи с диска» (перехват /api/media/ ниже). На телефоне
    // 3-я/4-я передача (Web API) молчит после перемотки, а opus не играет вовсе, хотя на стенде без этого
    // перехватчика и Python-сервер, и страница работают исправно. Чтобы проверить перехватчик на устройстве,
    // он теперь выключается галочкой в настройках: при false запросы уходят в Python-сервер, как на стенде.
    private static volatile boolean directMediaEnabledV434 = true;
    private static volatile long cachedPresetMtimeV238 = -1L;
    private static volatile List<String> cachedLookupDirsV238 = null;
    private static final Object presetCacheLockV238 = new Object();
    // === END JENNY_V238_DIRECT_MEDIA_FIELDS ===
    private static MainActivity instance;
    private static WebView webView;
    private static boolean isPageLoaded = false;
    private static String pendingTorrentPayload = null;
    private static String pendingTorrentName = null;
    // === JENNY_V220_JAVA_PATCH ===
    private static boolean isVideoFullscreenV132 = false;
    private static boolean isVideoLockedV132 = false;
    private static Runnable immersiveRehideRunnableV242 = null;
    private static boolean isVideoActiveV132 = false;
    private static boolean isVideoAudioOnlyModeV220 = false;
    private static float videoAspectRatioV220 = 16.0f / 9.0f;
    private static boolean isDesktopOverlayActiveV132 = false;
    private static boolean pendingOverlayAfterGrantV147 = false;
    private static boolean waitingForPermScreenV148 = false;
    private static long permFlowLockUntilMsV152 = 0L;
    private static long overlayGrantProtectionUntilMsV153 = 0L;
    private static boolean subSettingsLaunchedV154 = false;
    private static int bringBackTicksV155 = 0;
    private static Runnable bringBackRunnableV155 = null;
    private static int permWatchTicksV147 = 0;
    private static final android.os.Handler permWatchHandlerV147 = new android.os.Handler(android.os.Looper.getMainLooper());
    private static Runnable permWatchRunnableV147 = null;
    private static Runnable storageWatchRunnableV165 = null;
    private static int storageWatchTicksV165 = 0;
    private static Runnable notifWatchRunnableV165 = null;
    private static int notifWatchTicksV165 = 0;
    private static boolean isOpeningSettingsV146 = false;
    private static int savedOverlayW = 0;
    private static int savedOverlayH = 0;
    private static int savedOverlayX = 24;
    private static int savedOverlayY = 140;
    private static android.widget.FrameLayout overlayContainerV132 = null;
    private static android.view.WindowManager wmV132 = null;
    private static android.view.WindowManager.LayoutParams overlayParamsV132 = null;

    private void handleIncomingTorrentIntent(Intent intent) {
        if (intent == null) return;
        try {
            String action = intent.getAction();
            if (Intent.ACTION_VIEW.equals(action)) {
                Uri data = intent.getData();
                if (data != null) {
                    String scheme = data.getScheme();
                    if ("magnet".equalsIgnoreCase(scheme)) {
                        pendingTorrentPayload = data.toString();
                        pendingTorrentName = "Magnet Link";
                    } else {
                        readTorrentUriToPending(data);
                    }
                }
            } else if (Intent.ACTION_SEND.equals(action)) {
                String sharedText = intent.getStringExtra(Intent.EXTRA_TEXT);
                if (sharedText != null && sharedText.contains("magnet:?")) {
                    int idx = sharedText.indexOf("magnet:?");
                    String mag = sharedText.substring(idx).trim().split("\\s+")[0];
                    pendingTorrentPayload = mag;
                    pendingTorrentName = "Shared Magnet";
                } else {
                    Uri streamUri = intent.getParcelableExtra(Intent.EXTRA_STREAM);
                    if (streamUri != null) {
                        readTorrentUriToPending(streamUri);
                    }
                }
            }
            if (pendingTorrentPayload != null && webView != null) {
                webView.postDelayed(() -> evalJs("if(window.checkAndroidPendingTorrentV114) window.checkAndroidPendingTorrentV114();"), 250);
                webView.postDelayed(() -> evalJs("if(window.checkAndroidPendingTorrentV114) window.checkAndroidPendingTorrentV114();"), 1800);
            }
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

    private void readTorrentUriToPending(Uri uri) {
        try {
            String displayName = "external.torrent";
            if ("content".equalsIgnoreCase(uri.getScheme())) {
                try (Cursor cursor = getContentResolver().query(uri, null, null, null, null)) {
                    if (cursor != null && cursor.moveToFirst()) {
                        int nameIdx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                        if (nameIdx >= 0) {
                            String n = cursor.getString(nameIdx);
                            if (n != null && !n.isEmpty()) displayName = n;
                        }
                    }
                } catch (Exception ignored) {}
            } else if (uri.getLastPathSegment() != null) {
                displayName = uri.getLastPathSegment();
            }

            try (InputStream is = getContentResolver().openInputStream(uri)) {
                if (is == null) return;
                ByteArrayOutputStream buffer = new ByteArrayOutputStream();
                byte[] chunk = new byte[16384];
                int nRead;
                while ((nRead = is.read(chunk, 0, chunk.length)) != -1) {
                    buffer.write(chunk, 0, nRead);
                }
                byte[] rawBytes = buffer.toByteArray();
                if (rawBytes.length > 0) {
                    pendingTorrentPayload = "B64TOR:" + Base64.encodeToString(rawBytes, Base64.NO_WRAP);
                    pendingTorrentName = displayName;
                }
            }
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

    
    // === JENNY_V242_GLOBAL_IMMERSIVE_STICKY ===
    // === BEGIN JENNY_V243_SAFE_INSETS_LOCK ===
    private static final int PLAYER_TOP_OFFSET_PX_V244 = 150;
    private static final int PLAYER_BOTTOM_OFFSET_PX_V244 = 150;
    private boolean insetsListenerAttachedV243 = false;
    private int currentImeBottomPxV244 = 0;

    private String computeSafeAreaInsetsJsonV243() {
        return "{\"top\":0,\"bottom\":0,\"left\":0,\"right\":0,\"overlay\":"
                + isDesktopOverlayActiveV132 + ",\"fullscreen\":" + isVideoFullscreenV132 + "}";
    }

    private void applyPlayerViewportMarginsV244() {
        if (webView == null) return;
        try {
            android.view.Window win = getWindow();
            View decor = (win != null) ? win.getDecorView() : null;
            if (decor != null) {
                decor.setBackgroundColor(0xFF000000);
            }
            android.view.ViewGroup contentGroup = findViewById(android.R.id.content);
            if (contentGroup != null) {
                android.view.View cur = contentGroup;
                while (cur != null) {
                    cur.setBackgroundColor(0xFF000000);
                    if (cur.getPaddingTop() != 0 || cur.getPaddingBottom() != 0
                            || cur.getPaddingLeft() != 0 || cur.getPaddingRight() != 0) {
                        cur.setPadding(0, 0, 0, 0);
                    }
                    if (cur == decor) break;
                    android.view.ViewParent vp = cur.getParent();
                    cur = (vp instanceof android.view.View) ? (android.view.View) vp : null;
                }
            }

            if (isDesktopOverlayActiveV132) {
                android.view.ViewGroup.LayoutParams olp = webView.getLayoutParams();
                if (olp instanceof android.view.ViewGroup.MarginLayoutParams) {
                    android.view.ViewGroup.MarginLayoutParams m = (android.view.ViewGroup.MarginLayoutParams) olp;
                    if (m.topMargin != 0 || m.bottomMargin != 0 || m.leftMargin != 0 || m.rightMargin != 0) {
                        m.topMargin = 0;
                        m.bottomMargin = 0;
                        m.leftMargin = 0;
                        m.rightMargin = 0;
                        webView.setLayoutParams(m);
                    }
                }
                syncZoneViewsV423(contentGroup, false);
                return;
            }

            if (contentGroup != null && webView.getParent() == contentGroup) {
                boolean isLandscape = getResources().getConfiguration().orientation
                        == android.content.res.Configuration.ORIENTATION_LANDSCAPE;
                // [FIX-SYSTEM-ZONES-V423] Было: жёстко по 150 пикселей сверху и снизу. Теперь высота зон берётся
                // у самой системы (строка состояния с вырезом камеры и панель навигации), см. detectSystemZonesV423().
                detectSystemZonesV423();
                int wantTop = isLandscape ? 0 : zoneTopPxV423;
                int wantBot = isLandscape
                        ? Math.max(0, currentImeBottomPxV244)
                        : Math.max(zoneBotPxV423, currentImeBottomPxV244);

                android.view.ViewGroup.LayoutParams rawLp = webView.getLayoutParams();
                android.widget.FrameLayout.LayoutParams flp = (rawLp instanceof android.widget.FrameLayout.LayoutParams)
                        ? (android.widget.FrameLayout.LayoutParams) rawLp
                        : new android.widget.FrameLayout.LayoutParams(
                                android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                                android.view.ViewGroup.LayoutParams.MATCH_PARENT);

                if (flp.topMargin != wantTop || flp.bottomMargin != wantBot
                        || flp.leftMargin != 0 || flp.rightMargin != 0
                        || flp.width != android.view.ViewGroup.LayoutParams.MATCH_PARENT
                        || flp.height != android.view.ViewGroup.LayoutParams.MATCH_PARENT) {
                    flp.width = android.view.ViewGroup.LayoutParams.MATCH_PARENT;
                    flp.height = android.view.ViewGroup.LayoutParams.MATCH_PARENT;
                    flp.topMargin = wantTop;
                    flp.bottomMargin = wantBot;
                    flp.leftMargin = 0;
                    flp.rightMargin = 0;
                    webView.setLayoutParams(flp);
                    webView.requestLayout();
                }
                syncZoneViewsV423(contentGroup, !isLandscape);
            }
        } catch (Throwable ignored) {}
    }

    @Override
    public void onConfigurationChanged(android.content.res.Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        applyVideoSystemUiLockV132();
    }

    private void applyVideoSystemUiLockV132() {
        runOnUiThread(() -> {
            try {
                android.view.Window win = getWindow();
                if (win == null) return;
                View decor = win.getDecorView();
                boolean keepAwake = isVideoFullscreenV132 || isVideoLockedV132;

                win.setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(0xFF000000));
                decor.setBackgroundColor(0xFF000000);
                win.addFlags(android.view.WindowManager.LayoutParams.FLAG_FULLSCREEN);
                win.clearFlags(android.view.WindowManager.LayoutParams.FLAG_FORCE_NOT_FULLSCREEN);

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
                    win.setStatusBarColor(0xFF000000);
                    win.setNavigationBarColor(0xFF000000);
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    try {
                        win.setNavigationBarContrastEnforced(false);
                        win.setStatusBarContrastEnforced(false);
                    } catch (Throwable ignored) {}
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                    android.view.WindowManager.LayoutParams lp = win.getAttributes();
                    if (lp.layoutInDisplayCutoutMode != android.view.WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES) {
                        lp.layoutInDisplayCutoutMode = android.view.WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
                        win.setAttributes(lp);
                    }
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    try {
                        win.setDecorFitsSystemWindows(false);
                    } catch (Throwable ignored) {}
                }

                if (webView != null) {
                    webView.setBackgroundColor(0xFF000000);
                }

                if (!insetsListenerAttachedV243 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.KITKAT_WATCH) {
                    insetsListenerAttachedV243 = true;
                    decor.setOnApplyWindowInsetsListener((v, insets) -> {
                        int imeBot = 0;
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                            try {
                                imeBot = insets.getInsets(android.view.WindowInsets.Type.ime()).bottom;
                            } catch (Throwable ignored) {}
                        } else {
                            int sysBot = insets.getSystemWindowInsetBottom();
                            if (sysBot > 260) imeBot = sysBot;
                        }
                        if (imeBot != currentImeBottomPxV244) {
                            currentImeBottomPxV244 = imeBot;
                            applyPlayerViewportMarginsV244();
                            if (imeBot == 0) {
                                permWatchHandlerV147.postDelayed(() -> applyVideoSystemUiLockV132(), 120L);
                            }
                        } else {
                            applyPlayerViewportMarginsV244();
                        }
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                            return android.view.WindowInsets.CONSUMED;
                        }
                        return insets.consumeSystemWindowInsets();
                    });
                }

                if (keepAwake) {
                    win.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                } else {
                    win.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                }

                int flags = View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY;
                decor.setSystemUiVisibility(flags);

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    try {
                        android.view.WindowInsetsController ic = win.getInsetsController();
                        if (ic != null) {
                            ic.hide(android.view.WindowInsets.Type.statusBars()
                                    | android.view.WindowInsets.Type.navigationBars());
                            ic.setSystemBarsBehavior(
                                    android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                        }
                    } catch (Throwable ignored) {}
                }

                applyPlayerViewportMarginsV244();
            } catch (Exception ignored) {}
        });
    }
// === END JENNY_V243_SAFE_INSETS_LOCK ===

    // === BEGIN [FIX-SYSTEM-ZONES-V423] СВОИ ПОДСКАЗКИ В ВЕРХНЕЙ ЗОНЕ И СВОЙ МИНИ-БАР В НИЖНЕЙ ===
    // Причина: системные строка состояния и кнопки навигации скрыты, а на их месте оставались пустые чёрные
    // полосы по 150 пикселей (страница плеера в них не заходит — это отступы вокруг неё). Решение пользователя
    // (15.12.2026): высоту полос определять автоматически, в верхней показывать свои подсказки, в нижней — свой
    // мини-бар «назад / домой / список открытых окон». Полосы находятся вне страницы, поэтому рисуются здесь.
    private int zoneTopPxV423 = PLAYER_TOP_OFFSET_PX_V244;
    private int zoneBotPxV423 = PLAYER_BOTTOM_OFFSET_PX_V244;
    private volatile boolean zoneHintAvailableV423 = false;
    private android.widget.FrameLayout topHintBoxV423;
    private android.widget.TextView topHintTextV423;
    private android.widget.LinearLayout navBarV423;
    private NavIconViewV423 navListIconV423;
    private final Runnable hideTopHintRunnableV423 = new Runnable() {
        @Override public void run() { hideTopHintV423(); }
    };

    private int dpV423(float dp) {
        return Math.round(dp * getResources().getDisplayMetrics().density);
    }

    private int sysDimenPxV423(String name) {
        try {
            int id = getResources().getIdentifier(name, "dimen", "android");
            return id > 0 ? getResources().getDimensionPixelSize(id) : 0;
        } catch (Throwable t) {
            return 0;
        }
    }

    // Высота верхней зоны = строка состояния (или вырез камеры, если он выше); нижней = панель навигации.
    // Нижняя не меньше 40 dp (иначе в неё не попасть пальцем), верхняя не меньше 30 dp (иначе не прочитать подсказку).
    private void detectSystemZonesV423() {
        int top = 0;
        int bot = 0;
        try {
            android.view.WindowInsets wi = getWindow().getDecorView().getRootWindowInsets();
            if (wi != null) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    android.graphics.Insets sb = wi.getInsetsIgnoringVisibility(android.view.WindowInsets.Type.statusBars());
                    android.graphics.Insets nb = wi.getInsetsIgnoringVisibility(android.view.WindowInsets.Type.navigationBars());
                    android.graphics.Insets co = wi.getInsets(android.view.WindowInsets.Type.displayCutout());
                    top = Math.max(sb.top, co.top);
                    bot = Math.max(nb.bottom, co.bottom);
                } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P && wi.getDisplayCutout() != null) {
                    top = wi.getDisplayCutout().getSafeInsetTop();
                    bot = wi.getDisplayCutout().getSafeInsetBottom();
                }
            }
        } catch (Throwable ignored) {}
        top = Math.max(top, sysDimenPxV423("status_bar_height"));
        if (bot <= 0) bot = sysDimenPxV423("navigation_bar_height");
        int cap = Math.max(dpV423(48), getResources().getDisplayMetrics().heightPixels / 8);
        zoneTopPxV423 = (top > 0) ? Math.min(cap, Math.max(top, dpV423(30))) : PLAYER_TOP_OFFSET_PX_V244;
        zoneBotPxV423 = Math.min(cap, Math.max(bot, dpV423(40)));
    }

    private void buildZoneViewsV423() {
        topHintBoxV423 = new android.widget.FrameLayout(this);
        topHintBoxV423.setBackgroundColor(0xFF000000);
        topHintTextV423 = new android.widget.TextView(this);
        topHintTextV423.setTextColor(0xFFE6EDF3);
        topHintTextV423.setTextSize(android.util.TypedValue.COMPLEX_UNIT_SP, 12.5f);
        topHintTextV423.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        topHintTextV423.setGravity(android.view.Gravity.CENTER_VERTICAL);
        topHintTextV423.setIncludeFontPadding(false);
        topHintTextV423.setPadding(dpV423(14), 0, dpV423(14), 0);
        topHintTextV423.setVisibility(View.GONE);
        topHintTextV423.setOnClickListener(v -> hideTopHintV423());
        android.widget.FrameLayout.LayoutParams hintLp = new android.widget.FrameLayout.LayoutParams(
                android.view.ViewGroup.LayoutParams.WRAP_CONTENT,
                android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                android.view.Gravity.CENTER);
        hintLp.setMargins(dpV423(8), dpV423(3), dpV423(8), dpV423(3));
        topHintBoxV423.addView(topHintTextV423, hintLp);

        // [FIX-TOP-HINT-PAGES-V429] Новая карточка подсказки (старый topHintTextV423 оставлен как запасной).
        // Просьба пользователя (16.12.2026): подсказка занимала около 40% ширины верхней зоны (её прижимало к одной
        // стороне от выреза камеры) и половина текста не помещалась. Теперь карточка на всю ширину зоны, шрифт
        // мельче, узкий и моноширинный, текст обтекает вырез камеры с двух сторон, а длинный текст делится на
        // страницы: листать свайпом влево/вправо или тапом.
        topHintPagesV429 = new PagedHintViewV429(this);
        topHintPagesV429.setVisibility(View.INVISIBLE);
        topHintPagesV429.onClose = () -> hideTopHintV423();
        topHintPagesV429.onInteract = () -> rearmTopHintTimerV429();
        topHintPagesV429.onPagesKnown = () -> rearmTopHintTimerV429();
        android.widget.FrameLayout.LayoutParams pagesLp = new android.widget.FrameLayout.LayoutParams(
                android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                android.view.ViewGroup.LayoutParams.MATCH_PARENT);
        pagesLp.setMargins(dpV423(5), dpV423(2), dpV423(5), dpV423(2));
        topHintBoxV423.addView(topHintPagesV429, pagesLp);

        navBarV423 = new android.widget.LinearLayout(this);
        navBarV423.setOrientation(android.widget.LinearLayout.HORIZONTAL);
        navBarV423.setBackgroundColor(0xFF000000);
        navBarV423.setPadding(dpV423(28), 0, dpV423(28), 0);
        final String[] cmds = { "back", "home", "list" };
        for (int i = 0; i < 3; i++) {
            final String cmd = cmds[i];
            NavIconViewV423 icon = new NavIconViewV423(this, i);
            if (i == 2) navListIconV423 = icon;
            icon.setOnClickListener(v -> {
                if (isVideoLockedV132) return;
                try { v.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY); } catch (Throwable ignored) {}
                evalJs("if(window.jennyNavV423) window.jennyNavV423('" + cmd + "');");
            });
            navBarV423.addView(icon, new android.widget.LinearLayout.LayoutParams(
                    0, android.view.ViewGroup.LayoutParams.MATCH_PARENT, 1f));
        }
    }

    private void placeZoneViewV423(android.view.ViewGroup contentGroup, View v, int heightPx, int gravity) {
        if (v.getParent() != contentGroup) {
            if (v.getParent() instanceof android.view.ViewGroup) {
                ((android.view.ViewGroup) v.getParent()).removeView(v);
            }
            contentGroup.addView(v, new android.widget.FrameLayout.LayoutParams(
                    android.view.ViewGroup.LayoutParams.MATCH_PARENT, heightPx, gravity));
        } else {
            android.view.ViewGroup.LayoutParams lp = v.getLayoutParams();
            if (lp != null && lp.height != heightPx) {
                lp.height = heightPx;
                v.setLayoutParams(lp);
            }
        }
    }

    // Вызывается из applyPlayerViewportMarginsV244(): ставит обе зоны на место (после setContentView они
    // выпадают из разметки) и прячет их, когда полос нет (альбомная ориентация, режим оверлея).
    private void syncZoneViewsV423(android.view.ViewGroup contentGroup, boolean show) {
        try {
            if (contentGroup == null) return;
            if (!show && topHintBoxV423 == null) { zoneHintAvailableV423 = false; return; }
            if (topHintBoxV423 == null || navBarV423 == null) buildZoneViewsV423();
            placeZoneViewV423(contentGroup, topHintBoxV423, zoneTopPxV423, android.view.Gravity.TOP);
            placeZoneViewV423(contentGroup, navBarV423, zoneBotPxV423, android.view.Gravity.BOTTOM);
            boolean showNav = show && currentImeBottomPxV244 <= 0;   // при открытой клавиатуре нижней полосы нет
            int topVis = show ? View.VISIBLE : View.GONE;
            int navVis = showNav ? View.VISIBLE : View.GONE;
            if (topHintBoxV423.getVisibility() != topVis) topHintBoxV423.setVisibility(topVis);
            if (navBarV423.getVisibility() != navVis) navBarV423.setVisibility(navVis);
            zoneHintAvailableV423 = show;
            if (show) alignTopHintAroundCutoutV423();
        } catch (Throwable ignored) {}
    }

    // Если вырез камеры стоит посередине верхней зоны, подсказка прижимается к более свободной стороне.
    private void alignTopHintAroundCutoutV423() {
        try {
            if (topHintTextV423 == null || Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return;
            android.view.WindowInsets wi = getWindow().getDecorView().getRootWindowInsets();
            android.view.DisplayCutout dc = (wi != null) ? wi.getDisplayCutout() : null;
            int screenW = getResources().getDisplayMetrics().widthPixels;
            int gravity = android.view.Gravity.CENTER;
            int maxW = screenW - dpV423(16);
            if (dc != null) {
                for (android.graphics.Rect r : dc.getBoundingRects()) {
                    if (r.top > zoneTopPxV423 || r.width() >= screenW * 0.8f) continue;
                    int freeLeft = r.left;
                    int freeRight = screenW - r.right;
                    if (r.left < screenW / 2 + dpV423(60) && r.right > screenW / 2 - dpV423(60)) {
                        // вырез около середины
                        if (freeLeft >= freeRight) {
                            gravity = android.view.Gravity.START | android.view.Gravity.CENTER_VERTICAL;
                            maxW = freeLeft - dpV423(14);
                        } else {
                            gravity = android.view.Gravity.END | android.view.Gravity.CENTER_VERTICAL;
                            maxW = freeRight - dpV423(14);
                        }
                    } else if (r.left < screenW / 2) {
                        maxW = Math.min(maxW, screenW - 2 * r.right - dpV423(8));   // вырез слева — по центру, но уже
                    } else {
                        maxW = Math.min(maxW, screenW - 2 * (screenW - r.left) - dpV423(8));
                    }
                }
            }
            android.widget.FrameLayout.LayoutParams lp = (android.widget.FrameLayout.LayoutParams) topHintTextV423.getLayoutParams();
            if (lp.gravity != gravity) {
                lp.gravity = gravity;
                topHintTextV423.setLayoutParams(lp);
            }
            topHintTextV423.setMaxWidth(Math.max(dpV423(120), maxW));
        } catch (Throwable ignored) {}
    }

    private void showTopHintV423(final String text, final String kind, final int ms) {
        runOnUiThread(() -> {
            try {
                if (topHintTextV423 == null || topHintBoxV423 == null || !zoneHintAvailableV423) return;
                int color = 0xFF7341BE;
                if ("ok".equals(kind)) color = 0xFF3FB950;
                else if ("warn".equals(kind)) color = 0xFFF85149;
                else if ("wait".equals(kind)) color = 0xFFE3B341;
                if (topHintPagesV429 != null) {   // [FIX-TOP-HINT-PAGES-V429] новая карточка на всю ширину
                    showTopHintPagedV429(text, color, ms);
                    return;
                }
                android.graphics.drawable.GradientDrawable bg = new android.graphics.drawable.GradientDrawable(
                        android.graphics.drawable.GradientDrawable.Orientation.TOP_BOTTOM,
                        new int[] { 0xFF202633, 0xFF10141B });
                bg.setCornerRadius(dpV423(13));
                bg.setStroke(Math.max(2, dpV423(1.2f)), color);
                topHintTextV423.setBackground(bg);
                boolean twoLines = zoneTopPxV423 >= dpV423(46);
                if (twoLines) {
                    topHintTextV423.setSingleLine(false);
                    topHintTextV423.setMaxLines(2);
                    topHintTextV423.setEllipsize(android.text.TextUtils.TruncateAt.END);
                    topHintTextV423.setSelected(false);
                } else {
                    // Одна строка: длинный текст сам прокручивается бегущей строкой
                    topHintTextV423.setSingleLine(true);
                    topHintTextV423.setEllipsize(android.text.TextUtils.TruncateAt.MARQUEE);
                    topHintTextV423.setMarqueeRepeatLimit(-1);
                    topHintTextV423.setSelected(true);
                }
                topHintTextV423.setText(text == null ? "" : text);
                topHintTextV423.animate().cancel();
                if (topHintTextV423.getVisibility() != View.VISIBLE) {
                    topHintTextV423.setAlpha(0f);
                    topHintTextV423.setTranslationY(-dpV423(8));
                    topHintTextV423.setVisibility(View.VISIBLE);
                }
                topHintTextV423.animate().alpha(1f).translationY(0f).setDuration(200L).start();
                topHintTextV423.removeCallbacks(hideTopHintRunnableV423);
                topHintTextV423.postDelayed(hideTopHintRunnableV423, Math.max(3000, Math.min(15000, ms)));
            } catch (Throwable ignored) {}
        });
    }

    private void showTopHintV423Bridge(String text, String kind, int ms) {
        showTopHintV423(text, kind, ms);
    }

    // === BEGIN [FIX-TOP-HINT-PAGES-V429] карточка подсказки на всю ширину верхней зоны, со страницами ===
    private PagedHintViewV429 topHintPagesV429;
    private int topHintBaseMsV429 = 6000;

    // Вырезы камеры, попадающие в верхнюю зону (в координатах экрана).
    private java.util.ArrayList<android.graphics.Rect> collectTopCutoutsV429() {
        java.util.ArrayList<android.graphics.Rect> out = new java.util.ArrayList<>();
        try {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return out;
            android.view.WindowInsets wi = getWindow().getDecorView().getRootWindowInsets();
            android.view.DisplayCutout dc = (wi != null) ? wi.getDisplayCutout() : null;
            if (dc == null) return out;
            int screenW = getResources().getDisplayMetrics().widthPixels;
            for (android.graphics.Rect r : dc.getBoundingRects()) {
                if (r.top > zoneTopPxV423 || r.width() >= screenW * 0.8f || r.width() <= 0) continue;
                out.add(new android.graphics.Rect(r));
            }
        } catch (Throwable ignored) {}
        return out;
    }

    private void showTopHintPagedV429(String text, int color, int ms) {
        topHintBaseMsV429 = Math.max(3000, Math.min(15000, ms));
        if (topHintTextV423 != null && topHintTextV423.getVisibility() == View.VISIBLE) {
            topHintTextV423.setVisibility(View.GONE);
        }
        topHintPagesV429.setCutoutsV429(collectTopCutoutsV429());
        topHintPagesV429.setHintV429(text == null ? "" : text, color);
        topHintPagesV429.animate().cancel();
        if (topHintPagesV429.getVisibility() != View.VISIBLE) {
            topHintPagesV429.setAlpha(0f);
            topHintPagesV429.setVisibility(View.VISIBLE);
        }
        topHintPagesV429.animate().alpha(1f).setDuration(200L).start();
        rearmTopHintTimerV429();
    }

    // Время показа: обычное на каждую страницу (длинная подсказка висит дольше); листание продлевает показ.
    private void rearmTopHintTimerV429() {
        try {
            if (topHintPagesV429 == null || topHintPagesV429.getVisibility() != View.VISIBLE) return;
            topHintPagesV429.removeCallbacks(hideTopHintRunnableV423);
            int pages = Math.max(1, Math.min(6, topHintPagesV429.getPageCountV429()));
            topHintPagesV429.postDelayed(hideTopHintRunnableV423, Math.min(30000L, (long) topHintBaseMsV429 * pages));
        } catch (Throwable ignored) {}
    }

    private static final class HintSegV429 {
        float x, y; int line; String s;
    }

    private static class PagedHintViewV429 extends View {
        Runnable onClose, onInteract, onPagesKnown;
        private final android.text.TextPaint paint = new android.text.TextPaint(android.graphics.Paint.ANTI_ALIAS_FLAG);
        private final android.text.TextPaint markPaint = new android.text.TextPaint(android.graphics.Paint.ANTI_ALIAS_FLAG);
        private final android.graphics.drawable.GradientDrawable bg;
        private final float d;
        private String text = "";
        private int accent = 0xFF7341BE;
        private java.util.ArrayList<android.graphics.Rect> cutouts = new java.util.ArrayList<>();
        private final java.util.ArrayList<java.util.ArrayList<HintSegV429>> pages = new java.util.ArrayList<>();
        private int page = 0;
        private float downX = 0f;
        private boolean dirty = true;
        private float lastBaseline = 0f;
        private int knownPages = -1;
        // [FIX-HINT-COPY-V435] Просьба пользователя (17.12.2026): отладочную строку (начинается с «🔧») неудобно
        // переписывать руками. У таких подсказок самая правая зона шириной 150 точек экрана — кнопка «КОПИЯ»:
        // касание кладёт весь текст подсказки в буфер обмена. Текст в эту зону не заходит.
        private boolean copyModeV435 = false;
        private boolean copiedV435 = false;
        private float copyZoneV435() {
            return copyModeV435 ? Math.min(150f, getWidth() / 3f) : 0f;
        }

        PagedHintViewV429(android.content.Context c) {
            super(c);
            d = c.getResources().getDisplayMetrics().density;
            float sp = c.getResources().getDisplayMetrics().scaledDensity;
            // Узкий моноширинный шрифт: системный моноширинный, сжатый по ширине (отдельный файл шрифта не нужен).
            paint.setTypeface(android.graphics.Typeface.MONOSPACE);
            paint.setTextSize(10.5f * sp);
            paint.setTextScaleX(0.82f);
            paint.setColor(0xFFE6EDF3);
            markPaint.setTypeface(android.graphics.Typeface.create(android.graphics.Typeface.MONOSPACE, android.graphics.Typeface.BOLD));
            markPaint.setTextSize(9.5f * sp);
            markPaint.setTextScaleX(0.82f);
            bg = new android.graphics.drawable.GradientDrawable(
                    android.graphics.drawable.GradientDrawable.Orientation.TOP_BOTTOM,
                    new int[] { 0xFF202633, 0xFF10141B });
            bg.setCornerRadius(9f * d);
            bg.setStroke(Math.max(2, (int) (1.2f * d)), accent);
            setBackground(bg);
        }

        void setCutoutsV429(java.util.ArrayList<android.graphics.Rect> list) {
            cutouts = (list != null) ? list : new java.util.ArrayList<android.graphics.Rect>();
            dirty = true;
        }

        void setHintV429(String t, int color) {
            text = (t == null ? "" : t).replace('\n', ' ').trim();
            copyModeV435 = text.startsWith("\uD83D\uDD27");   // 🔧
            copiedV435 = false;
            accent = color;
            bg.setStroke(Math.max(2, (int) (1.2f * d)), color);
            page = 0;
            dirty = true;
            knownPages = -1;
            if (getWidth() > 0 && getHeight() > 0) layoutPagesV429();
            invalidate();
        }

        int getPageCountV429() {
            return Math.max(1, pages.size());
        }

        @Override protected void onSizeChanged(int w, int h, int ow, int oh) {
            super.onSizeChanged(w, h, ow, oh);
            dirty = true;
            invalidate();
        }

        private void layoutPagesV429() {
            dirty = false;
            pages.clear();
            int w = getWidth(), h = getHeight();
            if (w <= 0 || h <= 0) { dirty = true; return; }
            if (text.length() == 0) return;
            android.graphics.Paint.FontMetrics fm = paint.getFontMetrics();
            float lineH = (fm.descent - fm.ascent) * 1.06f;
            float padY = 3f * d;
            int maxLines = Math.max(1, (int) Math.floor((h - 2f * padY) / lineH));
            fillV429(maxLines, 0f, fm, lineH);
            if (pages.size() == 1) {
                // Короткий текст: ставим его по центру высоты (занимаем только нужное число строк).
                int used = 0;
                for (HintSegV429 sg : pages.get(0)) used = Math.max(used, sg.line + 1);
                if (used > 0 && used < maxLines) {
                    java.util.ArrayList<java.util.ArrayList<HintSegV429>> keep = new java.util.ArrayList<>(pages);
                    float keepBase = lastBaseline;
                    fillV429(used, 0f, fm, lineH);
                    if (pages.size() != 1) { pages.clear(); pages.addAll(keep); lastBaseline = keepBase; }
                }
            } else if (pages.size() > 1) {
                // Несколько страниц: в конце последней строки оставляем место под отметку «2/5 ›».
                fillV429(maxLines, markPaint.measureText(" 99/99 >") + 4f * d, fm, lineH);
            }
            if (page >= pages.size()) page = Math.max(0, pages.size() - 1);
            if (knownPages != pages.size()) {
                knownPages = pages.size();
                if (onPagesKnown != null) post(onPagesKnown);
            }
        }

        // Раскладывает текст по «ячейкам»: строка целиком или две половины по сторонам от выреза камеры.
        private void fillV429(int lines, float reserveRight, android.graphics.Paint.FontMetrics fm, float lineH) {
            pages.clear();
            int w = getWidth(), h = getHeight();
            float padX = 10f * d;
            float minSeg = 36f * d;
            int[] loc = new int[2];
            try { getLocationOnScreen(loc); } catch (Throwable ignored) {}
            java.util.ArrayList<float[]> slots = new java.util.ArrayList<>();   // {x0, x1, baseline, line}
            float top0 = (h - lines * lineH) / 2f;
            for (int i = 0; i < lines; i++) {
                float top = top0 + i * lineH, bottom = top + lineH;
                float base = top + (lineH - (fm.descent - fm.ascent)) / 2f - fm.ascent;
                java.util.ArrayList<float[]> segs = new java.util.ArrayList<>();
                segs.add(new float[] { padX, w - padX - copyZoneV435() });
                for (android.graphics.Rect c : cutouts) {
                    float cx0 = c.left - loc[0] - 5f * d, cx1 = c.right - loc[0] + 5f * d;
                    float cy0 = c.top - loc[1], cy1 = c.bottom - loc[1];
                    if (cy1 <= top + 1f || cy0 >= bottom - 1f) continue;
                    java.util.ArrayList<float[]> next = new java.util.ArrayList<>();
                    for (float[] sg : segs) {
                        if (cx1 <= sg[0] || cx0 >= sg[1]) { next.add(sg); continue; }
                        if (cx0 - sg[0] >= minSeg) next.add(new float[] { sg[0], cx0 });
                        if (sg[1] - cx1 >= minSeg) next.add(new float[] { cx1, sg[1] });
                    }
                    segs = next;
                }
                if (i == lines - 1 && reserveRight > 0f && !segs.isEmpty()) {
                    float[] lastSg = segs.get(segs.size() - 1);
                    if (lastSg[1] - reserveRight - lastSg[0] >= minSeg) lastSg[1] -= reserveRight;
                }
                for (float[] sg : segs) slots.add(new float[] { sg[0], sg[1], base, i });
                if (i == lines - 1) lastBaseline = base;
            }
            if (slots.isEmpty()) {
                // вырез закрыл всё — раскладываем как будто его нет (лучше частично под вырезом, чем пусто)
                for (int i = 0; i < lines; i++) {
                    float top = top0 + i * lineH;
                    slots.add(new float[] { padX, w - padX - copyZoneV435(), top + (lineH - (fm.descent - fm.ascent)) / 2f - fm.ascent, i });
                }
            }
            String[] words = text.split("\\s+");
            int idx = 0;
            while (idx < words.length && pages.size() < 12) {
                java.util.ArrayList<HintSegV429> pg = new java.util.ArrayList<>();
                for (float[] sl : slots) {
                    if (idx >= words.length) break;
                    float slotW = sl[1] - sl[0];
                    String cur = "";
                    while (idx < words.length) {
                        String cand = (cur.length() == 0) ? words[idx] : (cur + " " + words[idx]);
                        if (paint.measureText(cand) <= slotW) {
                            cur = cand;
                            idx++;
                        } else if (cur.length() == 0) {
                            // слово длиннее ячейки — режем по буквам
                            int n = paint.breakText(words[idx], true, slotW, null);
                            if (n <= 0) n = 1;
                            n = Math.min(n, words[idx].length());
                            cur = words[idx].substring(0, n);
                            words[idx] = words[idx].substring(n);
                            if (words[idx].length() == 0) idx++;
                            break;
                        } else {
                            break;
                        }
                    }
                    if (cur.length() > 0) {
                        HintSegV429 sg = new HintSegV429();
                        sg.x = sl[0]; sg.y = sl[2]; sg.line = (int) sl[3]; sg.s = cur;
                        pg.add(sg);
                    }
                }
                if (pg.isEmpty()) break;
                pages.add(pg);
            }
        }

        @Override protected void onDraw(android.graphics.Canvas canvas) {
            super.onDraw(canvas);
            if (dirty) layoutPagesV429();
            if (pages.isEmpty()) return;
            if (page >= pages.size()) page = pages.size() - 1;
            for (HintSegV429 sg : pages.get(page)) {
                canvas.drawText(sg.s, sg.x, sg.y, paint);
            }
            if (pages.size() > 1) {
                String m = (page + 1) + "/" + pages.size() + (page < pages.size() - 1 ? " >" : " <");
                markPaint.setColor(accent);
                canvas.drawText(m, getWidth() - 10f * d - markPaint.measureText(m) - copyZoneV435(), lastBaseline, markPaint);
            }
            if (copyModeV435) {   // [FIX-HINT-COPY-V435] кнопка «КОПИЯ» в правой зоне
                float cz = copyZoneV435();
                float x0 = getWidth() - cz + 3f * d, x1 = getWidth() - 4f * d, y0 = 4f * d, y1 = getHeight() - 4f * d;
                markPaint.setColor(accent);
                markPaint.setStyle(android.graphics.Paint.Style.STROKE);
                markPaint.setStrokeWidth(Math.max(2f, 1.2f * d));
                canvas.drawRoundRect(x0, y0, x1, y1, 6f * d, 6f * d, markPaint);
                markPaint.setStyle(android.graphics.Paint.Style.FILL);
                String lbl = copiedV435 ? "ГОТОВО" : "КОПИЯ";
                android.graphics.Paint.FontMetrics mf = markPaint.getFontMetrics();
                canvas.drawText(lbl, (x0 + x1) / 2f - markPaint.measureText(lbl) / 2f, (y0 + y1) / 2f - (mf.ascent + mf.descent) / 2f, markPaint);
            }
        }

        private void goPageV429(int np) {
            np = Math.max(0, Math.min(pages.size() - 1, np));
            if (np != page) {
                page = np;
                setAlpha(0.35f);
                animate().alpha(1f).setDuration(160L).start();
                invalidate();
            }
            if (onInteract != null) onInteract.run();
        }

        @Override public boolean onTouchEvent(android.view.MotionEvent e) {
            int act = e.getActionMasked();
            if (act == android.view.MotionEvent.ACTION_DOWN) {
                downX = e.getX();
                return true;
            }
            if (act == android.view.MotionEvent.ACTION_UP) {
                float dx = e.getX() - downX;
                if (copyModeV435 && Math.abs(dx) <= 24f * d && e.getX() >= getWidth() - copyZoneV435()) {
                    // [FIX-HINT-COPY-V435] касание кнопки «КОПИЯ»: текст в буфер обмена, подсказка остаётся на экране
                    try {
                        android.content.ClipboardManager cm = (android.content.ClipboardManager)
                                getContext().getSystemService(android.content.Context.CLIPBOARD_SERVICE);
                        if (cm != null) {
                            cm.setPrimaryClip(android.content.ClipData.newPlainText("JennyPlayer", text));
                            copiedV435 = true;
                        }
                    } catch (Throwable ignored) {}
                    invalidate();
                    if (onInteract != null) onInteract.run();
                    return true;
                }
                if (Math.abs(dx) > 24f * d) {
                    // свайп влево — следующая страница, вправо — предыдущая
                    if (pages.size() > 1) goPageV429(page + (dx < 0 ? 1 : -1));
                } else if (pages.size() > 1 && page < pages.size() - 1) {
                    goPageV429(page + 1);          // тап: дальше; на последней странице тап закрывает
                } else if (onClose != null) {
                    onClose.run();
                }
                return true;
            }
            return true;
        }
    }
    // === END [FIX-TOP-HINT-PAGES-V429] ===

    private void hideTopHintV423() {
        try {
            if (topHintPagesV429 != null && topHintPagesV429.getVisibility() == View.VISIBLE) {   // [FIX-TOP-HINT-PAGES-V429]
                topHintPagesV429.removeCallbacks(hideTopHintRunnableV423);
                topHintPagesV429.animate().cancel();
                topHintPagesV429.animate().alpha(0f).setDuration(220L)
                        .withEndAction(() -> topHintPagesV429.setVisibility(View.INVISIBLE)).start();
            }
        } catch (Throwable ignored) {}
        try {
            if (topHintTextV423 == null || topHintTextV423.getVisibility() != View.VISIBLE) return;
            topHintTextV423.removeCallbacks(hideTopHintRunnableV423);
            topHintTextV423.animate().cancel();
            topHintTextV423.animate().alpha(0f).translationY(-dpV423(8)).setDuration(220L)
                    .withEndAction(() -> topHintTextV423.setVisibility(View.GONE)).start();
        } catch (Throwable ignored) {}
    }

    // Значок мини-бара: 0 — назад (треугольник), 1 — домой (круг), 2 — список окон (квадрат с числом открытых).
    private static class NavIconViewV423 extends View {
        private final int type;
        private final android.graphics.Paint paint = new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
        private final android.graphics.Path path = new android.graphics.Path();
        private final android.graphics.RectF rect = new android.graphics.RectF();
        private int count = 0;
        private boolean down = false;

        NavIconViewV423(android.content.Context c, int type) {
            super(c);
            this.type = type;
            setClickable(true);
        }

        void setCount(int n) {
            if (n != count) {
                count = n;
                invalidate();
            }
        }

        @Override
        public boolean onTouchEvent(android.view.MotionEvent e) {
            int a = e.getActionMasked();
            if (a == android.view.MotionEvent.ACTION_DOWN) {
                down = true;
                invalidate();
            } else if (a == android.view.MotionEvent.ACTION_UP || a == android.view.MotionEvent.ACTION_CANCEL) {
                down = false;
                invalidate();
            }
            return super.onTouchEvent(e);
        }

        @Override
        protected void onDraw(android.graphics.Canvas c) {
            super.onDraw(c);
            float d = getResources().getDisplayMetrics().density;
            float cx = getWidth() / 2f;
            float cy = getHeight() / 2f;
            float r = Math.min(getHeight() * 0.24f, 9f * d);
            if (down) {
                paint.setStyle(android.graphics.Paint.Style.FILL);
                paint.setColor(0x33FFFFFF);
                c.drawCircle(cx, cy, Math.min(getHeight() * 0.46f, 20f * d), paint);
            }
            boolean lit = (type == 2 && count > 0);
            paint.setStyle(android.graphics.Paint.Style.STROKE);
            paint.setStrokeWidth(1.8f * d);
            paint.setStrokeJoin(android.graphics.Paint.Join.ROUND);
            paint.setStrokeCap(android.graphics.Paint.Cap.ROUND);
            paint.setColor(lit ? 0xFFD2A8FF : 0xFFC9D1D9);
            if (type == 0) {
                path.reset();
                path.moveTo(cx + r * 0.75f, cy - r);
                path.lineTo(cx - r * 0.85f, cy);
                path.lineTo(cx + r * 0.75f, cy + r);
                path.close();
                c.drawPath(path, paint);
            } else if (type == 1) {
                c.drawCircle(cx, cy, r, paint);
            } else {
                rect.set(cx - r, cy - r, cx + r, cy + r);
                c.drawRoundRect(rect, r * 0.3f, r * 0.3f, paint);
                if (count > 0) {
                    paint.setStyle(android.graphics.Paint.Style.FILL);
                    paint.setTextAlign(android.graphics.Paint.Align.CENTER);
                    paint.setTextSize(r * 1.25f);
                    paint.setFakeBoldText(true);
                    c.drawText(String.valueOf(Math.min(99, count)), cx, cy - (paint.descent() + paint.ascent()) / 2f, paint);
                }
            }
        }
    }
    // === END [FIX-SYSTEM-ZONES-V423] ===

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        // [FIX-APP-ONSCREEN-V1] странице плеера: окно получило / потеряло фокус (шторка, диалог, другое окно сверху)
        evalJs("if(window.jnvAppStateV1) window.jnvAppStateV1('" + (hasFocus ? "focus" : "blur") + "');");
        if (hasFocus && isDesktopOverlayActiveV132) {
            if (android.os.SystemClock.uptimeMillis() < overlayGrantProtectionUntilMsV153) {
                moveTaskToBack(true);
                return;
            }
            if (isDesktopOverlayActiveV132 && android.os.SystemClock.uptimeMillis() < overlayGrantProtectionUntilMsV153) {
            moveTaskToBack(true);
            return;
        }
        restoreWebViewToActivityV135(false);
        }
        if (hasFocus) {
            applyVideoSystemUiLockV132();
        }
    }

    @Override
    public void onBackPressed() {
        if (isVideoLockedV132) {
            evalJs("if(window.showVideoFeedbackV130) window.showVideoFeedbackV130('🔒 Управление заблокировано');");
            applyVideoSystemUiLockV132();
            return;
        }
        if (isVideoFullscreenV132) {
            evalJs("if(window.toggleVideoNativeFullscreenV132) window.toggleVideoNativeFullscreenV132();");
            return;
        }
        // [FIX-SPACES-TOP-NAV] Если вместо плеера на весь экран открылся посторонний сайт, кнопка «Назад»
        // возвращает в плеер, а не закрывает приложение.
        try {
            if (webView != null) {
                String curUrl = webView.getUrl();
                Uri curUri = (curUrl != null) ? Uri.parse(curUrl) : null;
                String curHost = (curUri != null) ? curUri.getHost() : null;
                boolean isHttp = curUrl != null && (curUrl.startsWith("http://") || curUrl.startsWith("https://"));
                if (isHttp && curHost != null && !"127.0.0.1".equals(curHost) && !"localhost".equalsIgnoreCase(curHost)) {
                    if (webView.canGoBack()) {
                        webView.goBack();
                    } else {
                        webView.loadUrl("http://127.0.0.1:8080");
                    }
                    return;
                }
            }
        } catch (Exception ignored) {}
        // [FIX-NAV-BACK-HOME-V1] «назад» Android = «назад» нижней панели плеера: из видео — в главное окно с плавающим
        // плеером, когда закрывать нечего — на рабочий стол (страница сама зовёт AndroidBridge.goDesktopV1).
        // Если страница не ответила (ещё не загружена) — как раньше.
        if (webView != null) {
            try {
                webView.evaluateJavascript("(function(){try{return !!(window.jnvSysBackV1&&window.jnvSysBackV1());}catch(e){return false;}})()", v -> {
                    if (!"true".equals(v)) { try { MainActivity.super.onBackPressed(); } catch (Throwable ignored) {} }
                });
                return;
            } catch (Throwable ignored) {}
        }
        super.onBackPressed();
    }

    
    private void enterDesktopOverlayInternalV133() {
        runOnUiThread(() -> {
            try {
                if (isVideoAudioOnlyModeV220) {
                    return;
                }
                if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M && !Settings.canDrawOverlays(MainActivity.this)) {
                    return;
                }
                if (isDesktopOverlayActiveV132 || webView == null) return;
                wmV132 = (android.view.WindowManager) getApplicationContext().getSystemService(WINDOW_SERVICE);
                android.util.DisplayMetrics dm = getResources().getDisplayMetrics();
                final float density = dm.density;
                final int screenW = Math.max(720, dm.widthPixels);
                final int screenH = Math.max(1280, dm.heightPixels);
                final int minWinW = Math.round(190 * density);
                final int maxWinW = Math.round(Math.max(screenW, screenH) * 1.45f);

                float aspect = (videoAspectRatioV220 > 0.35f && videoAspectRatioV220 < 3.6f) ? videoAspectRatioV220 : (16.0f / 9.0f);
                int wPx = (savedOverlayW >= minWinW) ? Math.min(maxWinW, savedOverlayW) : Math.round(300 * density);
                int hPx = Math.max(Math.round(105 * density), Math.round(wPx / aspect));
                savedOverlayW = wPx;
                savedOverlayH = hPx;

                int type = (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
                        ? android.view.WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                        : android.view.WindowManager.LayoutParams.TYPE_PHONE;

                overlayParamsV132 = new android.view.WindowManager.LayoutParams(
                        wPx, hPx, type,
                        android.view.WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                                | android.view.WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                                | android.view.WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
                        android.graphics.PixelFormat.TRANSLUCENT
                );
                overlayParamsV132.gravity = android.view.Gravity.TOP | android.view.Gravity.START;
                overlayParamsV132.x = savedOverlayX;
                overlayParamsV132.y = savedOverlayY;

                if (webView.getParent() instanceof android.view.ViewGroup) {
                    ((android.view.ViewGroup) webView.getParent()).removeView(webView);
                }
                webView.setPivotX(0f);
                webView.setPivotY(0f);
                webView.setScaleX(1.0f);
                webView.setScaleY(1.0f);

                overlayContainerV132 = new android.widget.FrameLayout(getApplicationContext()) {
                    private float downRawX = 0f, downRawY = 0f;
                    private int startWinX = 0, startWinY = 0;
                    private boolean isDragging = false;
                    private boolean isPinching = false;
                    private float initSpan = 1f, initFocusX = 0f, initFocusY = 0f;
                    private int pinchStartW = wPx, pinchStartH = hPx, pinchStartX = 0, pinchStartY = 0;
                    private int virtualW = wPx, virtualH = hPx;
                    private long lastLayoutUpdateMs = 0L;

                    private float getRawXSafe(android.view.MotionEvent ev, int idx) {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                            return ev.getRawX(idx);
                        }
                        return (ev.getRawX() - ev.getX()) + ev.getX(idx);
                    }

                    private float getRawYSafe(android.view.MotionEvent ev, int idx) {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                            return ev.getRawY(idx);
                        }
                        return (ev.getRawY() - ev.getY()) + ev.getY(idx);
                    }

                    private void cancelWebViewTouch(android.view.MotionEvent ev) {
                        android.view.MotionEvent cancelEv = android.view.MotionEvent.obtain(ev);
                        cancelEv.setAction(android.view.MotionEvent.ACTION_CANCEL);
                        super.dispatchTouchEvent(cancelEv);
                        cancelEv.recycle();
                    }

                    private void applyVirtualSizeAndPos(int targetW, int targetH, int targetX, int targetY, boolean forceSync) {
                        float curAspect = (videoAspectRatioV220 > 0.35f && videoAspectRatioV220 < 3.6f) ? videoAspectRatioV220 : (16.0f / 9.0f);
                        virtualW = Math.max(minWinW, Math.min(maxWinW, targetW));
                        virtualH = Math.max(Math.round(96 * density), Math.round(virtualW / curAspect));

                        // Держим WebView строго 1:1 с окном overlayContainerV132 (scaleX=1.0, scaleY=1.0),
                        // чтобы кнопки управления и крестик ✕ ВСЕГДА находились строго по краям самого окна
                        // без обрезания и без чёрных полос сверху и снизу!
                        if (webView != null) {
                            webView.setPivotX(0f);
                            webView.setPivotY(0f);
                            webView.setScaleX(1.0f);
                            webView.setScaleY(1.0f);
                        }

                        // Оставляем хотя бы 72px окна в пределах экрана, чтобы окно всегда можно было ухватить пальцем и передвинуть
                        int minVisiblePx = Math.round(72 * density);
                        int clampedX = Math.max(minVisiblePx - virtualW, Math.min(screenW - minVisiblePx, targetX));
                        int clampedY = Math.max(0, Math.min(screenH - minVisiblePx, targetY));

                        overlayParamsV132.x = clampedX;
                        overlayParamsV132.y = clampedY;
                        savedOverlayX = clampedX;
                        savedOverlayY = clampedY;

                        long now = android.os.SystemClock.uptimeMillis();
                        boolean sizeChanged = (Math.abs(virtualW - overlayParamsV132.width) >= 2) || (Math.abs(virtualH - overlayParamsV132.height) >= 2);
                        if (forceSync || !sizeChanged || (now - lastLayoutUpdateMs >= 16L)) {
                            overlayParamsV132.width = virtualW;
                            overlayParamsV132.height = virtualH;
                            savedOverlayW = virtualW;
                            savedOverlayH = virtualH;
                            if (sizeChanged) lastLayoutUpdateMs = now;
                            try {
                                wmV132.updateViewLayout(overlayContainerV132, overlayParamsV132);
                            } catch (Exception ignored) {}
                        }
                    }

                    @Override
                    public boolean dispatchTouchEvent(android.view.MotionEvent ev) {
                        if (!isDesktopOverlayActiveV132 || wmV132 == null || overlayParamsV132 == null) {
                            return super.dispatchTouchEvent(ev);
                        }
                        int action = ev.getActionMasked();

                        if (action == android.view.MotionEvent.ACTION_DOWN) {
                            downRawX = getRawXSafe(ev, 0);
                            downRawY = getRawYSafe(ev, 0);
                            startWinX = overlayParamsV132.x;
                            startWinY = overlayParamsV132.y;
                            virtualW = Math.max(minWinW, overlayParamsV132.width);
                            virtualH = Math.max(Math.round(96 * density), overlayParamsV132.height);
                            isDragging = false;
                            isPinching = false;
                            return super.dispatchTouchEvent(ev);
                        }

                        if (action == android.view.MotionEvent.ACTION_POINTER_DOWN && ev.getPointerCount() >= 2) {
                            if (!isPinching) {
                                cancelWebViewTouch(ev);
                            }
                            isPinching = true;
                            isDragging = false;
                            float rx0 = getRawXSafe(ev, 0);
                            float ry0 = getRawYSafe(ev, 0);
                            float rx1 = getRawXSafe(ev, 1);
                            float ry1 = getRawYSafe(ev, 1);
                            initSpan = (float) Math.max(12.0, Math.hypot(rx1 - rx0, ry1 - ry0));
                            initFocusX = (rx0 + rx1) * 0.5f;
                            initFocusY = (ry0 + ry1) * 0.5f;
                            float curAspect = (videoAspectRatioV220 > 0.35f && videoAspectRatioV220 < 3.6f) ? videoAspectRatioV220 : (16.0f / 9.0f);
                            pinchStartW = Math.max(minWinW, overlayParamsV132.width);
                            pinchStartH = Math.max(Math.round(96 * density), Math.round(pinchStartW / curAspect));
                            pinchStartX = overlayParamsV132.x;
                            pinchStartY = overlayParamsV132.y;
                            return true;
                        }

                        if (action == android.view.MotionEvent.ACTION_MOVE) {
                            if (isPinching && ev.getPointerCount() >= 2) {
                                float rx0 = getRawXSafe(ev, 0);
                                float ry0 = getRawYSafe(ev, 0);
                                float rx1 = getRawXSafe(ev, 1);
                                float ry1 = getRawYSafe(ev, 1);
                                float curSpan = (float) Math.max(12.0, Math.hypot(rx1 - rx0, ry1 - ry0));
                                float curFocusX = (rx0 + rx1) * 0.5f;
                                float curFocusY = (ry0 + ry1) * 0.5f;
                                float scale = curSpan / initSpan;

                                float curAspect = (videoAspectRatioV220 > 0.35f && videoAspectRatioV220 < 3.6f) ? videoAspectRatioV220 : (16.0f / 9.0f);
                                int newW = Math.max(minWinW, Math.min(maxWinW, Math.round(pinchStartW * scale)));
                                int newH = Math.max(Math.round(96 * density), Math.round(newW / curAspect));
                                float actualScale = (float) newW / Math.max(1, pinchStartW);

                                int newX = Math.round(curFocusX - (initFocusX - pinchStartX) * actualScale);
                                int newY = Math.round(curFocusY - (initFocusY - pinchStartY) * actualScale);
                                applyVirtualSizeAndPos(newW, newH, newX, newY, false);
                                return true;
                            } else if (!isPinching && ev.getPointerCount() == 1) {
                                float dx = getRawXSafe(ev, 0) - downRawX;
                                float dy = getRawYSafe(ev, 0) - downRawY;
                                if (!isDragging && Math.hypot(dx, dy) > 8.0) {
                                    isDragging = true;
                                    cancelWebViewTouch(ev);
                                }
                                if (isDragging) {
                                    int targetX = Math.round(startWinX + dx);
                                    int targetY = Math.round(startWinY + dy);
                                    applyVirtualSizeAndPos(overlayParamsV132.width, overlayParamsV132.height, targetX, targetY, true);
                                    return true;
                                }
                            }
                            return super.dispatchTouchEvent(ev);
                        }

                        if (action == android.view.MotionEvent.ACTION_POINTER_UP) {
                            if (ev.getPointerCount() <= 2) {
                                int remIdx = (ev.getActionIndex() == 0) ? 1 : 0;
                                downRawX = getRawXSafe(ev, remIdx);
                                downRawY = getRawYSafe(ev, remIdx);
                                startWinX = overlayParamsV132.x;
                                startWinY = overlayParamsV132.y;
                                applyVirtualSizeAndPos(virtualW, virtualH, startWinX, startWinY, true);
                                isPinching = false;
                                isDragging = true;
                            }
                            return true;
                        }

                        if (action == android.view.MotionEvent.ACTION_UP || action == android.view.MotionEvent.ACTION_CANCEL) {
                            if (isDragging || isPinching) {
                                applyVirtualSizeAndPos(virtualW, virtualH, overlayParamsV132.x, overlayParamsV132.y, true);
                                isDragging = false;
                                isPinching = false;
                                return true;
                            }
                        }
                        return super.dispatchTouchEvent(ev);
                    }
                };

                overlayContainerV132.setBackgroundColor(0xFF000000);
                overlayContainerV132.addView(webView, new android.widget.FrameLayout.LayoutParams(
                        android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                        android.view.ViewGroup.LayoutParams.MATCH_PARENT
                ));
                wmV132.addView(overlayContainerV132, overlayParamsV132);
                isDesktopOverlayActiveV132 = true;
                evalJs("if(window.onDesktopOverlayStateChangedV133) window.onDesktopOverlayStateChangedV133(true);");
            } catch (Exception e) {
                e.printStackTrace();
                restoreWebViewToActivityV135(false);
            }
        });
    }

    private void stopBringBackLoopV155() {
        if (bringBackRunnableV155 != null) {
            permWatchHandlerV147.removeCallbacks(bringBackRunnableV155);
            bringBackRunnableV155 = null;
        }
    }

    private void stopOverlayPermWatcherV147() {
        stopBringBackLoopV155();
        if (permWatchRunnableV147 != null) {
            permWatchHandlerV147.removeCallbacks(permWatchRunnableV147);
            permWatchRunnableV147 = null;
        }
    }

    private void bringMainActivityToFrontV149() {
        if (subSettingsLaunchedV154 || !waitingForPermScreenV148) {
            stopBringBackLoopV155();
            return;
        }
        try {
            android.app.ActivityManager am = (android.app.ActivityManager) getSystemService(android.content.Context.ACTIVITY_SERVICE);
            if (am != null) {
                am.moveTaskToFront(getTaskId(), android.app.ActivityManager.MOVE_TASK_WITH_HOME);
            }
        } catch (Exception ignored) {}
        try {
            Intent i = new Intent(getApplicationContext(), MainActivity.class);
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_REORDER_TO_FRONT | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            android.app.PendingIntent pi = android.app.PendingIntent.getActivity(
                getApplicationContext(), 149, i,
                android.app.PendingIntent.FLAG_UPDATE_CURRENT | android.app.PendingIntent.FLAG_IMMUTABLE
            );
            if (Build.VERSION.SDK_INT >= 34) {
                android.app.ActivityOptions opts = android.app.ActivityOptions.makeBasic();
                try {
                    android.app.ActivityOptions.class
                        .getMethod("setPendingIntentBackgroundActivityStartMode", int.class)
                        .invoke(opts, 1);
                } catch (Throwable ignored) {}
                pi.send(getApplicationContext(), 0, null, null, null, null, opts.toBundle());
            } else {
                pi.send();
            }
        } catch (Exception ignored) {}
        try {
            Intent i2 = new Intent(getApplicationContext(), MainActivity.class);
            i2.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_REORDER_TO_FRONT | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            getApplicationContext().startActivity(i2);
        } catch (Exception ignored) {}
    }

    
    private void ensurePermanentForegroundServiceV212() {
        try {
            Intent svc = new Intent(MainActivity.this, PlaybackService.class);
            svc.setAction(PlaybackService.ACTION_UPDATE);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                startForegroundService(svc);
            } else {
                startService(svc);
            }
        } catch (Throwable ignored) {}
    }

    private boolean isIgnoringBatteryOptimizationsInternalV212() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            try {
                android.os.PowerManager pm = (android.os.PowerManager) getSystemService(POWER_SERVICE);
                if (pm != null) {
                    return pm.isIgnoringBatteryOptimizations(getPackageName());
                }
            } catch (Throwable ignored) {}
        }
        return true;
    }

    private boolean hasStoragePermissionInternalV165() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            return Environment.isExternalStorageManager();
        }
        return ContextCompat.checkSelfPermission(this, Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED;
    }

    private boolean hasNotificationPermissionInternalV165() {
        if (Build.VERSION.SDK_INT >= 33) {
            if (ContextCompat.checkSelfPermission(this, "android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
                return false;
            }
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            try {
                android.app.NotificationManager nm = (android.app.NotificationManager) getSystemService(android.content.Context.NOTIFICATION_SERVICE);
                if (nm != null) {
                    return nm.areNotificationsEnabled();
                }
            } catch (Exception ignored) {}
        }
        return true;
    }

    private void stopStorageGrantRadarV165() {
        if (storageWatchRunnableV165 != null) {
            permWatchHandlerV147.removeCallbacks(storageWatchRunnableV165);
            storageWatchRunnableV165 = null;
        }
    }

    private void startStorageGrantRadarV165() {
        stopStorageGrantRadarV165();
        storageWatchTicksV165 = 0;
        storageWatchRunnableV165 = new Runnable() {
            @Override
            public void run() {
                storageWatchTicksV165++;
                if (hasStoragePermissionInternalV165()) {
                    stopStorageGrantRadarV165();
                    isOpeningSettingsV146 = false;
                    try {
                        finishActivity(REQ_PERM_STORAGE);
                    } catch (Exception ignored) {}
                    evalJs("if(window.onOnboardingPermUpdatedV165) window.onOnboardingPermUpdatedV165('storage', true); if(window.fetchData) window.fetchData();");
                    return;
                }
                if (storageWatchTicksV165 < 500) {
                    permWatchHandlerV147.postDelayed(this, 140);
                } else {
                    isOpeningSettingsV146 = false;
                }
            }
        };
        permWatchHandlerV147.postDelayed(storageWatchRunnableV165, 140);
    }

    private void stopNotifGrantRadarV165() {
        if (notifWatchRunnableV165 != null) {
            permWatchHandlerV147.removeCallbacks(notifWatchRunnableV165);
            notifWatchRunnableV165 = null;
        }
    }

    private void startNotifGrantRadarV165() {
        stopNotifGrantRadarV165();
        notifWatchTicksV165 = 0;
        notifWatchRunnableV165 = new Runnable() {
            @Override
            public void run() {
                notifWatchTicksV165++;
                if (hasNotificationPermissionInternalV165()) {
                    stopNotifGrantRadarV165();
                    isOpeningSettingsV146 = false;
                    try {
                        finishActivity(REQ_PERM_NOTIF);
                    } catch (Exception ignored) {}
                    evalJs("if(window.onOnboardingPermUpdatedV165) window.onOnboardingPermUpdatedV165('notif', true);");
                    return;
                }
                if (notifWatchTicksV165 < 400) {
                    permWatchHandlerV147.postDelayed(this, 150);
                } else {
                    isOpeningSettingsV146 = false;
                }
            }
        };
        permWatchHandlerV147.postDelayed(notifWatchRunnableV165, 150);
    }

    private void startOverlayGrantRadarV149() {
        stopOverlayPermWatcherV147();
        permWatchTicksV147 = 0;
        permWatchRunnableV147 = new Runnable() {
            @Override
            public void run() {
                permWatchTicksV147++;
                boolean granted = (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) || Settings.canDrawOverlays(MainActivity.this);
                if (granted) {
                    stopOverlayPermWatcherV147();
                    isOpeningSettingsV146 = false;
                    waitingForPermScreenV148 = false;
                    permFlowLockUntilMsV152 = 0L;

                    boolean shouldGoToDesktopOverlay = pendingOverlayAfterGrantV147 && isVideoActiveV132 && !isVideoAudioOnlyModeV220;
                    pendingOverlayAfterGrantV147 = false;

                    try {
                        finishActivity(REQ_OVERLAY_PERM);
                    } catch (Exception ignored) {}

                    if (shouldGoToDesktopOverlay) {
                        // Защищаем созданный оверлей на 3 секунды, пока закрывается окно SubSettings
                        overlayGrantProtectionUntilMsV153 = android.os.SystemClock.uptimeMillis() + 3000L;
                        enterDesktopOverlayInternalV133();
                        evalJs("if(window.ensureVideoPlayingInOverlayV147) window.ensureVideoPlayingInOverlayV147();");
                        try {
                            moveTaskToBack(true);
                        } catch (Exception ignored) {}
                        try {
                            Intent home = new Intent(Intent.ACTION_MAIN);
                            home.addCategory(Intent.CATEGORY_HOME);
                            home.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                            startActivity(home);
                        } catch (Exception ignored) {}
                    } else {
                        // Запрос был открыт сразу при старте видео или со стартового гида — закрываем SubSettings и уведомляем UI!
                        evalJs("if(window.onReturnedFromPermissionScreenV146) window.onReturnedFromPermissionScreenV146(true); if(window.onOnboardingPermUpdatedV165) window.onOnboardingPermUpdatedV165('overlay', true);");
                    }
                    return;
                }
                if (permWatchTicksV147 < 500) {
                    permWatchHandlerV147.postDelayed(this, 120);
                } else {
                    isOpeningSettingsV146 = false;
                    waitingForPermScreenV148 = false;
                }
            }
        };
        permWatchHandlerV147.postDelayed(permWatchRunnableV147, 140);
    }

    private Intent attachAutoScrollAndSelfCloseFlagsV151(Intent intent, String pkg) {
        intent.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS);
        int appUid = getApplicationInfo().uid;

        Bundle showArgs = new Bundle();
        showArgs.putString("package", pkg);
        showArgs.putInt("uid", appUid);
        showArgs.putString(":settings:show_fragment_title", "Поверх других приложений");
        showArgs.putInt(":android:show_fragment_title", -1);
        showArgs.putString(":settings:fragment_args_key", pkg);
        Intent innerIntent = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + pkg));
        showArgs.putParcelable("intent", innerIntent);

        intent.putExtra(":settings:show_fragment", "com.android.settings.applications.appinfo.DrawOverlayDetails");
        intent.putExtra(":settings:show_fragment_args", showArgs);
        intent.putExtra(":settings:show_fragment_title", "Поверх других приложений");
        intent.putExtra(":android:show_fragment_title", -1);
        intent.putExtra(":settings:fragment_args_key", pkg);
        intent.putExtra("package", pkg);
        intent.putExtra("uid", appUid);
        return intent;
    }

    private void openMiuiOrSystemOverlayWindowV148() {
        try {
            String pkg = getPackageName();
            Uri pkgUri = Uri.parse("package:" + pkg);
            boolean launched = false;

            // Шаг 1 (Проверено через Shizuku): Прямой запуск одиночного тумблера DrawOverlayDetails через SubSettings
            // ВАЖНО: запускается строго через startActivityForResult БЕЗ FLAG_ACTIVITY_NEW_TASK, чтобы SubSettings видел callingPackage!
            try {
                Intent subDirect = new Intent(Intent.ACTION_MAIN);
                subDirect.setClassName("com.android.settings", "com.android.settings.SubSettings");
                subDirect.setData(pkgUri);
                attachAutoScrollAndSelfCloseFlagsV151(subDirect, pkg);
                startActivityForResult(subDirect, REQ_OVERLAY_PERM);
                launched = true;
            } catch (Exception ignored) {}

            // Шаг 2: Фоллбэк на стандартный список, если SubSettings недоступен
            if (!launched && android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M) {
                try {
                    Intent stdList = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, pkgUri);
                    attachAutoScrollAndSelfCloseFlagsV151(stdList, pkg);
                    startActivityForResult(stdList, REQ_OVERLAY_PERM);
                } catch (Exception ignored) {}
            }
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

    private void launchOverlayPermissionWithAutoWatchV147(final boolean fromHomeButton) {
        runOnUiThread(() -> {
            try {
                long now = android.os.SystemClock.uptimeMillis();
                if (now < permFlowLockUntilMsV152) {
                    return;
                }
                permFlowLockUntilMsV152 = now + 5000L;
                isOpeningSettingsV146 = true;
                pendingOverlayAfterGrantV147 = fromHomeButton;
                subSettingsLaunchedV154 = false;
                evalJs("if(window.saveLiveWorkspaceSnapshotV146) window.saveLiveWorkspaceSnapshotV146(true);");

                try {
                    android.view.Window win = getWindow();
                    if (win != null) {
                        win.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                        win.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
                    }
                } catch (Exception ignored) {}

                android.widget.Toast.makeText(
                    getApplicationContext(),
                    "🔓 Включи тумблер «Поверх других приложений»",
                    android.widget.Toast.LENGTH_SHORT
                ).show();

                if (fromHomeButton) {
                    waitingForPermScreenV148 = true;
                    stopBringBackLoopV155();
                    bringBackTicksV155 = 0;
                    bringBackRunnableV155 = new Runnable() {
                        @Override
                        public void run() {
                            if (!waitingForPermScreenV148 || subSettingsLaunchedV154 || Settings.canDrawOverlays(MainActivity.this)) {
                                stopBringBackLoopV155();
                                return;
                            }
                            bringBackTicksV155++;
                            bringMainActivityToFrontV149();
                            if (bringBackTicksV155 < 28 && waitingForPermScreenV148 && !subSettingsLaunchedV154) {
                                permWatchHandlerV147.postDelayed(this, 180);
                            }
                        }
                    };
                    permWatchHandlerV147.postDelayed(bringBackRunnableV155, 180);
                } else {
                    waitingForPermScreenV148 = false;
                    subSettingsLaunchedV154 = true;
                    startOverlayGrantRadarV149();
                    openMiuiOrSystemOverlayWindowV148();
                }
            } catch (Exception e) {
                isOpeningSettingsV146 = false;
                pendingOverlayAfterGrantV147 = false;
                waitingForPermScreenV148 = false;
                subSettingsLaunchedV154 = false;
                permFlowLockUntilMsV152 = 0L;
                e.printStackTrace();
            }
        });
    }

    // [FIX-VIDEO-NATIVE-PIP-V1] 20.12.2026, пользователь: «если выйти на рабочий стол — такое же окно перекочёвывает
    // туда и одновременно скрыто/не играет в плеере». Если родное видео свёрнуто в мини-окно, при выходе на рабочий
    // стол приложение уходит в системное окно «картинка в картинке» (вид системный — пользователь согласился).
    // Страница в это время показывает только видео (window.jnvPipChangedV1). Закрыли окно крестиком — видео на паузу.
    private static volatile boolean jnvPipWantV1 = false;
    private static volatile int jnvPipWV1 = 16, jnvPipHV1 = 9;
    private boolean jnvInPipV1 = false;
    private long jnvPipExitMsV1 = 0L;

    @android.annotation.TargetApi(26)
    private android.app.PictureInPictureParams buildJnvPipParamsV1() {
        int w = Math.max(1, jnvPipWV1), h = Math.max(1, jnvPipHV1);
        // система принимает пропорции только от 1:2.39 до 2.39:1
        double r = (double) w / h;
        if (r > 2.39) { w = 239; h = 100; } else if (r < 1 / 2.39) { w = 100; h = 239; }
        android.app.PictureInPictureParams.Builder b = new android.app.PictureInPictureParams.Builder()
                .setAspectRatio(new android.util.Rational(w, h));
        if (android.os.Build.VERSION.SDK_INT >= 31) {
            b.setAutoEnterEnabled(jnvPipWantV1);
            b.setSeamlessResizeEnabled(true);
        }
        return b.build();
    }

    @android.annotation.TargetApi(26)
    private boolean tryEnterJnvPipV1() {
        if (!jnvPipWantV1 || android.os.Build.VERSION.SDK_INT < 26 || jnvInPipV1) return false;
        try {
            if (!getPackageManager().hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE)) return false;
            return enterPictureInPictureMode(buildJnvPipParamsV1());
        } catch (Throwable t) {
            return false;
        }
    }

    @Override
    public void onPictureInPictureModeChanged(boolean isInPip, android.content.res.Configuration newConfig) {
        super.onPictureInPictureModeChanged(isInPip, newConfig);
        jnvInPipV1 = isInPip;
        if (!isInPip) jnvPipExitMsV1 = android.os.SystemClock.uptimeMillis();
        evalJs("if(window.jnvPipChangedV1) window.jnvPipChangedV1(" + isInPip + ");");
    }

    @Override
    protected void onUserLeaveHint() {
        super.onUserLeaveHint();
        PlaybackService.setAppInForegroundStatic(false);
        if (tryEnterJnvPipV1()) return; // [FIX-VIDEO-NATIVE-PIP-V1]
        if (isOpeningSettingsV146 || waitingForPermScreenV148 || android.os.SystemClock.uptimeMillis() < permFlowLockUntilMsV152) {
            return;
        }
        if (isVideoActiveV132 && !isVideoAudioOnlyModeV220 && !isDesktopOverlayActiveV132) {
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M && !Settings.canDrawOverlays(MainActivity.this)) {
                launchOverlayPermissionWithAutoWatchV147(true);
            } else {
                enterDesktopOverlayInternalV133();
                evalJs("if(window.ensureVideoPlayingInOverlayV147) window.ensureVideoPlayingInOverlayV147();");
            }
        }
    }

    
    private void restoreWebViewToActivityV135(final boolean bringToFront) {
        runOnUiThread(() -> {
            try {
                boolean wasOverlay = isDesktopOverlayActiveV132;
                isDesktopOverlayActiveV132 = false;
                if (!wasOverlay && overlayContainerV132 == null) {
                    if (webView != null) {
                        webView.onResume();
                        webView.resumeTimers();
                    }
                    return;
                }
                if (overlayContainerV132 != null) {
                    overlayContainerV132.removeAllViews();
                    if (wmV132 != null) {
                        try {
                            wmV132.removeViewImmediate(overlayContainerV132);
                        } catch (Exception e1) {
                            try { wmV132.removeView(overlayContainerV132); } catch (Exception ignored) {}
                        }
                    }
                    overlayContainerV132 = null;
                }
                if (webView != null) {
                    webView.setScaleX(1.0f);
                    webView.setScaleY(1.0f);
                    android.view.ViewGroup contentGroup = findViewById(android.R.id.content);
                    android.view.ViewParent parent = webView.getParent();
                    if (parent != contentGroup) {
                        if (parent instanceof android.view.ViewGroup) {
                            ((android.view.ViewGroup) parent).removeView(webView);
                        }
                        setContentView(webView);
                    }
                    webView.onResume();
                    webView.resumeTimers();
                    webView.requestLayout();
                    webView.invalidate();
                }
                applyVideoSystemUiLockV132();
                if (bringToFront) {
                    Intent i = new Intent(MainActivity.this, MainActivity.class);
                    i.addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT | Intent.FLAG_ACTIVITY_SINGLE_TOP);
                    startActivity(i);
                }
                if (wasOverlay) {
                    evalJs("if(window.onDesktopOverlayStateChangedV133) window.onDesktopOverlayStateChangedV133(false);");
                }
            } catch (Exception e) {
                e.printStackTrace();
            }
        });
    }

    public static void evalJs(final String script) {
        if (instance != null && instance.webView != null) {
            instance.webView.post(() -> instance.webView.evaluateJavascript(script, null));
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // [FIX-WEBVIEW-DEBUG] Включает отладку WebView через chrome://inspect
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.KITKAT) {
            android.webkit.WebView.setWebContentsDebuggingEnabled(true);
        }
        // V166_120HZ_UNLOCK: Разблокировка 120 Гц для видеодеки
        try {
            if (android.os.Build.VERSION.SDK_INT >= 23) {
                android.view.Display display = getWindowManager().getDefaultDisplay();
                android.view.Display.Mode[] modes = display.getSupportedModes();
                android.view.Display.Mode bestMode = null;
                float maxHz = 60.0f;
                for (android.view.Display.Mode m : modes) {
                    if (m.getRefreshRate() > maxHz) {
                        maxHz = m.getRefreshRate();
                        bestMode = m;
                    }
                }
                android.view.WindowManager.LayoutParams lp = getWindow().getAttributes();
                if (bestMode != null) {
                    lp.preferredDisplayModeId = bestMode.getModeId();
                }
                lp.preferredRefreshRate = 120.0f;
                getWindow().setAttributes(lp);
            }
        } catch (Throwable ignored) {}
        applyAllowedRefreshV1(); // [FIX-REFRESH-ALLOWED-V1]
        instance = this;

        handleIncomingTorrentIntent(getIntent());

        // 1. Сразу регистрируем канал уведомлений при старте!
        // Это мгновенно разблокирует серый тумблер в настройках Android 13-16
        PlaybackService.ensureChannel(this);
        permWatchHandlerV147.postDelayed(() -> ensurePermanentForegroundServiceV212(), 1200);

        // 2. Разрешения запрашиваются дружелюбно со стартового экрана (Onboarding V165),
        // чтобы не пугать пользователя системными окнами до загрузки интерфейса.

        if (webView != null) {
            attachWebViewToThisActivityV1();   // [FIX-WEBVIEW-SELECT-V1]
            if (webView.getParent() instanceof android.view.ViewGroup) {
                ((android.view.ViewGroup) webView.getParent()).removeView(webView);
            }
            webView.setScaleX(1.0f);
                        webView.setScaleY(1.0f);
                        setContentView(webView);
            applyVideoSystemUiLockV132();
            evalJs("if(window.syncAndroidNotification) window.syncAndroidNotification(true);");
            evalJs("if(window.checkAndroidPendingTorrentV114) window.checkAndroidPendingTorrentV114();");
            return;
        }
        // [FIX-WEBVIEW-SELECT-V1] Причина (сообщение пользователя 19.12.2026: «выпадающий список ни один не работает,
        // не первый раз»): страница создавалась на контексте приложения — new WebView(getApplicationContext()).
        // Выпадающий список <select> WebView показывает отдельным всплывающим окном, а ему нужен экран (Activity);
        // с контекстом приложения список молча не открывается (на стенде в обычном браузере всё работало — так
        // было и со списком формата в окне экспорта, сборка #485). Страница одна на всё время работы и переживает
        // пересоздание экрана, поэтому — «переходник» MutableContextWrapper: при открытии экрана ему подставляется
        // этот экран, при закрытии — снова контекст приложения (старые экраны в памяти не держатся).
        // было: webView = new WebView(getApplicationContext()) {
        webView = new WebView(new android.content.MutableContextWrapper(this)) {
            @Override
            public void onWindowVisibilityChanged(int visibility) {
                super.onWindowVisibilityChanged(View.VISIBLE);
            }
        };
        webView.setScaleX(1.0f);
                        webView.setScaleY(1.0f);
                        setContentView(webView);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
        settings.setTextZoom(100);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        webView.clearCache(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        }
        webView.setWebViewClient(new JennyDirectMediaWebViewClientV238());
        webView.setWebChromeClient(new WebChromeClient());

        webView.addJavascriptInterface(new WebAppInterface(), "AndroidBridge");
        applyVideoSystemUiLockV132();
        getWindow().getDecorView().setOnSystemUiVisibilityChangeListener(visibility -> {
            if ((visibility & View.SYSTEM_UI_FLAG_HIDE_NAVIGATION) == 0 || (visibility & View.SYSTEM_UI_FLAG_FULLSCREEN) == 0) {
                if (isVideoLockedV132) {
                    applyVideoSystemUiLockV132();
                } else {
                    if (immersiveRehideRunnableV242 != null) {
                        permWatchHandlerV147.removeCallbacks(immersiveRehideRunnableV242);
                    }
                    immersiveRehideRunnableV242 = () -> applyVideoSystemUiLockV132();
                    permWatchHandlerV147.postDelayed(immersiveRehideRunnableV242, 2800L);
                }
            }
        });

        setupFFmpeg();
        checkPermissionsAndStart();
    }

    public class WebAppInterface {
        // [FIX-NAV-BACK-HOME-V1] «назад», когда закрывать нечего: на рабочий стол телефона. Видео в мини-окне
        // уходит в плавающее окно (PiP), иначе программа просто уходит в фон (музыка играет дальше).
        @JavascriptInterface
        public void goDesktopV1() {
            runOnUiThread(() -> {
                try { if (tryEnterJnvPipV1()) return; } catch (Throwable ignored) {}
                try { moveTaskToBack(true); } catch (Throwable ignored) {}
            });
        }
        // [FIX-VIDEO-NATIVE-PIP-V1] страница сообщает: свёрнуто ли видео в мини-окно и какие у него пропорции
        @android.annotation.TargetApi(26)
        @JavascriptInterface
        public void setNativePipV1(boolean want, int w, int h) {
            jnvPipWantV1 = want;
            if (w > 0 && h > 0) { jnvPipWV1 = w; jnvPipHV1 = h; }
            if (android.os.Build.VERSION.SDK_INT >= 31) {
                runOnUiThread(() -> {
                    try { setPictureInPictureParams(buildJnvPipParamsV1()); } catch (Throwable ignored) {}
                });
            }
        }

        // === BEGIN [FIX-SYSTEM-ZONES-V423] мост для страницы: подсказка в верхней зоне, число открытых окон, размеры зон ===
        // Возвращает false, если верхней зоны сейчас нет (альбомная ориентация, оверлей) — тогда страница
        // показывает подсказку сама, по-старому.
        @JavascriptInterface
        public boolean setDirectMediaEnabledV434(boolean enabled) {   // [FIX-DIRECT-MEDIA-SWITCH-V434]
            directMediaEnabledV434 = enabled;
            return true;
        }

        @JavascriptInterface
        public boolean showTopHintV423(String text, String kind, int ms) {
            if (!zoneHintAvailableV423) return false;
            showTopHintV423Bridge(text, kind, ms);
            return true;
        }

        @JavascriptInterface
        public void setNavOpenCountV423(final int n) {
            runOnUiThread(() -> {
                try {
                    if (navListIconV423 != null) navListIconV423.setCount(n);
                } catch (Throwable ignored) {}
            });
        }

        @JavascriptInterface
        public String getSystemZonesJsonV423() {
            return "{\"top\":" + zoneTopPxV423 + ",\"bottom\":" + zoneBotPxV423 + ",\"shown\":" + zoneHintAvailableV423 + "}";
        }
        // === END [FIX-SYSTEM-ZONES-V423] ===

        // [FIX-NAV-RAM-V439] Сколько памяти занимает само приложение (вместе с встроенным Python), в килобайтах.
        // Показывается в шапке списка окон мини-бара (ui_navbar_v423.js), запрашивается раз в 10 секунд.
        @JavascriptInterface
        public long getAppMemoryKbV439() {
            try {
                return android.os.Debug.getPss();
            } catch (Throwable e) {
                return 0L;
            }
        }

        // === BEGIN JENNY_V238_JNI_BRIDGE_METHODS ===
        @JavascriptInterface
        public String getFoldersFastJson() {
            return buildFastFoldersJsonV238();
        }

        @JavascriptInterface
        public String getDirectEngineStatsJson() {
            try {
                JSONObject o = new JSONObject();
                o.put("status", "ok");
                o.put("direct_hits", directMediaHitsV238.get());
                o.put("jni_folders", true);
                return o.toString();
            } catch (Exception e) {
                return "{\"status\":\"ok\",\"direct_hits\":0,\"jni_folders\":true}";
            }
        }

        @JavascriptInterface
        public void invalidatePresetFolderCache() {
            cachedPresetMtimeV238 = -1L;
        }
        // === END JENNY_V238_JNI_BRIDGE_METHODS ===

                @android.webkit.JavascriptInterface
        public String getSafeAreaInsetsJson() {
            return computeSafeAreaInsetsJsonV243();
        }

        @JavascriptInterface
        public void setVideoFullscreenLock(boolean fullscreen, boolean locked) {
            isVideoFullscreenV132 = fullscreen;
            isVideoLockedV132 = locked;
            applyVideoSystemUiLockV132();
        }

        @JavascriptInterface
        public boolean hasStoragePermission() {
            return hasStoragePermissionInternalV165();
        }

        @JavascriptInterface
        public void requestStoragePermission() {
            runOnUiThread(() -> {
                try {
                    if (hasStoragePermissionInternalV165()) {
                        evalJs("if(window.onOnboardingPermUpdatedV165) window.onOnboardingPermUpdatedV165('storage', true);");
                        return;
                    }
                    isOpeningSettingsV146 = true;
                    startStorageGrantRadarV165();
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                        try {
                            Intent intent = new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION);
                            intent.setData(Uri.fromParts("package", getPackageName(), null));
                            startActivityForResult(intent, REQ_PERM_STORAGE);
                        } catch (Exception e1) {
                            Intent intent2 = new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION);
                            startActivityForResult(intent2, REQ_PERM_STORAGE);
                        }
                    } else {
                        ActivityCompat.requestPermissions(
                            MainActivity.this,
                            new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE, Manifest.permission.READ_EXTERNAL_STORAGE},
                            REQ_PERM_STORAGE
                        );
                    }
                } catch (Exception e) {
                    e.printStackTrace();
                }
            });
        }

        @JavascriptInterface
        public boolean hasNotificationPermission() {
            return hasNotificationPermissionInternalV165();
        }

        @JavascriptInterface
        public void requestNotificationPermission() {
            runOnUiThread(() -> {
                try {
                    PlaybackService.ensureChannel(MainActivity.this);
                    if (hasNotificationPermissionInternalV165()) {
                        evalJs("if(window.onOnboardingPermUpdatedV165) window.onOnboardingPermUpdatedV165('notif', true);");
                        return;
                    }
                    startNotifGrantRadarV165();
                    if (Build.VERSION.SDK_INT >= 33) {
                        ActivityCompat.requestPermissions(
                            MainActivity.this,
                            new String[]{"android.permission.POST_NOTIFICATIONS"},
                            REQ_PERM_NOTIF
                        );
                    } else {
                        isOpeningSettingsV146 = true;
                        Intent intent = new Intent();
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                            intent.setAction(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
                            intent.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
                        } else {
                            intent.setAction(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                            intent.setData(Uri.fromParts("package", getPackageName(), null));
                        }
                        startActivityForResult(intent, REQ_PERM_NOTIF);
                    }
                } catch (Exception e) {
                    e.printStackTrace();
                }
            });
        }

        @JavascriptInterface
        public boolean canDrawOverlays() {
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M) {
                return Settings.canDrawOverlays(MainActivity.this);
            }
            return true;
        }

        @JavascriptInterface
        public void requestOverlayPermission() {
            launchOverlayPermissionWithAutoWatchV147(false);
        }

        
        private void lockDisplay120HzModeV206(final boolean want120Hz) {
            runOnUiThread(() -> {
                try {
                    if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M) {
                        android.view.Display display = getWindowManager().getDefaultDisplay();
                        android.view.Display.Mode[] modes = display.getSupportedModes();
                        android.view.Display.Mode curMode = display.getMode();
                        android.view.Display.Mode bestMode = curMode;
                        float bestRate = want120Hz ? 0.0f : 999.0f;
                        for (android.view.Display.Mode m : modes) {
                            if (m.getPhysicalWidth() == curMode.getPhysicalWidth() &&
                                m.getPhysicalHeight() == curMode.getPhysicalHeight()) {
                                if (want120Hz && m.getRefreshRate() > bestRate) {
                                    bestRate = m.getRefreshRate();
                                    bestMode = m;
                                }
                            }
                        }
                        if (want120Hz && bestMode != null) {
                            android.view.WindowManager.LayoutParams lp = getWindow().getAttributes();
                            if (lp.preferredDisplayModeId != bestMode.getModeId()) {
                                lp.preferredDisplayModeId = bestMode.getModeId();
                                getWindow().setAttributes(lp);
                            }
                        }
                    }
                } catch (Throwable ignored) {}
            });
        }

        @JavascriptInterface
        public void setVideoAspectRatio(float ratio) {
            if (ratio > 0.35f && ratio < 3.6f) {
                videoAspectRatioV220 = ratio;
                runOnUiThread(() -> {
                    try {
                        if (isDesktopOverlayActiveV132 && wmV132 != null && overlayContainerV132 != null && overlayParamsV132 != null) {
                            int curW = Math.max(200, overlayParamsV132.width);
                            int newH = Math.max(110, Math.round(curW / videoAspectRatioV220));
                            if (Math.abs(newH - overlayParamsV132.height) >= 3) {
                                overlayParamsV132.height = newH;
                                savedOverlayH = newH;
                                wmV132.updateViewLayout(overlayContainerV132, overlayParamsV132);
                            }
                        }
                    } catch (Exception ignored) {}
                });
            }
        }

        @JavascriptInterface
        public void setVideoAudioOnlyMode(boolean audioOnly) {
            isVideoAudioOnlyModeV220 = audioOnly;
            if (audioOnly && isDesktopOverlayActiveV132) {
                restoreWebViewToActivityV135(false);
            }
        }

        @JavascriptInterface
        public void setVideoActiveState(boolean active) {
            lockDisplay120HzModeV206(active);
            isVideoActiveV132 = active;
            if (active && android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.M && !Settings.canDrawOverlays(MainActivity.this)) {
                // Открываем одиночное окно разрешения СРАЗУ при старте видео, пока MainActivity в фокусе на переднем плане!
                // Тогда не нужно свайпать Домой и лишний раз перезаходить в плеер: включил тумблер -> окно само закрылось -> видео играет!
                launchOverlayPermissionWithAutoWatchV147(false);
            }
        }

        @JavascriptInterface
        public void enterDesktopOverlay(final int wDp, final int hDp) {
            enterDesktopOverlayInternalV133();
            runOnUiThread(() -> moveTaskToBack(true));
        }

        @JavascriptInterface
        public void moveDesktopOverlay(final int dxPx, final int dyPx) {
            runOnUiThread(() -> {
                try {
                    if (!isDesktopOverlayActiveV132 || wmV132 == null || overlayContainerV132 == null || overlayParamsV132 == null) return;
                    overlayParamsV132.x += dxPx;
                    overlayParamsV132.y += dyPx;
                    wmV132.updateViewLayout(overlayContainerV132, overlayParamsV132);
                } catch (Exception e) {}
            });
        }

        @JavascriptInterface
        public void resizeDesktopOverlay(final int wPx, final int hPx) {
            runOnUiThread(() -> {
                try {
                    if (!isDesktopOverlayActiveV132 || wmV132 == null || overlayContainerV132 == null || overlayParamsV132 == null) return;
                    overlayParamsV132.width = Math.max(220, Math.min(1400, wPx));
                    overlayParamsV132.height = Math.max(135, Math.min(1800, hPx));
                    wmV132.updateViewLayout(overlayContainerV132, overlayParamsV132);
                } catch (Exception e) {}
            });
        }

        @JavascriptInterface
        public void exitDesktopOverlay(final boolean bringToFront) {
            restoreWebViewToActivityV135(bringToFront);
        }

        @JavascriptInterface
        public String consumePendingTorrent() {
            try {
                if (pendingTorrentPayload == null || pendingTorrentPayload.isEmpty()) {
                    return "";
                }
                JSONObject obj = new JSONObject();
                obj.put("payload", pendingTorrentPayload);
                obj.put("name", pendingTorrentName != null ? pendingTorrentName : "file.torrent");
                pendingTorrentPayload = null;
                pendingTorrentName = null;
                return obj.toString();
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public void pickTorrentFile() {
            runOnUiThread(() -> {
                try {
                    isOpeningSettingsV146 = true;
                    Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                    intent.addCategory(Intent.CATEGORY_OPENABLE);
                    intent.setType("*/*");
                    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    startActivityForResult(intent, REQ_PICK_TORRENT);
                } catch (Exception e) {
                    e.printStackTrace();
                }
            });
        }

        @JavascriptInterface
        public void pickFolder() {
            runOnUiThread(() -> {
                try {
                    isOpeningSettingsV146 = true;
                    Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
                    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                    startActivityForResult(intent, REQ_PICK_FOLDER);
                } catch (Exception e) {
                    e.printStackTrace();
                }
            });
        }

                @JavascriptInterface
        public boolean isIgnoringBatteryOptimizations() {
            return isIgnoringBatteryOptimizationsInternalV212();
        }

        @JavascriptInterface
        public void requestIgnoreBatteryOptimizations() {
            runOnUiThread(() -> {
                try {
                    ensurePermanentForegroundServiceV212();
                    if (isIgnoringBatteryOptimizationsInternalV212()) {
                        evalJs("if(window.onBatteryOptUpdatedV212) window.onBatteryOptUpdatedV212(true);");
                        return;
                    }
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                        isOpeningSettingsV146 = true;
                        try {
                            Intent intent = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS);
                            intent.setData(Uri.parse("package:" + getPackageName()));
                            startActivity(intent);
                        } catch (Exception e1) {
                            Intent intent2 = new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS);
                            startActivity(intent2);
                        }
                    }
                } catch (Exception e) {
                    e.printStackTrace();
                }
            });
        }

        

        

        // === BEGIN [FIX-AUTOSTART-GUIDE-V444] ===
        // Причина (сообщение пользователя 17.12.2026, POCO F9 Ultra / HyperOS): закреплённое уведомление пропадает,
        // когда программу смахивают из списка недавних. Оболочка Xiaomi при смахивании останавливает программу
        // целиком, если ей не разрешён «Автозапуск»; служба (она объявлена START_STICKY и сама вернула бы
        // уведомление) после этого подняться не может. Само это разрешение программа себе выдать не в силах —
        // его включает только владелец телефона. Поэтому здесь лишь кнопка, открывающая нужный экран.
        // Возвращает, какой экран удалось открыть: "autostart" (список автозапуска Xiaomi), "details"
        // (карточка программы в настройках Android — запасной путь) или "" (ничего не открылось).
        @JavascriptInterface
        public String openAutostartSettingsV444() {
            String[][] targets = new String[][] {
                { "com.miui.securitycenter", "com.miui.permcenter.autostart.AutoStartManagementActivity" },
                { "com.miui.securitycenter", "com.miui.appmanager.ApplicationsDetailsActivity" }
            };
            for (int i = 0; i < targets.length; i++) {
                try {
                    Intent it = new Intent();
                    it.setComponent(new android.content.ComponentName(targets[i][0], targets[i][1]));
                    if (i == 1) {
                        it.putExtra("package_name", getPackageName());
                        it.putExtra("package_label", "Jenny Player");
                    }
                    it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    isOpeningSettingsV146 = true;
                    startActivity(it);
                    return i == 0 ? "autostart" : "details";
                } catch (Exception e) {
                    isOpeningSettingsV146 = false;
                }
            }
            try {
                Intent it2 = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                it2.setData(Uri.parse("package:" + getPackageName()));
                it2.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                isOpeningSettingsV146 = true;
                startActivity(it2);
                return "details";
            } catch (Exception e) {
                isOpeningSettingsV146 = false;
            }
            return "";
        }

        // Производитель телефона маленькими буквами ("xiaomi", "samsung", …) — чтобы страница гида знала,
        // показывать ли совет именно про Xiaomi / POCO / Redmi.
        @JavascriptInterface
        public String getDeviceMakerV444() {
            try {
                return (String.valueOf(Build.MANUFACTURER) + "|" + String.valueOf(Build.BRAND)).toLowerCase();
            } catch (Exception e) {
                return "";
            }
        }
        // === END [FIX-AUTOSTART-GUIDE-V444] ===

        // [FIX-PERM-SHEET-V1] Включён ли «Автозапуск» Xiaomi/POCO/Redmi — чтобы страница разрешений гида
        // зеленела только по настоящей проверке. В MIUI/HyperOS это служебная отметка AppOps с номером 10008
        // (проверено по adb на POCO F9 Ultra: «ignore» → «allow»). Читается скрытым методом через отражение;
        // если на этой прошивке не вышло — "unknown", и гид спросит то же самое через Shizuku.
        @JavascriptInterface
        public String getAutostartStateV1() {
            try {
                android.app.AppOpsManager ops = (android.app.AppOpsManager) getSystemService(android.content.Context.APP_OPS_SERVICE);
                java.lang.reflect.Method m = android.app.AppOpsManager.class.getMethod("checkOpNoThrow", int.class, int.class, String.class);
                Object r = m.invoke(ops, 10008, android.os.Process.myUid(), getPackageName());
                int mode = (r instanceof Integer) ? (Integer) r : -1;
                if (mode == android.app.AppOpsManager.MODE_ALLOWED) return "allow";
                if (mode == android.app.AppOpsManager.MODE_IGNORED || mode == android.app.AppOpsManager.MODE_ERRORED) return "deny";
                return "unknown";
            } catch (Throwable t) {
                return "unknown";
            }
        }

        // === JENNY_V237_DATASYNC_BRIDGE_START ===
        @JavascriptInterface
        public void updateDataSyncState(boolean active, String title, String status, int progressPct) {
            try {
                Intent svc = new Intent(MainActivity.this, PlaybackService.class);
                svc.setAction(PlaybackService.ACTION_UPDATE_DATASYNC);
                svc.putExtra("dl_active", active);
                svc.putExtra("dl_title", title != null ? title : "");
                svc.putExtra("dl_status", status != null ? status : "");
                svc.putExtra("dl_pct", progressPct);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    startForegroundService(svc);
                } else {
                    startService(svc);
                }
            } catch (Throwable ignored) {}
        }

        @JavascriptInterface
        public void setNotificationLockState(boolean locked) {
            try {
                Intent svc = new Intent(MainActivity.this, PlaybackService.class);
                svc.setAction(PlaybackService.ACTION_UPDATE_DATASYNC);
                svc.putExtra("notif_locked", locked);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    startForegroundService(svc);
                } else {
                    startService(svc);
                }
            } catch (Throwable ignored) {}
        }
        // === JENNY_V237_DATASYNC_BRIDGE_END ===

        private volatile boolean lastIslandFavV245 = false;
        private volatile String lastIslandModeV245 = "music";
        private volatile String lastIslandRawTrackV245 = "";

        @JavascriptInterface
        public void updateIslandExtraState(boolean isFav, String mode, String rawTrack) {
            this.lastIslandFavV245 = isFav;
            this.lastIslandModeV245 = (mode != null && !mode.isEmpty()) ? mode : "music";
            this.lastIslandRawTrackV245 = (rawTrack != null) ? rawTrack : "";
            PlaybackService.updateIslandExtraStatic(this.lastIslandFavV245, this.lastIslandModeV245, this.lastIslandRawTrackV245);
        }

        @JavascriptInterface
        public void setIslandBgTransparency(int transparencyPct) {
            PlaybackService.setIslandBgTransparencyStatic(transparencyPct);
        }

        // [FIX-ISLAND-MODULES-V1] страница передаёт модули верхнего ряда плашки: "music,radio,ost,…"
        @JavascriptInterface
        public void setIslandModulesV1(String csv) {
            PlaybackService.setIslandModulesStatic(csv);
        }

        @JavascriptInterface
        public void setIslandBgImage(String imageSpec) {
            PlaybackService.setIslandBgImageStatic(imageSpec);
        }

        @JavascriptInterface
        public void updateMediaStateFull(String title, String subtitle, boolean isPlaying, double posSec, double durSec, double speed) {
            Intent svc = new Intent(MainActivity.this, PlaybackService.class);
            svc.setAction(PlaybackService.ACTION_UPDATE);
            svc.putExtra("title", title);
            svc.putExtra("subtitle", subtitle);
            svc.putExtra("playing", isPlaying);
            svc.putExtra("pos", (long) (posSec * 1000));
            svc.putExtra("dur", (long) (durSec * 1000));
            svc.putExtra("speed", (float) speed);
            svc.putExtra("fav", lastIslandFavV245);
            svc.putExtra("mode", lastIslandModeV245);
            svc.putExtra("rawTrack", lastIslandRawTrackV245);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                startForegroundService(svc);
            } else {
                startService(svc);
            }
        }

        @JavascriptInterface
        public void updateMediaState(String title, boolean isPlaying, double posSec, double durSec, double speed) {
            Intent svc = new Intent(MainActivity.this, PlaybackService.class);
            svc.setAction(PlaybackService.ACTION_UPDATE);
            svc.putExtra("title", title);
            svc.putExtra("playing", isPlaying);
            svc.putExtra("pos", (long) (posSec * 1000));
            svc.putExtra("dur", (long) (durSec * 1000));
            svc.putExtra("speed", (float) speed);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                startForegroundService(svc);
            } else {
                startService(svc);
            }
        }

        // === [FIX-EASY-AI-KEY-V1] «🎁 Бесплатный ИИ в пару нажатий» ===
        // Страница входа открывается во «вкладке Chrome», а не в нашем окне: Google запрещает вход в аккаунт
        // во встроенных окнах приложений, а во вкладке Chrome вход в Google-аккаунт телефона уже есть.
        @JavascriptInterface
        public boolean openInChromeTabV1(final String url) {
            if (url == null || !(url.startsWith("https://") || url.startsWith("http://"))) return false;
            runOnUiThread(() -> {
                Intent it = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
                Bundle extras = new Bundle();
                extras.putBinder("android.support.customtabs.extra.SESSION", null);   // «вкладка Chrome» без библиотеки
                it.putExtras(extras);
                it.putExtra("android.support.customtabs.extra.TOOLBAR_COLOR", 0xFF0D1117);
                try {
                    Intent chrome = new Intent(it);
                    chrome.setPackage("com.android.chrome");
                    startActivity(chrome);
                } catch (Throwable e1) {
                    try { startActivity(it); } catch (Throwable ignored) {}
                }
            });
            return true;
        }

        // Ключ из буфера обмена — только если там именно ключ (Google: AIza…, OpenRouter: sk-or-v1-…);
        // остальное содержимое буфера странице не отдаётся.
        @JavascriptInterface
        public String readAiKeyFromClipboardV1() {
            final String[] out = {""};
            final java.util.concurrent.CountDownLatch latch = new java.util.concurrent.CountDownLatch(1);
            runOnUiThread(() -> {
                try {
                    android.content.ClipboardManager cm = (android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                    android.content.ClipData clip = (cm != null) ? cm.getPrimaryClip() : null;
                    if (clip != null && clip.getItemCount() > 0) {
                        CharSequence cs = clip.getItemAt(0).coerceToText(MainActivity.this);
                        String txt = cs == null ? "" : cs.toString();
                        java.util.regex.Matcher m = java.util.regex.Pattern
                                .compile("(AIza[0-9A-Za-z_\\-]{35}|sk-or-v1-[0-9a-fA-F]{40,80})").matcher(txt);
                        if (m.find()) out[0] = m.group(1);
                        // [FIX-EA-NEW-GOOGLE-KEY-V1] 20.12.2026: новый ключ AI Studio — 53 знака и не «AIza…», плеер его не видел.
                        // Теперь годится и любой один «токен» 30-120 знаков из букв, цифр и _-. ; подходит ли — проверит Google.
                        else {
                            String t = txt.trim();
                            if (t.matches("[0-9A-Za-z_\\-.]{30,120}")) out[0] = t;
                        }
                    }
                } catch (Throwable ignored) {}
                latch.countDown();
            });
            try { latch.await(1500, java.util.concurrent.TimeUnit.MILLISECONDS); } catch (Throwable ignored) {}
            return out[0];
        }

        // [FIX-TOR-BAR-V1] magnet-ссылка из буфера обмена — для окошка «🧲» в Торрент-студии (вставляется сама).
        // Отдаём только саму ссылку magnet:?…, остальное содержимое буфера странице не показываем.
        @JavascriptInterface
        public String readMagnetFromClipboardV1() {
            final String[] out = {""};
            final java.util.concurrent.CountDownLatch latch = new java.util.concurrent.CountDownLatch(1);
            runOnUiThread(() -> {
                try {
                    android.content.ClipboardManager cm = (android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                    android.content.ClipData clip = (cm != null) ? cm.getPrimaryClip() : null;
                    if (clip != null && clip.getItemCount() > 0) {
                        CharSequence cs = clip.getItemAt(0).coerceToText(MainActivity.this);
                        String txt = cs == null ? "" : cs.toString();
                        java.util.regex.Matcher m = java.util.regex.Pattern
                                .compile("(?i)(magnet:\\?[^\\s\"'<>]+)").matcher(txt);
                        if (m.find()) out[0] = m.group(1);
                    }
                } catch (Throwable ignored) {}
                latch.countDown();
            });
            try { latch.await(1500, java.util.concurrent.TimeUnit.MILLISECONDS); } catch (Throwable ignored) {}
            return out[0];
        }

        // Страна сети/сим-карты (без разрешений и без запросов в интернет) — чтобы сразу предложить
        // путь, который работает: в России, Беларуси и ещё нескольких странах Google без VPN не работает.
        @JavascriptInterface
        public String getNetworkCountryV1() {
            try {
                android.telephony.TelephonyManager tm = (android.telephony.TelephonyManager) getSystemService(TELEPHONY_SERVICE);
                if (tm != null) {
                    String c = tm.getNetworkCountryIso();
                    if (c == null || c.isEmpty()) c = tm.getSimCountryIso();
                    if (c != null) return c.toLowerCase(Locale.ROOT);
                }
            } catch (Throwable ignored) {}
            return "";
        }
        // === END [FIX-EASY-AI-KEY-V1] ===
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_PICK_TORRENT && resultCode == Activity.RESULT_OK && data != null) {
            Uri uri = data.getData();
            if (uri != null) {
                readTorrentUriToPending(uri);
                if (pendingTorrentPayload != null && webView != null) {
                    webView.post(() -> evalJs("if(window.checkAndroidPendingTorrentV114) window.checkAndroidPendingTorrentV114();"));
                }
            }
            return;
        }
        if (requestCode == REQ_PICK_FOLDER && resultCode == Activity.RESULT_OK && data != null) {
            Uri treeUri = data.getData();
            if (treeUri != null) {
                String realPath = resolveTreeUriToPath(treeUri);
                if (realPath != null && !realPath.isEmpty()) {
                    String escaped = realPath.replace("\\", "\\\\").replace("'", "\\'");
                    webView.post(() -> webView.evaluateJavascript(
                        "if(window.onNativeFolderPicked) window.onNativeFolderPicked('" + escaped + "');",
                        null
                    ));
                }
            }
        }
    }

    private String resolveTreeUriToPath(Uri treeUri) {
        try {
            String docId = DocumentsContract.getTreeDocumentId(treeUri);
            if (docId == null) return null;
            if (docId.startsWith("raw:")) {
                return docId.substring(4);
            }
            String[] split = docId.split(":");
            String type = split[0];
            String relPath = split.length > 1 ? split[1] : "";

            if ("primary".equalsIgnoreCase(type)) {
                String base = Environment.getExternalStorageDirectory().getAbsolutePath();
                return relPath.isEmpty() ? base : base + "/" + relPath;
            } else {
                String candidate = "/storage/" + type + (relPath.isEmpty() ? "" : "/" + relPath);
                if (new File(candidate).exists()) {
                    return candidate;
                }
            }
        } catch (Exception e) {
            e.printStackTrace();
        }
        return null;
    }

    private void setupFFmpeg() {
        try {
            File oldBrokenFile = new File(getFilesDir(), "ffmpeg");
            if (oldBrokenFile.exists() && oldBrokenFile.length() < 1000000) {
                oldBrokenFile.delete();
            }

            String nativeDir = getApplicationInfo().nativeLibraryDir;
            File nativeFFmpeg = new File(nativeDir, "libffmpeg.so");
            if (nativeFFmpeg.exists()) {
                nativeFFmpeg.setExecutable(true);
                Os.setenv("FFMPEG_BINARY", nativeFFmpeg.getAbsolutePath(), true);
            }
            File nativeXflac = new File(nativeDir, "libxflac.so");
            if (nativeXflac.exists()) {
                Os.setenv("XFLAC_LIB_PATH", nativeXflac.getAbsolutePath(), true);
            }
            Os.setenv("JENNY_NATIVE_DIR", nativeDir, true);
            Os.setenv("JENNY_FILES_DIR", getFilesDir().getAbsolutePath(), true);

            String path = System.getenv("PATH");
            Os.setenv("PATH", nativeDir + ":" + getFilesDir().getAbsolutePath() + ":" + path, true);
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_PERM_STORAGE) {
            boolean ok = hasStoragePermissionInternalV165();
            evalJs("if(window.onOnboardingPermUpdatedV165) window.onOnboardingPermUpdatedV165('storage', " + ok + "); if(window.fetchData) window.fetchData();");
        } else if (requestCode == REQ_PERM_NOTIF) {
            boolean ok = hasNotificationPermissionInternalV165();
            if (ok) {
                stopNotifGrantRadarV165();
                evalJs("if(window.onOnboardingPermUpdatedV165) window.onOnboardingPermUpdatedV165('notif', true);");
            } else if (!ActivityCompat.shouldShowRequestPermissionRationale(this, "android.permission.POST_NOTIFICATIONS")) {
                // Если Android заблокировал стандартный диалог — открываем системное окно уведомлений нашего приложения
                try {
                    isOpeningSettingsV146 = true;
                    Intent intent = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
                    intent.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
                    startActivityForResult(intent, REQ_PERM_NOTIF);
                } catch (Exception ignored) {}
            } else {
                evalJs("if(window.onOnboardingPermUpdatedV165) window.onOnboardingPermUpdatedV165('notif', false);");
            }
        }
    }

    private void checkPermissionsAndStart() {
        // Всегда сразу запускаем сервер и интерфейс, чтобы стартовый гид (Onboarding V165)
        // встретил пользователя в фирменном стиле без резких перебросов в настройки!
        startPythonServer();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIncomingTorrentIntent(intent);
        evalJs("if(window.syncAndroidNotification) window.syncAndroidNotification(true);");
        evalJs("if(window.checkAndroidPendingTorrentV114) window.checkAndroidPendingTorrentV114();");
    }

    @Override
    protected void onResume() {
        super.onResume();
        applyAllowedRefreshV1(); // [FIX-REFRESH-ALLOWED-V1] пользователь мог поменять частоту в настройках
        // [FIX-APP-ONSCREEN-V1] 21.12.2026, пользователь: «плеер сам может нативно видеть, открыт он или нет — встрой».
        // Разрешений не нужно: Android сам сообщает приложению, когда оно на экране. Передаём это странице —
        // оценщик «Авто» дорисовки не считает секунды, когда плеера не видно.
        evalJs("if(window.jnvAppStateV1) window.jnvAppStateV1('resume');");
        applyVideoSystemUiLockV132();
        boolean granted = (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) || Settings.canDrawOverlays(this);

        if (waitingForPermScreenV148 && !subSettingsLaunchedV154 && !granted && isVideoActiveV132) {
            waitingForPermScreenV148 = false;
            subSettingsLaunchedV154 = true;
            stopBringBackLoopV155();
            isOpeningSettingsV146 = true;
            pendingOverlayAfterGrantV147 = true;
            permFlowLockUntilMsV152 = android.os.SystemClock.uptimeMillis() + 6000L;
            startOverlayGrantRadarV149();
            openMiuiOrSystemOverlayWindowV148();
            try {
                overridePendingTransition(0, 0);
            } catch (Exception ignored) {}
            return;
        }

        if (isDesktopOverlayActiveV132 && android.os.SystemClock.uptimeMillis() < overlayGrantProtectionUntilMsV153) {
            moveTaskToBack(true);
            return;
        }

        stopOverlayPermWatcherV147();
        boolean wasPermSettings = isOpeningSettingsV146;
        boolean wantAutoOverlay = pendingOverlayAfterGrantV147;
        isOpeningSettingsV146 = false;
        pendingOverlayAfterGrantV147 = false;
        waitingForPermScreenV148 = false;
        subSettingsLaunchedV154 = false;
        permFlowLockUntilMsV152 = 0L;

        if (wasPermSettings && wantAutoOverlay && granted && isVideoActiveV132 && !isVideoAudioOnlyModeV220 && !isDesktopOverlayActiveV132) {
            overlayGrantProtectionUntilMsV153 = android.os.SystemClock.uptimeMillis() + 3000L;
            enterDesktopOverlayInternalV133();
            evalJs("if(window.ensureVideoPlayingInOverlayV147) window.ensureVideoPlayingInOverlayV147();");
            moveTaskToBack(true);
            return;
        }

        stopStorageGrantRadarV165();
        stopNotifGrantRadarV165();
        restoreWebViewToActivityV135(false);
        PlaybackService.setAppInForegroundStatic(true);
        if (webView != null) {
            webView.postDelayed(() -> {
                if (wasPermSettings) {
                    evalJs("if(window.onReturnedFromPermissionScreenV146) window.onReturnedFromPermissionScreenV146(" + granted + ");");
                }
                evalJs("if(window.syncOnboardingPermsV165) window.syncOnboardingPermsV165();");
                evalJs("if(window.syncAndroidNotification) window.syncAndroidNotification(true);");
                if (isVideoFullscreenV132 || isVideoLockedV132) {
                    applyVideoSystemUiLockV132();
                }
            }, 180);
        }
        startPythonServer();
    }

    // [FIX-REFRESH-ALLOWED-V1] 21.12.2026, на телефоне (Poco F9 Ultra): «120 всегда везде, а в плеере всегда 60».
    // V166_120HZ_UNLOCK выше выбирает САМЫЙ быстрый режим экрана — здесь это 185 Гц — и окно просит его «ровно».
    // В настройках же разрешено не больше 120 (peak_refresh_rate=120): система не может дать 185 и отдаёт окну 60.
    // Теперь просим самый быстрый режим из РАЗРЕШЁННЫХ системой (не выше peak_refresh_rate; нет настройки — 120).
    private void applyAllowedRefreshV1() {
        try {
            if (android.os.Build.VERSION.SDK_INT < 23) return;
            float cap = 0f;
            try { cap = Settings.System.getFloat(getContentResolver(), "peak_refresh_rate"); } catch (Throwable ignored) {}
            if (cap <= 1f) cap = 120f;
            android.view.Display display = getWindowManager().getDefaultDisplay();
            android.view.Display.Mode cur = display.getMode();
            android.view.Display.Mode best = null;
            for (android.view.Display.Mode m : display.getSupportedModes()) {
                if (cur != null && (m.getPhysicalWidth() != cur.getPhysicalWidth() || m.getPhysicalHeight() != cur.getPhysicalHeight())) continue;
                if (m.getRefreshRate() > cap + 0.5f) continue;
                if (best == null || m.getRefreshRate() > best.getRefreshRate()) best = m;
            }
            android.view.WindowManager.LayoutParams lp = getWindow().getAttributes();
            if (best != null) {
                lp.preferredDisplayModeId = best.getModeId();
                lp.preferredRefreshRate = best.getRefreshRate();
            } else {
                lp.preferredDisplayModeId = 0;
                lp.preferredRefreshRate = cap;
            }
            getWindow().setAttributes(lp);
        } catch (Throwable ignored) {}
    }

    @Override
    protected void onPause() {
        super.onPause();
        evalJs("if(window.jnvAppStateV1) window.jnvAppStateV1('pause');"); // [FIX-APP-ONSCREEN-V1]
        PlaybackService.setAppInForegroundStatic(false);
    }

    @Override
    protected void onStop() {
        super.onStop();
        evalJs("if(window.jnvAppStateV1) window.jnvAppStateV1('stop');"); // [FIX-APP-ONSCREEN-V1]
        PlaybackService.setAppInForegroundStatic(false);
        // [FIX-VIDEO-NATIVE-PIP-V1] окно «картинка в картинке» закрыли крестиком (или смахнули) — ставим видео на паузу
        // при закрытии система сначала выходит из режима окна, а потом останавливает приложение — отсюда запас 2 с
        if (jnvInPipV1 || android.os.SystemClock.uptimeMillis() - jnvPipExitMsV1 < 2000L) {
            jnvPipExitMsV1 = 0L;
            evalJs("if(window.jnvPipDismissedV1) window.jnvPipDismissedV1();");
        }
    }

    private void startPythonServer() {
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(this));
            new Thread(() -> {
                try {
                    Python.getInstance().getModule("player").callAttr("start_server");
                } catch (Throwable t) {
                    t.printStackTrace();
                }
            }).start();
            isPageLoaded = true;
            webView.postDelayed(() -> webView.loadUrl("http://127.0.0.1:8080"), 1500);
        } else if (!isPageLoaded) {
            isPageLoaded = true;
            webView.loadUrl("http://127.0.0.1:8080");
        }
    }

    // === BEGIN JENNY_V238_DIRECT_MEDIA_CLIENT ===
    private static String normDirPathV238(String raw) {
        if (raw == null) return "/storage/emulated/0/Music";
        String p = raw.trim();
        if (p.isEmpty()) return "/storage/emulated/0/Music";
        if (!p.startsWith("/")) {
            p = "/storage/emulated/0/" + p;
        }
        while (p.length() > 1 && p.endsWith("/")) {
            p = p.substring(0, p.length() - 1);
        }
        return p;
    }

    private static String readSmallUtf8FileV238(File f) {
        if (f == null || !f.isFile()) return null;
        FileInputStream fis = null;
        try {
            long len = f.length();
            if (len <= 0L || len > 4L * 1024L * 1024L) return null;
            fis = new FileInputStream(f);
            ByteArrayOutputStream bos = new ByteArrayOutputStream((int) Math.min(len, 65536L));
            byte[] buf = new byte[8192];
            int n;
            while ((n = fis.read(buf)) != -1) {
                bos.write(buf, 0, n);
            }
            return new String(bos.toByteArray(), "UTF-8");
        } catch (Exception e) {
            return null;
        } finally {
            if (fis != null) {
                try { fis.close(); } catch (Exception ignored) {}
            }
        }
    }

    private static List<String> getLookupMediaDirsV238() {
        File preset = new File("/storage/emulated/0/Music/jenny_dsp_preset.json");
        long mtime = preset.exists() ? preset.lastModified() : 0L;
        List<String> cur = cachedLookupDirsV238;
        if (cur != null && cachedPresetMtimeV238 == mtime) {
            return cur;
        }
        synchronized (presetCacheLockV238) {
            if (cachedLookupDirsV238 != null && cachedPresetMtimeV238 == mtime) {
                return cachedLookupDirsV238;
            }
            LinkedHashSet<String> dirs = new LinkedHashSet<String>();
            if (preset.isFile()) {
                String txt = readSmallUtf8FileV238(preset);
                if (txt != null && !txt.isEmpty()) {
                    try {
                        JSONObject j = new JSONObject(txt);
                        JSONArray act = j.optJSONArray("activeFolders");
                        if (act != null) {
                            for (int i = 0; i < act.length(); i++) {
                                String d = normDirPathV238(act.optString(i, ""));
                                if (!d.isEmpty()) dirs.add(d);
                            }
                        }
                        String cDir = j.optString("customMusicDir", "");
                        if (cDir != null && !cDir.trim().isEmpty()) {
                            dirs.add(normDirPathV238(cDir));
                        }
                        JSONArray sav = j.optJSONArray("savedFolders");
                        if (sav != null) {
                            for (int i = 0; i < sav.length(); i++) {
                                String d = normDirPathV238(sav.optString(i, ""));
                                if (!d.isEmpty()) dirs.add(d);
                            }
                        }
                    } catch (Exception ignored) {}
                }
            }
            dirs.add("/storage/emulated/0/Music");
            dirs.add("/storage/emulated/0/JennyVideo");
            dirs.add("/storage/emulated/0/Download");
            dirs.add("/storage/emulated/0/Movies");
            // [FIX-YTM-EXO-BUILTIN] папка встроенного плейлиста «Youtube Music»: <корень памяти этого телефона>/Music/exo
            try { dirs.add(new File(Environment.getExternalStorageDirectory(), "Music/exo").getAbsolutePath()); } catch (Exception ignored) {}
            List<String> built = new ArrayList<String>(dirs);
            cachedLookupDirsV238 = built;
            cachedPresetMtimeV238 = mtime;
            return built;
        }
    }

    private static String buildFastFoldersJsonV238() {
        try {
            File preset = new File("/storage/emulated/0/Music/jenny_dsp_preset.json");
            LinkedHashSet<String> savedSet = new LinkedHashSet<String>();
            LinkedHashSet<String> activeSet = new LinkedHashSet<String>();
            LinkedHashSet<String> extSet = new LinkedHashSet<String>();
            String[] baseExts = new String[] {
                ".mp3", ".flac", ".wav", ".ogg", ".opus", ".m4a", ".aac", ".xflac",
                ".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".3gp", ".ts", ".m2ts", ".wmv", ".flv"
            };
            for (int i = 0; i < baseExts.length; i++) {
                extSet.add(baseExts[i]);
            }

            if (preset.isFile()) {
                String txt = readSmallUtf8FileV238(preset);
                if (txt != null && !txt.isEmpty()) {
                    try {
                        JSONObject j = new JSONObject(txt);
                        JSONArray sav = j.optJSONArray("savedFolders");
                        if (sav != null) {
                            for (int i = 0; i < sav.length(); i++) {
                                String d = normDirPathV238(sav.optString(i, ""));
                                if (!d.isEmpty()) savedSet.add(d);
                            }
                        }
                        JSONArray act = j.optJSONArray("activeFolders");
                        if (act != null) {
                            for (int i = 0; i < act.length(); i++) {
                                String d = normDirPathV238(act.optString(i, ""));
                                File df = new File(d);
                                if (df.isDirectory()) {
                                    activeSet.add(d);
                                    savedSet.add(d);
                                }
                            }
                        }
                        if (activeSet.isEmpty()) {
                            String cDir = j.optString("customMusicDir", "");
                            if (cDir != null && !cDir.trim().isEmpty()) {
                                String nd = normDirPathV238(cDir);
                                if (new File(nd).isDirectory()) {
                                    activeSet.add(nd);
                                    savedSet.add(nd);
                                }
                            }
                        }
                        String[] extraKeys = new String[] { "customFormats", "customVideoFormats" };
                        for (int k = 0; k < extraKeys.length; k++) {
                            JSONArray arr = j.optJSONArray(extraKeys[k]);
                            if (arr != null) {
                                for (int i = 0; i < arr.length(); i++) {
                                    String ex = arr.optString(i, "").trim().toLowerCase(Locale.ROOT);
                                    if (!ex.isEmpty()) {
                                        if (!ex.startsWith(".")) ex = "." + ex;
                                        extSet.add(ex);
                                    }
                                }
                            }
                        }
                    } catch (Exception ignored) {}
                }
            }

            if (savedSet.isEmpty()) {
                savedSet.add("/storage/emulated/0/Music");
            }
            if (activeSet.isEmpty()) {
                activeSet.add(savedSet.iterator().next());
            }

            JSONArray savedArr = new JSONArray();
            JSONArray activeArr = new JSONArray();
            JSONObject folderCounts = new JSONObject();

            for (String d : savedSet) {
                savedArr.put(d);
                int count = 0;
                try {
                    File dirFile = new File(d);
                    String[] names = dirFile.list();
                    if (names != null) {
                        for (int i = 0; i < names.length; i++) {
                            String fn = names[i];
                            if (fn == null || fn.isEmpty() || fn.charAt(0) == '.') continue;
                            String low = fn.toLowerCase(Locale.ROOT);
                            if (low.startsWith("temp_")) continue;
                            int dot = low.lastIndexOf('.');
                            if (dot > 0) {
                                String ext = low.substring(dot);
                                if (extSet.contains(ext)) {
                                    count++;
                                }
                            }
                        }
                    }
                } catch (Exception ignored) {}
                folderCounts.put(d, count);
            }

            String currentFolder = "/storage/emulated/0/Music";
            boolean firstAct = true;
            for (String d : activeSet) {
                if (firstAct) {
                    currentFolder = d;
                    firstAct = false;
                }
                activeArr.put(d);
            }

            JSONObject out = new JSONObject();
            out.put("status", "ok");
            out.put("fast_jni", true);
            out.put("saved_folders", savedArr);
            out.put("active_folders", activeArr);
            out.put("current_folder", currentFolder);
            out.put("folder_counts", folderCounts);
            return out.toString();
        } catch (Exception e) {
            return "{\"status\":\"error\"}";
        }
    }

    private static boolean hasJennyRevTrailerV238(File f, long len) {
        if (len <= 88L) return false;
        RandomAccessFile raf = null;
        try {
            raf = new RandomAccessFile(f, "r");
            raf.seek(len - 24L);
            byte[] tail = new byte[24];
            raf.readFully(tail);
            if (tail[0] == 'J' && tail[1] == 'R' && tail[2] == 'E' && tail[3] == 'V' &&
                tail[16] == 'J' && tail[17] == 'E' && tail[18] == 'N' && tail[19] == 'N' &&
                tail[20] == 'Y' && tail[21] == 'V' && tail[22] == '6' && tail[23] == '7') {
                return true;
            }
            return false;
        } catch (Exception e) {
            return false;
        } finally {
            if (raf != null) {
                try { raf.close(); } catch (Exception ignored) {}
            }
        }
    }

    private static boolean hasValidIsoBmffHeaderV240(File f, long len) {
        if (len < 12L) return false;
        RandomAccessFile raf = null;
        try {
            raf = new RandomAccessFile(f, "r");
            byte[] h = new byte[12];
            raf.readFully(h);
            // Reject EBML (Matroska / WebM spoofed as .mp4: 1A 45 DF A3) or RIFF/AVI or OggS
            if ((h[0] & 0xFF) == 0x1A && (h[1] & 0xFF) == 0x45 && (h[2] & 0xFF) == 0xDF && (h[3] & 0xFF) == 0xA3) {
                return false;
            }
            if (h[0] == 'R' && h[1] == 'I' && h[2] == 'F' && h[3] == 'F') return false;
            if (h[0] == 'O' && h[1] == 'g' && h[2] == 'g' && h[3] == 'S') return false;
            // Standard ISO BMFF boxes have 'ftyp', 'moov', 'mdat', 'free', 'wide', 'skip', 'styp' at bytes 4..7
            String box = new String(h, 4, 4, "US-ASCII");
            return "ftyp".equals(box) || "moov".equals(box) || "mdat".equals(box)
                    || "free".equals(box) || "wide".equals(box) || "skip".equals(box) || "styp".equals(box);
        } catch (Exception e) {
            return false;
        } finally {
            if (raf != null) {
                try { raf.close(); } catch (Exception ignored) {}
            }
        }
    }

    private static String guessMediaMimeV238(String lowName) {
        if (lowName.endsWith(".mp3")) return "audio/mpeg";
        if (lowName.endsWith(".flac")) return "audio/flac";
        if (lowName.endsWith(".wav")) return "audio/wav";
        if (lowName.endsWith(".m4a")) return "audio/mp4";
        if (lowName.endsWith(".aac")) return "audio/aac";
        if (lowName.endsWith(".ogg") || lowName.endsWith(".opus")) return "audio/ogg";
        if (lowName.endsWith(".mp4") || lowName.endsWith(".m4v")) return "video/mp4";
        if (lowName.endsWith(".webm")) return "video/webm";
        return null;
    }

    private static Map<String, String> buildCorsMediaHeadersV238(long contentLength, String contentRange, boolean acceptRanges) {
        Map<String, String> h = new HashMap<String, String>();
        h.put("Access-Control-Allow-Origin", "*");
        h.put("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS");
        h.put("Access-Control-Allow-Headers", "Origin, Accept, Content-Type, X-Requested-With, Range, Cache-Control");
        h.put("Access-Control-Expose-Headers", "Content-Length, Content-Range, Accept-Ranges, Content-Type, X-Jenny-Direct");
        h.put("Timing-Allow-Origin", "*");
        h.put("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0");
        h.put("X-Jenny-Direct", "java-disk-v238");
        if (acceptRanges) {
            h.put("Accept-Ranges", "bytes");
        }
        if (contentLength >= 0L) {
            h.put("Content-Length", String.valueOf(contentLength));
        }
        if (contentRange != null && !contentRange.isEmpty()) {
            h.put("Content-Range", contentRange);
        }
        return h;
    }

    private static final class BoundedRandomAccessStreamV238 extends InputStream {
        private final RandomAccessFile raf;
        private long remaining;
        private boolean closed = false;

        BoundedRandomAccessStreamV238(File file, long startOffset, long length) throws IOException {
            this.raf = new RandomAccessFile(file, "r");
            if (startOffset > 0L) {
                this.raf.seek(startOffset);
            }
            this.remaining = length;
        }

        @Override
        public int read() throws IOException {
            if (closed || remaining <= 0L) return -1;
            int b = raf.read();
            if (b >= 0) {
                remaining--;
            } else {
                remaining = 0L;
            }
            return b;
        }

        @Override
        public int read(byte[] buffer, int byteOffset, int byteCount) throws IOException {
            if (closed) return -1;
            if (byteCount == 0) return 0;
            if (remaining <= 0L) return -1;
            int toRead = (int) Math.min((long) byteCount, remaining);
            int n = raf.read(buffer, byteOffset, toRead);
            if (n > 0) {
                remaining -= n;
            } else {
                remaining = 0L;
            }
            return n;
        }

        // [FIX-DIRECT-MEDIA-RANGE-V436] WebView сам спрашивает у потока, сколько в нём байт, и сам пропускает
        // начало при запросе «с середины файла» — для этого потоку нужны available() и быстрый skip().
        @Override
        public int available() throws IOException {
            if (closed || remaining <= 0L) return 0;
            return (int) Math.min(remaining, (long) Integer.MAX_VALUE);
        }

        @Override
        public long skip(long n) throws IOException {
            if (closed || n <= 0L || remaining <= 0L) return 0L;
            long k = Math.min(n, remaining);
            raf.seek(raf.getFilePointer() + k);
            remaining -= k;
            return k;
        }

        @Override
        public void close() throws IOException {
            if (!closed) {
                closed = true;
                remaining = 0L;
                raf.close();
            }
        }
    }

    private static final class JennyDirectMediaWebViewClientV238 extends WebViewClient {
        // [FIX-SPACES-TOP-NAV] защита от повторного перехвата одного и того же адреса подряд
        private static String lastSpacesTopNavUrlV420 = "";
        private static long lastSpacesTopNavTsV420 = 0L;

        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            // [FIX-SPACES-TOP-NAV] Ссылки и кнопки Spaces, открывающие «новое окно» (target=_blank, window.open),
            // загружались вместо самого плеера: сайт занимал весь экран, уже без кук модуля (просил вход заново),
            // и вернуться было нельзя. Теперь такой переход на адреса Spaces отменяется и открывается в окне модуля.
            if (request != null && request.isForMainFrame()) {
                Uri topU = request.getUrl();
                String topHost = (topU != null) ? topU.getHost() : null;
                if (topHost != null && topHost.toLowerCase(Locale.ROOT).matches("(.*\\.)?(spcs|spaces|spac)[a-z0-9-]*\\.[a-z]{2,}")) {
                    String topUrl = topU.toString();
                    if (topUrl.startsWith("http://") || topUrl.startsWith("https://")) {
                        long nowTs = android.os.SystemClock.elapsedRealtime();
                        boolean sameAgain = topUrl.equals(lastSpacesTopNavUrlV420) && (nowTs - lastSpacesTopNavTsV420) < 3000L;
                        lastSpacesTopNavUrlV420 = topUrl;
                        lastSpacesTopNavTsV420 = nowTs;
                        if (!sameAgain) {
                            String escapedTop = topUrl.replace("\\", "\\\\").replace("'", "\\'");
                            view.post(() -> view.evaluateJavascript(
                                "if(window.navigateSpacesFrameV264) window.navigateSpacesFrameV264('" + escapedTop + "', true);",
                                null
                            ));
                        }
                        return true;
                    }
                }
            }
            if (request != null && !request.isForMainFrame()) {
                Uri u = request.getUrl();
                if (u != null) {
                    String host = u.getHost();
                    if (host != null && !"127.0.0.1".equals(host) && !"localhost".equalsIgnoreCase(host)) {
                        String fullUrl = u.toString();
                        if (fullUrl.startsWith("http://") || fullUrl.startsWith("https://")) {
                            String escaped = fullUrl.replace("\\", "\\\\").replace("'", "\\'");
                            view.post(() -> view.evaluateJavascript(
                                "if(window.navigateSpacesFrameV264) window.navigateSpacesFrameV264('" + escaped + "', false);",
                                null
                            ));
                            return true;
                        }
                    }
                }
            }
            return false;
        }

        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            if (request == null) return null;
            Uri uri = request.getUrl();
            if (uri == null) return null;
            String host = uri.getHost();
            if (host == null || (!"127.0.0.1".equals(host) && !"localhost".equalsIgnoreCase(host))) {
                return null;
            }
            String encPath = uri.getEncodedPath();
            if (encPath == null || !encPath.startsWith("/api/media/") || encPath.length() <= 11) {
                return null;
            }
            if (!directMediaEnabledV434) {   // [FIX-DIRECT-MEDIA-SWITCH-V434] отдаёт Python-сервер
                return null;
            }
            String method = request.getMethod();
            if ("OPTIONS".equalsIgnoreCase(method)) {
                Map<String, String> optHeaders = buildCorsMediaHeadersV238(0L, null, true);
                return new WebResourceResponse(
                    "text/plain",
                    "UTF-8",
                    204,
                    "No Content",
                    optHeaders,
                    new ByteArrayInputStream(new byte[0])
                );
            }
            if (!"GET".equalsIgnoreCase(method)) {
                return null;
            }

            String rawRel = encPath.substring(11);
            String filename = Uri.decode(rawRel);
            if (filename == null || filename.isEmpty() || filename.contains("..") || filename.indexOf('/') >= 0 || filename.indexOf('\\') >= 0) {
                return null;
            }

            String low = filename.toLowerCase(Locale.ROOT);
            if (low.endsWith(".xflac")) {
                return null;
            }
            String mime = guessMediaMimeV238(low);
            if (mime == null) {
                return null;
            }

            File matched = null;
            List<String> dirs = getLookupMediaDirsV238();
            for (int i = 0; i < dirs.size(); i++) {
                File cand = new File(dirs.get(i), filename);
                if (cand.isFile() && cand.canRead()) {
                    matched = cand;
                    break;
                }
            }
            if (matched == null) {
                return null;
            }

            long totalLen = matched.length();
            if (totalLen <= 0L) {
                return null;
            }
            // [FIX-DIRECT-MEDIA-2GB-V1] 21.12.2026, на телефоне: видео 5,5 ГБ (.webm) — перемотка на 1:53 висела ~30 с,
            // потом ошибка «data source error», и плеер садился делать копию. WebView узнаёт размер отданного здесь потока
            // через available() — это int, не больше ~2,1 ГБ; любой запрос дальше 2,1 ГБ от начала файла он считает
            // «за пределами» и сразу обрывает (ERR_FAILED, повторы 30 с). Файлы больше 2 ГБ отдаёт Python-сервер — у него
            // Range работает с любого места (замер: 0,013 с на запрос в конце файла 5,5 ГБ).
            if (totalLen >= (long) Integer.MAX_VALUE) {
                return null;
            }

            if ((low.endsWith(".opus") || low.endsWith(".ogg")) && hasJennyRevTrailerV238(matched, totalLen)) {
                return null;
            }
            if ((low.endsWith(".mp4") || low.endsWith(".m4v")) && !hasValidIsoBmffHeaderV240(matched, totalLen)) {
                return null;
            }

            String rangeHeader = null;
            Map<String, String> reqHeaders = request.getRequestHeaders();
            if (reqHeaders != null) {
                rangeHeader = reqHeaders.get("Range");
                if (rangeHeader == null) {
                    for (Map.Entry<String, String> e : reqHeaders.entrySet()) {
                        if (e.getKey() != null && "range".equalsIgnoreCase(e.getKey())) {
                            rangeHeader = e.getValue();
                            break;
                        }
                    }
                }
            }

            try {
                if (rangeHeader != null && rangeHeader.trim().toLowerCase(Locale.ROOT).startsWith("bytes=")) {
                    String spec = rangeHeader.trim().substring(6);
                    int comma = spec.indexOf(',');
                    if (comma >= 0) {
                        spec = spec.substring(0, comma).trim();
                    }
                    int dash = spec.indexOf('-');
                    if (dash >= 0) {
                        String sPart = spec.substring(0, dash).trim();
                        String ePart = spec.substring(dash + 1).trim();
                        long startB;
                        long endB;
                        if (sPart.isEmpty()) {
                            long suffixLen = Long.parseLong(ePart);
                            if (suffixLen <= 0L) suffixLen = 1L;
                            startB = Math.max(0L, totalLen - suffixLen);
                            endB = totalLen - 1L;
                        } else {
                            startB = Long.parseLong(sPart);
                            endB = ePart.isEmpty() ? (totalLen - 1L) : Long.parseLong(ePart);
                            if (endB >= totalLen) endB = totalLen - 1L;
                        }

                        if (startB < 0L || startB >= totalLen || startB > endB) {
                            Map<String, String> errH = buildCorsMediaHeadersV238(0L, "bytes */" + totalLen, true);
                            return new WebResourceResponse(
                                mime,
                                null,
                                416,
                                "Requested Range Not Satisfiable",
                                errH,
                                new ByteArrayInputStream(new byte[0])
                            );
                        }

                        long chunkLen = (endB - startB) + 1L;
                        String cRange = "bytes " + startB + "-" + endB + "/" + totalLen;
                        Map<String, String> partH = buildCorsMediaHeadersV238(chunkLen, cRange, true);
                        // [FIX-DIRECT-MEDIA-RANGE-V436] Сбой на телефоне (17.12.2026): на 3-й/4-й передаче opus/ogg не
                        // запускались вовсе («готов 0, сеть 2», ошибки нет), а mp3 молчал после перемотки. Общее: ломался
                        // любой запрос «с середины файла» (opus делает его сразу — читает конец файла ради длительности;
                        // mp3 — при перемотке). Причина: при таком запросе WebView САМ пропускает в выданном потоке
                        // первые startB байт. Здесь же поток уже начинался с startB — выходило двойное смещение: либо
                        // данные не с того места (тишина), либо пропуск упирался в конец потока (вечное ожидание).
                        // Теперь поток выдаётся с начала файла и до конца запрошенного куска; смещение делает WebView.
                        // Запрос «с нуля» (обычный старт трека) от этого не меняется. Было:
                        //   new BoundedRandomAccessStreamV238(matched, startB, chunkLen)
                        BoundedRandomAccessStreamV238 stream = new BoundedRandomAccessStreamV238(matched, 0L, endB + 1L);
                        directMediaHitsV238.incrementAndGet();
                        return new WebResourceResponse(
                            mime,
                            null,
                            206,
                            "Partial Content",
                            partH,
                            stream
                        );
                    }
                }

                Map<String, String> okH = buildCorsMediaHeadersV238(totalLen, null, true);
                BoundedRandomAccessStreamV238 fullStream = new BoundedRandomAccessStreamV238(matched, 0L, totalLen);
                directMediaHitsV238.incrementAndGet();
                return new WebResourceResponse(
                    mime,
                    null,
                    200,
                    "OK",
                    okH,
                    fullStream
                );
            } catch (Exception e) {
                return null;
            }
        }
    }
    // === END JENNY_V238_DIRECT_MEDIA_CLIENT ===

    // [FIX-WEBVIEW-SELECT-V1] см. создание webView: подставить текущий экран в «переходник» страницы
    private void attachWebViewToThisActivityV1() {
        try {
            if (webView != null && webView.getContext() instanceof android.content.MutableContextWrapper) {
                ((android.content.MutableContextWrapper) webView.getContext()).setBaseContext(this);
            }
        } catch (Exception ignored) {}
    }

    @Override
    protected void onDestroy() {
        // [FIX-WEBVIEW-SELECT-V1] экран закрывается — страница (она живёт дольше экрана) снова на контексте приложения
        try {
            if (webView != null && webView.getContext() instanceof android.content.MutableContextWrapper) {
                android.content.MutableContextWrapper w = (android.content.MutableContextWrapper) webView.getContext();
                if (w.getBaseContext() == this) w.setBaseContext(getApplicationContext());
            }
        } catch (Exception ignored) {}
        super.onDestroy();
    }
}
