/* [JENNY-FILE-INFO] ui_header_v427.js
 * Что здесь:
 *   [FIX-KILL-ALL-GENERIC-V427]  «Вырубить все модули» гасит ВСЕ модули — нынешние и будущие.
 *   [FIX-SEARCH-FILL-V427]       Строка поиска занимает всё свободное место ряда; пересчёт один раз по событию.
 *   [FIX-YT-SLOT-TOGGLE-V427]    Галочка в настройках «показывать кнопку загрузчика YouTube (YT)».
 * Загрузка: последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 * Карта всех файлов: FILES.md в корне репозитория.
 */
;(function installHeaderV427() {
    if (window._headerV427Installed) return;
    window._headerV427Installed = true;

    function inheritMarks(wrapper, prev) {
        try { Object.keys(prev).forEach(function(k) { if (!(k in wrapper)) wrapper[k] = prev[k]; }); } catch (e) {}
        return wrapper;
    }
    // Обернуть функцию один раз; если старый модуль позже подменит её своей версией — обернём снова.
    function wrapFn(name, makeWrapper) {
        var cur = window[name];
        if (typeof cur !== 'function' || cur._wrappedV427) return;
        var w = makeWrapper(cur);
        w._wrappedV427 = true;
        window[name] = inheritMarks(w, cur);
    }

    /* =====================================================================================
     * [FIX-KILL-ALL-GENERIC-V427]
     * Причина: старая killAllSourceModulesV94 (ui_sources.js) гасит модули по списку, вписанному
     * вручную. В списке нет Spaces, «умной» загрузки YouTube, окна трекеров — и не будет ничего,
     * что добавится позже. Здесь поверх старой функции работает общее правило:
     *   1) любой звук, созданный модулями через new Audio(...), запоминается и глушится;
     *   2) любое окно с именем вида jenny…Modal…, которое НЕ входит в список собственных окон
     *      плеера (OWN_WINDOWS ниже), считается модулем и выгружается;
     *   3) новый модуль может дописать свою остановку в window.JENNY_MODULE_KILL_HOOKS_V427.
     * Новое окно плеера (не модуль) нужно добавить в OWN_WINDOWS, иначе рубильник его закроет.
     * ===================================================================================== */
    var OWN_WINDOWS = /^jenny(Onboarding|BatchWaveMeta|CreatePl|FolderManager|Help|ImpFolder|IslandImagePicker|MetaEditor|PlEye|PlSort|QuickColor|ThemeFiles|TrackToPl|NavSheet|Export)/;

    window.JENNY_MODULE_KILL_HOOKS_V427 = window.JENNY_MODULE_KILL_HOOKS_V427 || [];
    window._moduleAudiosV427 = window._moduleAudiosV427 || [];

    // Все new Audio() в приложении создают только модули-источники (радио, OST, SoundCloud, торрент, YouTube).
    (function patchAudioCtor() {
        var Orig = window.Audio;
        if (typeof Orig !== 'function' || Orig._patchedV427) return;
        var Patched = function(src) {
            var a = arguments.length ? new Orig(src) : new Orig();
            try {
                var reg = window._moduleAudiosV427;
                if (reg.length > 60) {
                    window._moduleAudiosV427 = reg = reg.filter(function(x) { return x && !x.paused; });
                }
                reg.push(a);
            } catch (e) {}
            return a;
        };
        Patched.prototype = Orig.prototype;
        Patched._patchedV427 = true;
        window.Audio = Patched;
    })();

    window.isModuleWindowV427 = function(el) {
        if (!el || !el.id || el.tagName === 'STYLE' || el.tagName === 'SCRIPT') return false;
        if (!/^jenny[A-Za-z0-9]*Modal/.test(el.id)) return false;
        if (OWN_WINDOWS.test(el.id)) return false;
        if (el.classList && (el.classList.contains('modal-overlay') || el.classList.contains('exp-modal-backdrop-v69'))) return false;
        return true;
    };

    window.sweepAllModulesV427 = function() {
        var report = { hooks: 0, audios: 0, media: 0, windows: [] };

        (window.JENNY_MODULE_KILL_HOOKS_V427 || []).forEach(function(fn) {
            try { if (typeof fn === 'function') { fn(); report.hooks++; } } catch (e) {}
        });

        // звук модулей, созданный через new Audio()
        (window._moduleAudiosV427 || []).forEach(function(a) {
            if (!a) return;
            try {
                var wasLive = !a.paused || Boolean(a.currentSrc);
                a.pause();
                if (typeof window.releaseDetachedAudioSocketV243 === 'function') {
                    window.releaseDetachedAudioSocketV243(a);
                } else {
                    a.removeAttribute('src'); a.load();
                }
                if (wasLive) report.audios++;
            } catch (e) {}
        });
        window._moduleAudiosV427 = [];

        // окна модулей: глушим их плееры и встроенные страницы, затем выгружаем окно
        Array.prototype.slice.call(document.querySelectorAll('[id^="jenny"]')).forEach(function(el) {
            if (!window.isModuleWindowV427(el)) return;
            try {
                Array.prototype.slice.call(el.querySelectorAll('audio, video')).forEach(function(m) {
                    try { m.pause(); m.removeAttribute('src'); m.load(); report.media++; } catch (e) {}
                });
                Array.prototype.slice.call(el.querySelectorAll('iframe')).forEach(function(f) {
                    try { f.src = 'about:blank'; } catch (e) {}
                });
            } catch (e) {}
            report.windows.push(el.id);
            try { el.remove(); } catch (e) {}
        });

        // значки-индикаторы на кнопках модулей в шапке — по каталогу, а не по вписанному списку
        (window.SOURCES_CATALOG_V91 || []).forEach(function(s) {
            if (s && s.id && typeof window.applyHeaderIconBadgeV99 === 'function') {
                try { window.applyHeaderIconBadgeV99(s.id, ''); } catch (e) {}
            }
        });

        // кнопка и список закачек YouTube рядом с поиском
        window._ytMinimizedHasSessionV259 = false;
        var ytDrop = document.getElementById('jennyYtDownloadsDropdownV259');
        if (ytDrop) ytDrop.style.display = 'none';
        window._ytDropdownExpandedV259 = false;
        var ytBtn = document.getElementById('jennyYtSearchSlotBtnV259');
        if (ytBtn) ytBtn.style.display = 'none';

        if (typeof window.updateKillAllSourcesButtonStatusV237 === 'function') {
            try { window.updateKillAllSourcesButtonStatusV237(); } catch (e) {}
        }
        window._lastModuleSweepV427 = report;
        if (typeof window.recalcSearchWidthV427 === 'function') window.recalcSearchWidthV427('kill-all');
        return report;
    };

    function installKillAllWrapper() {
        wrapFn('killAllSourceModulesV94', function(prev) {
            return async function(ev) {
                var r;
                try { r = await prev.apply(this, arguments); } catch (e) {}
                try { window.sweepAllModulesV427(); } catch (e) {}
                return r;
            };
        });
        // счётчик «В фоне: N» на кнопке — тоже по общему правилу
        wrapFn('computeSourcesActiveStatusLabelV237', function(prev) {
            return function() {
                var base = prev.apply(this, arguments);
                try {
                    var n = Array.prototype.slice.call(document.querySelectorAll('[id^="jenny"]'))
                        .filter(window.isModuleWindowV427).length;
                    var live = (window._moduleAudiosV427 || []).some(function(a) { return a && !a.paused; });
                    if (n > 0 || live || /АКТИВЕН/.test(base)) {
                        return 'В фоне: ' + n + ((live || /АКТИВЕН/.test(base)) ? ' • 🔊 АКТИВЕН' : '');
                    }
                } catch (e) {}
                return base;
            };
        });
    }

    /* =====================================================================================
     * [FIX-SEARCH-FILL-V427]
     * Строка поиска растягивается на всё свободное место ряда. Никакого постоянного слежения:
     * ширина считается ОДИН раз, когда случилось событие, меняющее ряд:
     *   кнопка языка убежала/уползла в настройки; кнопка обновления переехала к поиску;
     *   кнопка YT появилась/исчезла; открылось/закрылось окно настроек; изменился счётчик
     *   (кнопка стала шире/уже); повернули экран.
     * Причина правки: после ухода кнопки языка рядом с поиском оставалось пустое место —
     * спрятанная (прозрачная) кнопка и сам «карман» справа продолжали занимать ширину.
     * ===================================================================================== */
    var st = document.createElement('style');
    st.id = 'jennyStyleHeaderV427';
    st.textContent = [
        // [FIX-SEARCH-FILL-V428] Проверено в настоящем браузере 16.12.2026: убежавшая кнопка языка остаётся в ряду
        // невидимой (opacity 0), но занимает 67 px, потому что правило '#searchRightSlotV235 #mainLangToggleBtn
        // { display: inline-flex !important }' (ui_styles.js) сильнее и обычного display:none, и простого класса.
        // Поэтому селектор здесь нарочно «тяжёлый» (два id + класс) — он должен перевесить то правило.
        '#searchRightSlotV235 #mainLangToggleBtn.jenny-phantom-collapsed-v427,',
        '.jenny-search-wrap-v73 #searchRightSlotV235.jenny-phantom-collapsed-v427,',
        '.jenny-search-wrap-v73 #searchRightSlotV235 .jenny-phantom-collapsed-v427,',
        '.jenny-phantom-collapsed-v427 { display: none !important; }',
        'body.jenny-yt-slot-off-v427 #jennyYtSearchSlotBtnV259,',
        'body.jenny-yt-slot-off-v427 #jennyYtDownloadsDropdownV259 { display: none !important; }'
    ].join('\n');
    document.head.appendChild(st);

    function px(v) { var n = parseFloat(v); return isFinite(n) ? n : 0; }
    function outerW(el, cs) { return el.offsetWidth + px(cs.marginLeft) + px(cs.marginRight); }

    // Дети ряда, которые реально занимают место; заодно схлопывает «призраков» (прозрачные, но широкие).
    function flowChildren(parent, skip, phantoms) {
        var out = [];
        Array.prototype.slice.call(parent.children).forEach(function(ch) {
            if (ch === skip) return;
            ch.classList.remove('jenny-phantom-collapsed-v427');
            var cs = getComputedStyle(ch);
            if (cs.display === 'none' || cs.position === 'absolute' || cs.position === 'fixed') return;
            if ((cs.opacity === '0' || cs.visibility === 'hidden') && ch.offsetWidth > 0) {
                ch.classList.add('jenny-phantom-collapsed-v427');
                phantoms.push(ch.id || ch.className);
                return;
            }
            out.push({ el: ch, cs: cs });
        });
        return out;
    }

    window.recalcSearchWidthNowV427 = function(reason) {
        var inp = document.getElementById('trackSearchInput');
        if (!inp || !inp.parentElement) return null;
        var row = inp.parentElement;
        var info = { reason: reason || '', ts: Date.now(), phantoms: [] };
        if (getComputedStyle(inp).display === 'none') {
            info.skipped = 'search hidden';
            window._searchWidthLastV427 = info;
            return info;
        }
        var rowCs = getComputedStyle(row);
        if (rowCs.display.indexOf('flex') === -1) {       // ряд ещё не собран старым кодом
            info.skipped = 'row not flex';
            window._searchWidthLastV427 = info;
            return info;
        }

        // 1. «Карман» справа: ровно по своим видимым кнопкам, без запаса
        var slotEmpty = false;
        var slot = document.getElementById('searchRightSlotV235');
        if (slot && slot.parentElement === row) {
            var kids = flowChildren(slot, null, info.phantoms);
            slotEmpty = !kids.length;
            if (!slotEmpty) {
                slot.style.setProperty('flex', '0 0 auto', 'important');
                slot.style.setProperty('width', 'auto', 'important');
                slot.style.setProperty('min-width', '0', 'important');
            }
        }

        // 2. Сколько места занимают соседи поиска
        var sibs = flowChildren(row, inp, info.phantoms).filter(function(s) {
            return !(s.el === slot && slotEmpty);
        });
        // пустой карман не должен держать зазор рядом с поиском
        if (slot && slotEmpty) slot.classList.add('jenny-phantom-collapsed-v427');
        var gap = px(rowCs.columnGap || rowCs.gap);
        var others = 0;
        sibs.forEach(function(s) { others += outerW(s.el, s.cs); });
        var inner = row.clientWidth - px(rowCs.paddingLeft) - px(rowCs.paddingRight);
        var inCs = getComputedStyle(inp);
        var w = Math.floor(inner - others - gap * sibs.length - px(inCs.marginLeft) - px(inCs.marginRight));

        info.rowWidth = inner; info.neighbours = Math.round(others); info.gap = gap; info.searchWidth = w;
        if (w >= 80) {
            // основа = посчитанная ширина; сжиматься можно (если сосед вдруг вырос), пустоты не остаётся
            inp.style.setProperty('flex', '1 1 ' + w + 'px', 'important');
            inp.style.setProperty('width', w + 'px', 'important');
            inp.style.setProperty('max-width', 'none', 'important');
            inp.style.setProperty('min-width', '0', 'important');
        } else {
            ['flex', 'width', 'max-width', 'min-width'].forEach(function(p) { inp.style.removeProperty(p); });
            info.skipped = 'too narrow, left to flex';
        }
        info.slotWidth = slot ? slot.offsetWidth : 0;
        window._searchWidthLastV427 = info;       // видно в chrome://inspect
        return info;
    };

    // Одно событие → один пересчёт (после того как страница перерисуется). delayMs — если событие с анимацией.
    var pending = {};
    window.recalcSearchWidthV427 = function(reason, delayMs) {
        var key = String(delayMs || 0);
        if (pending[key]) clearTimeout(pending[key]);
        pending[key] = setTimeout(function() {
            pending[key] = null;
            try { window.recalcSearchWidthNowV427(reason); } catch (e) {}
        }, Math.max(30, delayMs || 0));
    };

    function ytBtnShown() {
        var b = document.getElementById('jennyYtSearchSlotBtnV259');
        return Boolean(b && b.isConnected && getComputedStyle(b).display !== 'none');
    }
    function slotWidth() {
        var s = document.getElementById('searchRightSlotV235');
        return s ? s.offsetWidth : 0;
    }
    function afterCall(name, reason, delays) {
        wrapFn(name, function(prev) {
            return function() {
                var r = prev.apply(this, arguments);
                (delays || [0]).forEach(function(d) { window.recalcSearchWidthV427(reason, d); });
                return r;
            };
        });
    }
    // пересчёт только если событие действительно изменило ряд
    function afterCallIfChanged(name, reason, probe) {
        wrapFn(name, function(prev) {
            return function() {
                var before = probe();
                var r = prev.apply(this, arguments);
                var check = function() { if (probe() !== before) window.recalcSearchWidthV427(reason); };
                if (r && typeof r.then === 'function') { r.then(check, check); } else { check(); }
                return r;
            };
        });
    }

    function installSearchHooks() {
        // кнопка языка убегает / уползает / встаёт в настройки (анимация ~1–3 с: считаем сразу и по окончании)
        afterCall('runAwayLangBadgeToSettings', 'lang-run', [0, 3200]);
        afterCall('crawlAwayLangBadgeToSettings', 'lang-crawl', [0, 3200]);
        afterCall('dockLangBadgeIntoOpenSettingsV39', 'lang-dock', [0]);
        // кнопка обновления переезжает из нижнего ряда к поиску (появляется через 380 мс + анимация)
        afterCall('relocateRefreshButtonsToSearchSlotAnimatedV235', 'refresh-moved', [450, 900]);
        // открытие/закрытие настроек прячет и возвращает поиск
        afterCall('updateTopSearchOrMonitorBar', 'top-bar', [0]);
        // кнопка YT появилась / исчезла
        afterCallIfChanged('renderYtDownloadsListUIV259', 'yt-button', ytBtnShown);
        afterCallIfChanged('minimizeYoutubeStudioToSearchSlotV259', 'yt-button', ytBtnShown);
        // счётчик на кнопке обновления стал длиннее/короче
        afterCallIfChanged('syncContextRefreshCounterV242', 'counter', slotWidth);
    }

    // поворот экрана / смена размера окна
    window.addEventListener('orientationchange', function() { window.recalcSearchWidthV427('rotate', 350); });
    window.addEventListener('resize', function() { window.recalcSearchWidthV427('resize', 180); });

    /* =====================================================================================
     * [FIX-YT-SLOT-TOGGLE-V427]
     * Галочка в настройках: показывать ли кнопку загрузчика YouTube (📥 YT) рядом с поиском.
     * По умолчанию включена; выбор запоминается и переживает перезапуск.
     * ===================================================================================== */
    var YT_KEY = 'jenny_show_yt_slot_btn_v427';
    window.isYtSlotButtonEnabledV427 = function() {
        try {
            var v = localStorage.getItem(YT_KEY);
            if (v === '0') return false;
            if (v === '1') return true;
        } catch (e) {}
        return !(window.appConfig && window.appConfig.showYtSlotBtnV427 === false);
    };
    function applyYtSlotSetting() {
        var on = window.isYtSlotButtonEnabledV427();
        if (document.body) document.body.classList.toggle('jenny-yt-slot-off-v427', !on);
        var cb = document.getElementById('cfg_showYtSlotBtnV427');
        if (cb && cb.checked !== on) cb.checked = on;
        if (!on) window._ytDropdownExpandedV259 = false;
    }
    window.onToggleYtSlotButtonV427 = function(checked, ev) {
        var on = Boolean(checked);
        window.appConfig = window.appConfig || {};
        window.appConfig.showYtSlotBtnV427 = on;
        try {
            localStorage.setItem(YT_KEY, on ? '1' : '0');
            localStorage.setItem('ytm_config', JSON.stringify(window.appConfig));
        } catch (e) {}
        applyYtSlotSetting();
        window.recalcSearchWidthV427('yt-setting');
        if (typeof window.showToast === 'function') {
            window.showToast(on ? '📥 Кнопка загрузчика YouTube будет показываться рядом с поиском'
                                : '📥 Кнопка загрузчика YouTube скрыта (закачки продолжают работать)', ev);
        }
    };
    function ensureYtSettingRow() {
        if (document.getElementById('row_showYtSlotBtnV427')) { applyYtSlotSetting(); return; }
        var anchor = document.getElementById('row_enableSpacesPluginV264') || document.getElementById('row_autoResumeDownloadsV264');
        if (!anchor || !anchor.parentElement) return;
        var row = document.createElement('div');
        row.className = 'setting-row';
        row.id = 'row_showYtSlotBtnV427';
        row.style.cssText = 'border:none; padding-bottom:10px; background:var(--bg-setting-box); padding:10px; border-radius:6px; margin-bottom:15px; border-left:3px solid #ff5555;';
        row.innerHTML = '<label class="toggle-label" style="color:#e6edf3; font-weight:bold;">' +
            '<input type="checkbox" id="cfg_showYtSlotBtnV427" onchange="if(window.onToggleYtSlotButtonV427) window.onToggleYtSlotButtonV427(this.checked, event)"> ' +
            '📥 Показывать кнопку загрузчика YouTube (YT) рядом с поиском</label>';
        anchor.style.marginBottom = '10px';
        anchor.insertAdjacentElement('afterend', row);
        applyYtSlotSetting();
    }

    // ---------- запуск ----------
    // Старые модули доопределяют функции на своих таймерах после загрузки, поэтому обёртки
    // ставятся несколько раз в первые секунды (каждая функция оборачивается только один раз).
    function installAll(tag) {
        try { installKillAllWrapper(); } catch (e) {}
        try { installSearchHooks(); } catch (e) {}
        try { ensureYtSettingRow(); } catch (e) {}
        window.recalcSearchWidthV427('start-' + tag);
    }
    installAll('0');
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function() { installAll('dom'); });
    }
    [600, 2000, 5000, 12000].forEach(function(ms) { setTimeout(function() { installAll(ms); }, ms); });
})();

