/* [JENNY-FILE-INFO] ui_listtree_v446.js
 * Что здесь: [FIX-LIST-TREE-V446] Кнопка справа от строки поиска и окно «Списки» — все списки воспроизведения
 *            и их подсписки одним раскрывающимся деревом, как в редакторе реестра.
 * Загрузка:  последний модуль в JENNY_BUNDLE_PLAYER (player.py).
 *
 * Причина (сообщение пользователя 17.12.2026): «справа от строки поиска вставить полноценное окно со списками
 *   воспроизведения и подсписками, раскрывающимися деревом как редактор реестра. Корня два: аудио и видео.
 *   Соответствует пунктам "Все" и "Видео" сейчас».
 * Как устроены списки в плеере (ui_playlist.js) и что показывает дерево:
 *   🎵 Аудио  = вкладка «Все» (all)
 *      ├ 🎼 Все треки            = сами треки вкладки «Все»
 *      ├ ❤️ Избранное            = вкладка fav
 *      ├ 🎤 По артистам           = вкладка artists; подсписки — артисты (selectedArtistV71)
 *      ├ 💿 По альбомам           = вкладка albums;  подсписки — альбомы (selectedAlbumV71)
 *      ├ 🏷️ По тегам              = вкладка tags;    подсписки — теги (selectedTagV74)
 *      └ 🎶 свои плейлисты        = appConfig.customPlaylistsV71
 *   🎬 Видео  = вкладка videos
 *      ├ 🎞️ Все видео            = сами видео вкладки
 *      └ ❤️ Избранное            = вкладка fav в режиме «видео» (_favSubTabV216; у «Аудио» — в режиме «аудио»)
 *   Других подсписков у видео в плеере нет (collectActiveSubGroupsV73('videos') отдаёт артистов музыки —
 *   это не подсписки видео, поэтому в дерево они не выводятся).
 *   Дерево ничего не хранит само: названия, счётчики и подсписки каждый раз берутся у тех же функций, что
 *   рисуют полоску вкладок (getAllPlaylistTabsV71, getTrackCountForTabV71, collectActiveSubGroupsV73).
 * [FIX-LIST-TREE-TRACKS-V450] Правки по сообщению пользователя (17.12.2026, вечер):
 *   «нужно сделать >>> такие стрелочки … вместо одной маленькой. Затем поменять нажатие на неё и нажатие на
 *   строку … нажатие на строку должно разворачивать её, а стрелочка — открывать сам экран плеера с выбранным
 *   плейлистом. Далее: названия плейлистов не должны быть в этом окне конечными, оно должно содержать списки
 *   самих треков. Тап по треку так же разворачивает в плеере материнский список … он там так же должен быть
 *   выделен. Ну и перематывать список к выбранному треку, и трек пусть подсвечивается так же, как при
 *   удержании главной плей/паузы. Если человек успеет ткнуть на другой трек быстрее, чем закончится анимация
 *   прошлого, — та должна отменяться».
 * [FIX-LIST-TREE-PLAY-V451] Уточнение пользователя (17.12.2026): «сделай, чтоб начинало играть»; «приведи окно к
 *   виду и габаритам других модулей … чтоб видна была шапка с модулями и названием вверху, а внизу бар с
 *   прогрессом и кнопками». Нажатие на трек теперь ещё и запускает его — нажатием на кнопку «играть» в его
 *   строке главного списка (тот же путь, что и палец: handleTrackPlayBtn, годится и для видео). Если этот
 *   трек уже играет, он не трогается (иначе та же кнопка поставила бы его на паузу). Окно стоит между шапкой
 *   и нижней декой по тем же переменным --jenny-module-top / --jenny-module-bottom, что и окна торрента,
 *   радио, YouTube и др. (правило «Единый размер всех окон модулей» в ui_styles.js).
 * Как пользоваться:
 *   - нажатие на строку списка разворачивает/сворачивает её (было: открывало список в плеере);
 *   - стрелка >>> слева открывает этот список на главном экране плеера (тем же входом, что и нажатие на
 *     вкладку под поиском: selectPlaylistTabV71; там же он и выделен) и прячет окно (было: ▸ разворачивала);
 *   - внутри каждого списка и подсписка видны его треки; нажатие на трек открывает в плеере его список,
 *     прокручивает к треку и подсвечивает его той же рамкой, что и удержание кнопки плей/пауза
 *     (классы jenny-hold-locate-audio-v235 / -video-v235) и запускает его.
 *     Новое нажатие отменяет прошлую подсветку и её таймеры сразу;
 *   - в одной ветке показывается не больше 1500 строк (дальше — строка «… ещё N»): страница с десятками
 *     тысяч строк на телефоне тормозит.
 *   Раскрытые ветки запоминаются (localStorage jenny_list_tree_open_v446). В дереве видны и те вкладки,
 *   которые скрыты «глазом» в полоске.
 * Проверено на стенде (headless Chromium, подставной список треков): кнопка, раскрытие, выбор списка и
 *   подсписка стрелкой >>>, раскрытие нажатием на строку, треки внутри списков, переход к треку с подсветкой
 *   и отмена прошлой подсветки, счётчики, ширина строки поиска. НЕ проверено: на телефоне с настоящей библиотекой и видео.
 */