// [FIX-KILL-ALL-SAVE-V1] Дополнение к рубильнику «выключить все модули» (см. killall_routes.py):
//   — Spaces выгружается полностью (окно уже убирает общее правило выше, а слушатель сообщений страницы
//     оставался в памяти — снимаем его штатной unloadSpacesPluginResourcesV264);
//   — после выключения — сводка: что сохранено и что поставлено на паузу (запись радио, торренты, YouTube).
(function installKillAllSaveReportV1() {
    if (window._killAllSaveReportV1) return;
    window._killAllSaveReportV1 = true;
    window.JENNY_MODULE_KILL_HOOKS_V427 = window.JENNY_MODULE_KILL_HOOKS_V427 || [];
    // сколько окон модулей было до нажатия (то же правило, что у надписи «В фоне: N» на кнопке)
    document.addEventListener('click', function(ev) {
        try {
            var b = ev.target && ev.target.closest && ev.target.closest('#btnKillAllSourcesV94, [onclick*="killAllSourceModulesV94"]');
            if (!b) return;
            window._killAllWinCountV1 = Array.prototype.slice.call(document.querySelectorAll('[id^="jenny"]'))
                .filter(window.isModuleWindowV427).length;
        } catch (e) {}
    }, true);
    window.JENNY_MODULE_KILL_HOOKS_V427.push(function spacesUnloadV1() {
        if (typeof window.unloadSpacesPluginResourcesV264 === 'function') window.unloadSpacesPluginResourcesV264();
    });
    window.JENNY_MODULE_KILL_HOOKS_V427.push(function killAllReportV1() {
        setTimeout(function() {
            fetch('/api/sources/kill_all_last').then(function(r) { return r.json(); }).then(function(d) {
                var r = d && d.report;
                if (!r) return;
                var parts = [];
                if (r.radio_saved) parts.push('📻 запись сохранена: ' + r.radio_saved);
                if (r.radio_error) parts.push('📻 запись не сохранилась: ' + r.radio_error);
                if (r.torrents_paused && r.torrents_paused.length) parts.push('🧲 на паузе: ' + r.torrents_paused.length + ' (' + r.torrents_paused.slice(0, 2).join(', ') + (r.torrents_paused.length > 2 ? '…' : '') + ')');
                if (r.youtube_paused) parts.push('▶️ YouTube на паузе — «Докачать» продолжит');
                // [FIX-KILL-ALL-SAVE-V1] было «выгружено фоновых программ: N» — пользователь сравнил с «В фоне: 6» на
                // кнопке (это ОКНА модулей) и увидел 3 (это процессы сервера). Теперь обе цифры подписаны отдельно.
                var nWin = window._killAllWinCountV1;
                if (typeof nWin === 'number') parts.push('🗂 закрыто окон модулей: ' + nWin);
                if (r.processes_unloaded) {
                    var sv = [];
                    if (r.torrent_engine_unloaded) sv.push('движок торрентов');
                    if (r.search_cores_unloaded) sv.push('ядер поиска: ' + r.search_cores_unloaded);
                    parts.push('🧹 выгружено из памяти: ' + (sv.length ? sv.join(', ') : r.processes_unloaded));
                }
                if (parts.length && typeof window.showToast === 'function') window.showToast('⏻ ' + parts.join(' • '));
            }).catch(function() {});
        }, 400);
    });
})();