;(function() {
    if (window._jennyListTreeV446Installed) return;
    window._jennyListTreeV446Installed = true;

    var MODAL_ID = 'jennyListTreeModalV446', BTN_ID = 'btnListTreeV446', OPEN_KEY = 'jenny_list_tree_open_v446';
    var SUB_PROP = { artists: 'selectedArtistV71', albums: 'selectedAlbumV71', tags: 'selectedTagV74' };
    var AUDIO_BRANCH_ICONS = { fav: '❤️', artists: '🎤', albums: '💿', tags: '🏷️' };
    var SUB_ICONS = { artists: '👤', albums: '📀', tags: '🔖' };
    var MAX_CHILDREN = 1500;
    var openMap = { audio: true, video: true };

    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }
    function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    try {
        var saved = JSON.parse(localStorage.getItem(OPEN_KEY) || 'null');
        if (saved && typeof saved === 'object') openMap = saved;
    } catch (e) {}
    function saveOpen() { try { localStorage.setItem(OPEN_KEY, JSON.stringify(openMap)); } catch (e) {} }

    function isVideo(fn) { try { return typeof window.isVideoFileNameV130 === 'function' && Boolean(window.isVideoFileNameV130(fn)); } catch (e) { return false; } }
    function allowed(fn) { try { return typeof window.isTrackAllowedByFormatSlots !== 'function' || Boolean(window.isTrackAllowedByFormatSlots(fn)); } catch (e) { return true; } }
    function sorted(arr, tabId) {
        try { if (typeof window.sortTrackArrayForTabV71 === 'function') return window.sortTrackArrayForTabV71(arr, tabId) || arr; } catch (e) {}
        return arr;
    }
    function allAudio() {
        try {
            var all = (window.lastData && window.lastData.all_tracks) || [];
            var ok = (typeof window.isAudioTrackAllowedByFormatSlotsV150 === 'function') ? window.isAudioTrackAllowedByFormatSlotsV150 : allowed;
            return sorted(all.filter(function(fn) { return !isVideo(fn) && ok(fn); }), 'all');
        } catch (e) { return []; }
    }
    function allVideo() {
        try {
            var items = (typeof window.getFilteredVideoItemsV150 === 'function') ? window.getFilteredVideoItemsV150() : [];
            return items.map(function(it) { return it && it.name; }).filter(Boolean);
        } catch (e) { return []; }
    }
    function favTracks(video) {
        try { return (window.favorites || []).filter(function(fn) { return isVideo(fn) === video && (video || allowed(fn)); }); } catch (e) { return []; }
    }
    function groupsOf(tabId) {
        try {
            var g = (typeof window.collectActiveSubGroupsV73 === 'function') ? window.collectActiveSubGroupsV73(tabId) : null;
            return (g && typeof g === 'object') ? g : {};
        } catch (e) { return {}; }
    }
    function count(tabId) { try { return Number(window.getTrackCountForTabV71(tabId)) || 0; } catch (e) { return 0; } }
    function tabs() { try { return window.getAllPlaylistTabsV71() || []; } catch (e) { return []; } }

    // Узел: { key, icon, name, n, tab, sub, favMode, kids() } — список; { track, parent } — трек.
    function trackKids(listNode, getTracks) {
        return function() {
            var arr = getTracks() || [];
            var out = arr.slice(0, MAX_CHILDREN).map(function(fn) { return { track: fn, parent: listNode }; });
            if (arr.length > MAX_CHILDREN) out.push({ more: arr.length - MAX_CHILDREN });
            return out;
        };
    }
    function listNode(o, getTracks) {
        o.kids = trackKids(o, getTracks);
        return o;
    }
    function buildModel() {
        var all = tabs(), byId = {};
        all.forEach(function(t) { byId[t.id] = t; });

        var audio = { key: 'audio', icon: '🎵', name: tr('Аудио', 'Audio'), n: count('all'), tab: 'all', root: true };
        var audioKids = [];
        audioKids.push(listNode({ key: 'a:all', icon: '🎼', name: tr('Все треки', 'All tracks'), n: count('all'), tab: 'all' }, allAudio));
        if (byId.fav) {
            audioKids.push(listNode({ key: 'a:fav', icon: AUDIO_BRANCH_ICONS.fav, name: byId.fav.name, n: favTracks(false).length, tab: 'fav', favMode: 'audio' },
                                    function() { return favTracks(false); }));
        }
        ['artists', 'albums', 'tags'].forEach(function(id) {
            if (!byId[id]) return;
            var branch = { key: 'a:' + id, icon: AUDIO_BRANCH_ICONS[id], name: byId[id].name, n: count(id), tab: id };
            branch.kids = function() {
                var g = groupsOf(id);
                var names = Object.keys(g).sort(function(a, b) { return a.toLowerCase().localeCompare(b.toLowerCase()); });
                var out = names.slice(0, MAX_CHILDREN).map(function(name) {
                    var arr = Array.isArray(g[name]) ? g[name] : [];
                    return listNode({ key: 's:' + id + ':' + name, icon: SUB_ICONS[id], name: name, n: arr.length, tab: id, sub: name },
                                    function() { return sorted(arr, id); });
                });
                if (names.length > MAX_CHILDREN) out.push({ more: names.length - MAX_CHILDREN });
                return out;
            };
            audioKids.push(branch);
        });
        all.forEach(function(t) {
            if (t.isBuiltin) return;
            audioKids.push(listNode({ key: 'p:' + t.id, icon: t.icon || '🎶', name: t.name, n: count(t.id), tab: t.id }, function() {
                var pl = t.plObj || {};
                return sorted((Array.isArray(pl.tracks) ? pl.tracks : []).filter(allowed), t.id);
            }));
        });
        audio.kids = function() { return audioKids; };

        var model = [audio];
        if (byId.videos) {
            var video = { key: 'video', icon: '🎬', name: tr('Видео', 'Video'), n: count('videos'), tab: 'videos', root: true };
            var videoKids = [listNode({ key: 'v:all', icon: '🎞️', name: tr('Все видео', 'All videos'), n: count('videos'), tab: 'videos' }, allVideo)];
            if (byId.fav) {
                videoKids.push(listNode({ key: 'v:fav', icon: '❤️', name: byId.fav.name, n: favTracks(true).length, tab: 'fav', favMode: 'video' },
                                        function() { return favTracks(true); }));
            }
            video.kids = function() { return videoKids; };
            model.push(video);
        }
        return model;
    }
    function isCurrent(node) {
        if (node.root || node.track !== undefined || node.more !== undefined) return false;
        var cur = window.activePlaylistTabV71 || 'all';
        if (node.tab !== cur) return false;
        if (node.favMode) return (window._favSubTabV216 || 'audio') === node.favMode;
        var prop = SUB_PROP[node.tab];
        if (node.sub !== undefined) return Boolean(prop) && window[prop] === node.sub;
        return !prop || !window[prop];
    }

    var STICKY_H = 38;      // [FIX-LIST-TREE-STICKY-V453] высота прилипшей строки каталога, px
    function rowHtml(node, depth, path) {
        var pad = 4 + depth * 16;
        if (node.more !== undefined) {
            return '<div class="jlt-empty-v446" style="padding-left:' + (pad + 46) + 'px;">… ' + tr('ещё', 'more') + ' ' + node.more + '</div>';
        }
        if (node.track !== undefined) {
            return '<div class="jlt-row-v446 jlt-track-v446" style="padding-left:' + (pad + 46) + 'px;" data-path="' + path + '" data-act="track">' +
                '<span class="jlt-name-v446"><span class="jlt-icon-v446">' + (isVideo(node.track) ? '🎬' : '♪') + '</span>' + esc(node.track) + '</span></div>';
        }
        var open = Boolean(openMap[node.key]);
        // [FIX-LIST-TREE-STICKY-V457] прилипают только самый первый каталог (Аудио / Видео) и последний
        // развёрнутый (тот, внутри которого больше ничего не раскрыто); промежуточные — нет
        var kidsOpen = open ? node.kids() : [];
        var hasOpenKid = false;
        for (var k = 0; k < kidsOpen.length; k++) {
            if (kidsOpen[k].track === undefined && kidsOpen[k].more === undefined && openMap[kidsOpen[k].key]) { hasOpenKid = true; break; }
        }
        var stick = open && (node.root || !hasOpenKid);
        var stickTop = node.root ? 0 : STICKY_H;
        var html = '<div class="jlt-row-v446' + (isCurrent(node) ? ' jlt-cur-v446' : '') + (node.root ? ' jlt-root-v446' : '') + (open ? ' jlt-open-v446' : '') + (stick ? ' jlt-stick-v457' : '') +
            '" style="padding-left:' + pad + 'px;' + (stick ? 'top:' + stickTop + 'px;' : '') + '" data-stick="' + (stick ? stickTop : -1) + '" data-depth="' + depth + '" data-path="' + path + '">' +
            '<span class="jlt-go-v446" data-act="go" title="' + esc(tr('Открыть этот список в плеере', 'Open this list in the player')) + '">&gt;&gt;&gt;</span>' +
            '<span class="jlt-name-v446" data-act="toggle"><span class="jlt-icon-v446">' + node.icon + '</span>' + esc(node.name) + '</span>' +
            '<span class="jlt-cnt-v446" data-act="toggle">' + node.n + '</span></div>';
        if (open) {
            var kids = kidsOpen;
            if (!kids.length) html += '<div class="jlt-empty-v446" style="padding-left:' + (pad + 62) + 'px;">' + tr('пусто', 'empty') + '</div>';
            for (var i = 0; i < kids.length; i++) html += rowHtml(kids[i], depth + 1, path + '.' + i);
            // [FIX-LIST-TREE-STICKY-V453] раскрытая строка и её содержимое — в одной обёртке: строка «прилипает»
            // к верху окна только пока листается её собственное содержимое, и уезжает вместе с ним
            html = '<div class="jlt-grp-v453">' + html + '</div>';
        }
        return html;
    }
    function nodeByPath(path) {
        var parts = String(path).split('.').map(Number), list = buildModel(), node = null;
        for (var i = 0; i < parts.length; i++) {
            node = list[parts[i]];
            if (!node) return null;
            list = (typeof node.kids === 'function') ? node.kids() : [];
        }
        return node;
    }

    function ensureStyle() {
        if (document.getElementById('jennyListTreeStyleV446')) return;
        var st = document.createElement('style');
        st.id = 'jennyListTreeStyleV446';
        st.textContent =
            '#' + BTN_ID + '{flex:0 0 auto;width:34px;height:34px;margin-left:6px;padding:0;border-radius:9px;border:1px solid var(--border-uniform,#30363d);background:#161b22;color:#c9d1d9;font-size:16px;line-height:1;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;}' +
            // [FIX-LIST-TREE-PLAY-V451] те же габариты, что у окон других модулей: между шапкой и нижней декой
            // (было: общий вид .jenny-modal-backdrop-v71 — на весь экран, поверх шапки и деки)
            '#' + MODAL_ID + '{z-index:2147483000 !important;position:fixed !important;top:var(--jenny-module-top,50px) !important;bottom:var(--jenny-module-bottom,96px) !important;left:0 !important;right:0 !important;inset:var(--jenny-module-top,50px) 0 var(--jenny-module-bottom,96px) 0 !important;width:auto !important;height:auto !important;padding:4px 6px !important;box-sizing:border-box !important;align-items:stretch !important;justify-content:center !important;}' +
            '#' + MODAL_ID + ' .jlt-card-v446{width:100%;max-width:560px;height:100%;max-height:100%;margin:0 auto;box-sizing:border-box;background:#080b10;border:1.5px solid var(--border-uniform,#7341be);border-radius:12px;display:flex;flex-direction:column;overflow:hidden;}' +
            '#' + MODAL_ID + ' .jlt-body-v446{flex:1;overflow-y:auto;padding:6px 6px 14px 6px;-webkit-overflow-scrolling:touch;}' +
            '#' + MODAL_ID + ' .jlt-row-v446{display:flex;align-items:center;min-height:38px;border-radius:8px;color:#c9d1d9;font-size:13.5px;}' +
            '#' + MODAL_ID + ' .jlt-root-v446{font-weight:900;font-size:14.5px;color:#e6edf3;margin-top:4px;}' +
            '#' + MODAL_ID + ' .jlt-cur-v446{background:rgba(88,166,255,0.16);outline:1px solid rgba(88,166,255,0.55);}' +
            '#' + MODAL_ID + ' .jlt-go-v446{flex:0 0 46px;height:34px;margin-right:4px;display:inline-flex;align-items:center;justify-content:center;border-radius:8px;border:1px solid rgba(63,185,80,0.45);background:rgba(63,185,80,0.10);color:#3fb950;font-family:monospace;font-size:13px;font-weight:900;letter-spacing:-1px;cursor:pointer;}' +
            '#' + MODAL_ID + ' .jlt-go-v446:active{background:rgba(63,185,80,0.35);}' +
            '#' + MODAL_ID + ' .jlt-name-v446{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:9px 4px;cursor:pointer;}' +
            '#' + MODAL_ID + ' .jlt-open-v446 .jlt-name-v446{color:#e6edf3;}' +
            '#' + MODAL_ID + ' .jlt-icon-v446{display:inline-block;width:24px;}' +
            '#' + MODAL_ID + ' .jlt-cnt-v446{flex:0 0 auto;min-width:30px;text-align:right;padding:9px 10px 9px 6px;color:#8b949e;font-size:12px;font-family:monospace;cursor:pointer;}' +
            '#' + MODAL_ID + ' .jlt-track-v446{min-height:32px;font-size:12.5px;color:#9da7b3;cursor:pointer;}' +
            '#' + MODAL_ID + ' .jlt-track-v446 .jlt-name-v446{padding:6px 8px 6px 0;}' +
            '#' + MODAL_ID + ' .jlt-track-v446:active{background:rgba(88,166,255,0.14);}' +
            '#' + MODAL_ID + ' .jlt-empty-v446{color:#6e7681;font-size:12px;padding-top:4px;padding-bottom:6px;}' +
            // [FIX-LIST-TREE-STICKY-V453] раскрытый каталог остаётся вверху окна, пока листаются его треки
            // (иначе, чтобы свернуть список на 1500 треков, приходилось листать назад до его названия)
            '#' + MODAL_ID + ' .jlt-body-v446{padding-top:0;position:relative;}' +
            '#' + MODAL_ID + ' .jlt-stick-v457{position:sticky;z-index:3;height:' + STICKY_H + 'px;min-height:' + STICKY_H + 'px;margin-top:0;box-sizing:border-box;background:#080b10;border-radius:0;box-shadow:0 1px 0 rgba(115,65,190,0.55);}' +
            '#' + MODAL_ID + ' .jlt-root-v446.jlt-stick-v457{z-index:4;}' +
            '#' + MODAL_ID + ' .jlt-stick-v457.jlt-cur-v446{background:linear-gradient(rgba(88,166,255,0.16),rgba(88,166,255,0.16)),#080b10;outline-offset:-1px;}';
        document.head.appendChild(st);
    }
    function ensureModal() {
        var m = document.getElementById(MODAL_ID);
        if (m) return m;
        ensureStyle();
        m = document.createElement('div');
        m.id = MODAL_ID;
        m.className = 'jenny-modal-backdrop-v71';
        m.style.setProperty('display', 'none', 'important');
        m.innerHTML =
            '<div class="jlt-card-v446">' +
                '<div class="jenny-modal-hdr-v71"><span style="font-weight:900;color:#e6edf3;">🗂️ ' + tr('Списки', 'Lists') + '</span>' +
                '<button type="button" id="btnListTreeCloseV446" style="padding:5px 11px;border-radius:7px;border:1px solid #30363d;background:#161b22;color:#c9d1d9;font-weight:bold;cursor:pointer;">✕</button></div>' +
                '<div class="jlt-body-v446" id="jennyListTreeBodyV446"></div>' +
            '</div>';
        // [FIX-LIST-TREE-SCROLL-TAP-V457] На телефоне при листании списка каталоги сами закрывались, когда
        // треки проезжали под закреплёнными строками (на стенде не воспроизвелось). Защита: нажатием
        // считается только касание, которое началось при стоящем списке, не сдвинулось, не сопровождалось
        // прокруткой и закончилось на той же строке, которая реально видна под пальцем.
        var tapSt = { scrollTs: 0, downTs: 0, x: 0, y: 0, scrollAtDown: 0, wasScrolling: false, moved: false };
        m.addEventListener('scroll', function() { tapSt.scrollTs = Date.now(); }, true);
        m.addEventListener('pointerdown', function(ev) {
            var bodyEl = document.getElementById('jennyListTreeBodyV446');
            tapSt.downTs = Date.now();
            tapSt.x = ev.clientX; tapSt.y = ev.clientY;
            tapSt.scrollAtDown = bodyEl ? bodyEl.scrollTop : 0;
            tapSt.wasScrolling = (Date.now() - tapSt.scrollTs) < 180;      // палец остановил едущий список
            tapSt.moved = false;
        }, true);
        m.addEventListener('pointermove', function(ev) {
            if (Math.abs(ev.clientX - tapSt.x) > 10 || Math.abs(ev.clientY - tapSt.y) > 10) tapSt.moved = true;
        }, true);
        function isCleanTap(ev, rowEl) {
            try {
                if (!tapSt.downTs) return true;                              // нажатие без касания (клавиатура, тест)
                var bodyEl = document.getElementById('jennyListTreeBodyV446');
                if (tapSt.wasScrolling || tapSt.moved) return false;
                if (bodyEl && Math.abs(bodyEl.scrollTop - tapSt.scrollAtDown) > 2) return false;
                if (tapSt.scrollTs > tapSt.downTs) return false;
                if (Math.abs(ev.clientX - tapSt.x) > 10 || Math.abs(ev.clientY - tapSt.y) > 10) return false;
                if (rowEl && (ev.clientX || ev.clientY)) {
                    var under = document.elementFromPoint(ev.clientX, ev.clientY);
                    var underRow = (under && under.closest) ? under.closest('.jlt-row-v446') : null;
                    if (underRow !== rowEl) return false;                    // под пальцем на самом деле другая строка
                }
            } catch (e) {}
            return true;
        }
        window._jennyListTreeTapStateV457 = function() { return JSON.parse(JSON.stringify(tapSt)); };   // для проверки в отладчике
        m.addEventListener('click', function(ev) {
            var t = ev.target;
            if (t === m || (t.closest && t.closest('#btnListTreeCloseV446'))) { hide(); return; }
            var actEl = t.closest ? t.closest('[data-act]') : null;
            var row = t.closest ? t.closest('.jlt-row-v446') : null;
            if (!actEl || !row) return;
            if (!isCleanTap(ev, row)) return;       // [FIX-LIST-TREE-SCROLL-TAP-V457]
            var node = nodeByPath(row.getAttribute('data-path'));
            if (!node) { render(); return; }
            var act = actEl.getAttribute('data-act');
            if (act === 'track') { pickTrack(node); return; }
            if (act === 'go') { pick(node); hide(); return; }
            // нажатие на строку — развернуть / свернуть
            openMap[node.key] = !openMap[node.key];
            saveOpen();
            render();
            // [FIX-LIST-TREE-STICKY-V453] после сворачивания прилипшего каталога показать его строку,
            // а не оставлять окно где-то в конце списка
            if (!openMap[node.key]) {
                try {
                    var bodyEl = document.getElementById('jennyListTreeBodyV446');
                    var again = bodyEl.querySelector('.jlt-row-v446[data-path="' + row.getAttribute('data-path') + '"]');
                    if (again) {
                        // сколько прилипших строк-родителей окажется над этой строкой (после сворачивания прилипать может начать её родитель)
                        var stuckAbove = 0, g = again.parentElement;
                        while (g && g !== bodyEl) {
                            var head = g.firstElementChild;
                            if (head && head !== again && head.classList && head.classList.contains('jlt-stick-v457')) stuckAbove++;
                            g = g.parentElement;
                        }
                        var lim = bodyEl.getBoundingClientRect().top + stuckAbove * STICKY_H;
                        var top = again.getBoundingClientRect().top;
                        if (top < lim) bodyEl.scrollTop -= (lim - top);
                    }
                } catch (e) {}
            }
        });
        document.body.appendChild(m);
        return m;
    }
    function render() {
        var body = document.getElementById('jennyListTreeBodyV446');
        if (!body) return;
        var keep = body.scrollTop, model = buildModel(), html = '';
        for (var i = 0; i < model.length; i++) html += rowHtml(model[i], 0, String(i));
        body.innerHTML = html;
        body.scrollTop = keep;
    }
    function hide() {
        var m = document.getElementById(MODAL_ID);
        if (m) m.style.setProperty('display', 'none', 'important');
    }
    // открыть список в плеере — так же, как это делает нажатие на вкладку/капсулу под строкой поиска
    function pick(node) {
        try { navigator.vibrate(15); } catch (e) {}
        try {
            var prop = SUB_PROP[node.tab];
            if (node.favMode) { window._favSubTabV216 = node.favMode; window._userExplicitFavSubTabV218 = true; }   // «Избранное»: аудио или видео
            if (typeof window.selectPlaylistTabV71 === 'function' && (window.activePlaylistTabV71 || 'all') !== node.tab) {
                window.selectPlaylistTabV71(node.tab, null);
            }
            if (prop) {
                // подсписок ставится напрямую (а не «переключателем» toggleSubFilterChipV74_3 — тот при повторном
                // нажатии снял бы выбор); стрелка на самой ветке показывает её целиком, без выбранного подсписка
                window[prop] = (node.sub !== undefined) ? node.sub : null;
            }
            if (typeof window.renderPlaylistStripChipsV71 === 'function') window.renderPlaylistStripChipsV71();
            if (typeof window.renderActivePlaylistTracksV71 === 'function') window.renderActivePlaylistTracksV71(true);
        } catch (e) {}
    }

    // переход к треку: открыть его список, прокрутить и подсветить, как при удержании плей/паузы
    var LOCATE_CLASSES = ['jenny-hold-locate-audio-v235', 'jenny-hold-locate-video-v235'];
    var locateTimers = [], locateGen = 0;
    function cancelLocate() {
        locateGen++;
        locateTimers.forEach(function(t) { clearTimeout(t); });
        locateTimers = [];
        try {
            document.querySelectorAll('.' + LOCATE_CLASSES.join(', .')).forEach(function(el) { el.classList.remove(LOCATE_CLASSES[0], LOCATE_CLASSES[1]); });
        } catch (e) {}
    }
    // [FIX-LIST-TREE-PLAY-V451] запуск трека тем же путём, что и нажатие пальцем на «играть» в строке списка
    function isPlayingNow(fn) {
        try {
            if (isVideo(fn)) {
                var vs = window._vidStateV130 || {};
                return Boolean(vs.active && String(vs.currentTitle || '').trim() === String(fn).trim());
            }
            if (String(window.currentPlayingTrack || '').trim() !== String(fn).trim()) return false;
            var pl = document.getElementById('audioPlayer');
            return !window._userPausedV75_2 && Boolean(window.isStudioPlaying || (pl && !pl.paused));
        } catch (e) { return false; }
    }
    function startTrack(fn, row) {
        try {
            if (isPlayingNow(fn)) return;            // уже играет — та же кнопка поставила бы на паузу
            var hit = row ? row.querySelector('.track-play-hitbox') : null;
            if (hit) { hit.click(); return; }
            if (typeof window.handleTrackPlayBtn === 'function') window.handleTrackPlayBtn(fn, 'main', null);
        } catch (e) {}
    }
    // [FIX-LIST-TREE-PLAY-NOW-V453] На телефоне (сборка #481) трек из дерева сам не запускался, хотя на стенде
    // запускался: там запуск шёл с задержкой, через «нажатие» на кнопку в строке списка, когда список дорисуется.
    // Теперь запуск идёт сразу, в момент нажатия пальцем, напрямую тем же обработчиком, что и кнопка «играть»
    // в строке; через 2.5 с проверка — если плеер так и не взял этот трек, одна повторная попытка.
    // Что произошло, пишется в память страницы (jenny_listtree_trace_v453, последние 8 записей) — чтобы можно
    // было разобраться, если на устройстве опять не заиграет.
    var TRACE_KEY = 'jenny_listtree_trace_v453';
    function playState() {
        var pl = document.getElementById('audioPlayer'), o = {};
        try {
            o.cur = String(window.currentPlayingTrack || '');
            o.userPaused = Boolean(window._userPausedV75_2);
            o.studio = Boolean(window.isStudioPlaying);
            o.paused = pl ? Boolean(pl.paused) : null;
            o.ready = pl ? pl.readyState : null;
            o.err = (pl && pl.error) ? pl.error.code : 0;
            o.ctx = window.audioCtx ? window.audioCtx.state : 'нет';
            o.tab = String(window.activePlaylistTabV71 || '');
        } catch (e) {}
        return o;
    }
    function traceSave(rec) {
        try {
            var arr = JSON.parse(localStorage.getItem(TRACE_KEY) || '[]');
            if (!Array.isArray(arr)) arr = [];
            var at = -1;
            for (var i = 0; i < arr.length; i++) if (arr[i] && arr[i].id === rec.id) at = i;
            if (at >= 0) arr[at] = rec; else arr.push(rec);
            localStorage.setItem(TRACE_KEY, JSON.stringify(arr.slice(-8)));
        } catch (e) {}
    }
    window._jennyListTreeTraceV453 = function() { try { return JSON.parse(localStorage.getItem(TRACE_KEY) || '[]'); } catch (e) { return []; } };
    function startNowV453(fn) {
        var rec = { id: Date.now(), t: new Date().toTimeString().slice(0, 8), fn: fn, before: playState() };
        var gen = locateGen;
        try {
            if (isPlayingNow(fn)) { rec.how = 'уже играет'; traceSave(rec); return true; }
            if (typeof window.handleTrackPlayBtn !== 'function') { rec.how = 'нет обработчика'; traceSave(rec); return false; }
            var row = null, lt = 'main';
            try { row = (typeof window.findTrackRowElementInListV235 === 'function') ? window.findTrackRowElementInListV235(fn) : null; } catch (e) {}
            if (row && row.id) { var mm = /^track-([A-Za-z0-9_]+)-/.exec(row.id); if (mm) lt = mm[1]; }
            rec.row = Boolean(row); rec.lt = lt; rec.how = 'сразу';
            window.handleTrackPlayBtn(fn, lt, null);
        } catch (e) { rec.how = 'ошибка'; rec.e = String(e && e.message || e); traceSave(rec); return false; }
        rec.after = playState();
        traceSave(rec);
        locateTimers.push(setTimeout(function() {
            rec.later = playState();
            try {
                // плеер вообще не взял этот трек (и человек за это время не выбрал другой) — одна повторная попытка
                if (gen === locateGen && !isVideo(fn) && !isPlayingNow(fn) && !window._userPausedV75_2 &&
                    String(window.currentPlayingTrack || '').trim() !== String(fn).trim()) {
                    rec.retry = true;
                    window.handleTrackPlayBtn(fn, rec.lt || 'main', null);
                }
            } catch (e) { rec.e2 = String(e && e.message || e); }
            traceSave(rec);
        }, 2500));
        return true;
    }
    function pickTrack(node) {
        cancelLocate();                      // прошлая подсветка и её таймеры снимаются сразу
        var gen = locateGen, fn = node.track;
        try {
            var sInp = document.getElementById('trackSearchInput');
            if (sInp && sInp.value) { sInp.value = ''; if (typeof window.filterTracks === 'function') window.filterTracks(''); }   // иначе фильтр поиска спрячет трек
        } catch (e) {}
        pick(node.parent);
        hide();
        var started = startNowV453(fn);       // [FIX-LIST-TREE-PLAY-NOW-V453] запуск сразу, в самом нажатии
        var tries = 0;
        var attempt = function() {
            if (gen !== locateGen) return;
            var row = null;
            try { row = (typeof window.findTrackRowElementInListV235 === 'function') ? window.findTrackRowElementInListV235(fn) : null; } catch (e) {}
            if (!row) {
                if (++tries < 12) locateTimers.push(setTimeout(attempt, 120));      // список рисуется не мгновенно
                else if (!started) startTrack(fn, null);                            // строки нет (например, скрыта слотами форматов) — запускаем напрямую
                return;
            }
            if (!started) startTrack(fn, row);
            var cls = isVideo(fn) ? LOCATE_CLASSES[1] : LOCATE_CLASSES[0];
            row.classList.add(cls);
            try { row.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) { try { row.scrollIntoView(); } catch (e2) {} }
            locateTimers.push(setTimeout(function() { if (gen === locateGen) row.classList.remove(cls); }, 2800));
        };
        locateTimers.push(setTimeout(attempt, 60));
    }
    window._jennyListTreeLocateStateV446 = function() { return { gen: locateGen, timers: locateTimers.length }; };   // для проверки в отладчике

    window.openListTreeV446 = function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        try { navigator.vibrate(15); } catch (e) {}
        var m = ensureModal();
        render();
        try { if (typeof window.syncAllSourceModalsBoundsV256 === 'function') window.syncAllSourceModalsBoundsV256(); } catch (e) {}   // свежие границы шапки и деки
        m.style.setProperty('display', 'flex', 'important');
    };
    window._jennyListTreeModelV446 = function() { return buildModel(); };      // для проверки в отладчике

    // кнопка справа от строки поиска: отдельный элемент после «правого слота», сам слот не трогается
    function ensureButton() {
        if (document.getElementById(BTN_ID)) return true;
        var inp = document.getElementById('trackSearchInput');
        var rowEl = inp && inp.parentElement;
        if (!rowEl) return false;
        ensureStyle();
        var b = document.createElement('button');
        b.type = 'button';
        b.id = BTN_ID;
        b.title = tr('Списки и подсписки деревом', 'Lists and sublists as a tree');
        b.textContent = '🗂️';
        b.addEventListener('click', function(ev) { window.openListTreeV446(ev); });
        var slot = document.getElementById('searchRightSlotV235');
        if (slot && slot.parentElement === rowEl) slot.insertAdjacentElement('afterend', b);
        else rowEl.appendChild(b);
        try { window.dispatchEvent(new Event('resize')); } catch (e) {}      // строка поиска пересчитывает ширину по событию
        return true;
    }
    try { ensureButton(); } catch (e) {}
    [800, 2400, 5400, 12000].forEach(function(ms) { setTimeout(function() { try { ensureButton(); } catch (e) {} }, ms); });
})();
