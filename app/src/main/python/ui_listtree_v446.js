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
 *      ├ ❤️ Избранное            = вкладка fav
 *      ├ 🎤 По артистам           = вкладка artists; подсписки — артисты (selectedArtistV71)
 *      ├ 💿 По альбомам           = вкладка albums;  подсписки — альбомы (selectedAlbumV71)
 *      ├ 🏷️ По тегам              = вкладка tags;    подсписки — теги (selectedTagV74)
 *      └ 🎶 свои плейлисты        = appConfig.customPlaylistsV71
 *   🎬 Видео  = вкладка videos
 *      └ ❤️ Избранное            = вкладка fav в режиме «видео» (_favSubTabV216; у «Аудио» — в режиме «аудио»)
 *   Других подсписков у видео в плеере нет (collectActiveSubGroupsV73('videos') отдаёт артистов музыки —
 *   это не подсписки видео, поэтому в дерево они не выводятся).
 *   Дерево ничего не хранит само: названия, счётчики и подсписки каждый раз берутся у тех же функций, что
 *   рисуют полоску вкладок (getAllPlaylistTabsV71, getTrackCountForTabV71, collectActiveSubGroupsV73).
 * Как пользоваться: стрелка ▸ слева раскрывает/сворачивает ветку; нажатие на название открывает этот список
 *   на главном экране (тем же входом, что и нажатие на вкладку: selectPlaylistTabV71) и прячет окно.
 *   Раскрытые ветки запоминаются (localStorage jenny_list_tree_open_v446). В дереве видны и те вкладки,
 *   которые скрыты «глазом» в полоске.
 * Проверено на стенде (headless Chromium, подставной список треков): кнопка, раскрытие, выбор списка и
 *   подсписка, счётчики, ширина строки поиска. НЕ проверено: на телефоне с настоящей библиотекой и видео.
 */
;(function() {
    if (window._jennyListTreeV446Installed) return;
    window._jennyListTreeV446Installed = true;

    var MODAL_ID = 'jennyListTreeModalV446', BTN_ID = 'btnListTreeV446', OPEN_KEY = 'jenny_list_tree_open_v446';
    var SUB_PROP = { artists: 'selectedArtistV71', albums: 'selectedAlbumV71', tags: 'selectedTagV74' };
    var AUDIO_BRANCH_ICONS = { fav: '❤️', artists: '🎤', albums: '💿', tags: '🏷️' };
    var MAX_CHILDREN = 1500;
    var openMap = { audio: true, video: true };

    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }
    function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    try {
        var saved = JSON.parse(localStorage.getItem(OPEN_KEY) || 'null');
        if (saved && typeof saved === 'object') openMap = saved;
    } catch (e) {}
    function saveOpen() { try { localStorage.setItem(OPEN_KEY, JSON.stringify(openMap)); } catch (e) {} }

    function count(tabId) { try { return Number(window.getTrackCountForTabV71(tabId)) || 0; } catch (e) { return 0; } }
    function subGroups(tabId) {
        try {
            var g = (typeof window.collectActiveSubGroupsV73 === 'function') ? window.collectActiveSubGroupsV73(tabId) : null;
            if (!g || typeof g !== 'object') return [];
            return Object.keys(g).map(function(name) { return { name: name, n: Array.isArray(g[name]) ? g[name].length : 0 }; })
                .sort(function(a, b) { return a.name.toLowerCase().localeCompare(b.name.toLowerCase()); });
        } catch (e) { return []; }
    }
    function favCount(video) {
        try {
            var isVid = (typeof window.isVideoFileNameV130 === 'function') ? window.isVideoFileNameV130 : function() { return false; };
            return (window.favorites || []).filter(function(fn) { return Boolean(isVid(fn)) === video; }).length;
        } catch (e) { return 0; }
    }
    function tabs() { try { return window.getAllPlaylistTabsV71() || []; } catch (e) { return []; } }

    // Узлы дерева. key — имя ветки для «раскрыто/свёрнуто»; tab/sub — что открыть по нажатию на название.
    function buildModel() {
        var all = tabs(), byId = {};
        all.forEach(function(t) { byId[t.id] = t; });
        var audioKids = [];
        ['fav', 'artists', 'albums', 'tags'].forEach(function(id) {
            if (!byId[id]) return;
            audioKids.push({ key: 'a:' + id, icon: AUDIO_BRANCH_ICONS[id] || byId[id].icon, name: byId[id].name, n: (id === 'fav') ? favCount(false) : count(id),
                             tab: id, lazySubs: SUB_PROP[id] ? id : null, favMode: (id === 'fav') ? 'audio' : undefined });
        });
        all.forEach(function(t) {
            if (t.isBuiltin || byId[t.id] !== t) return;
            audioKids.push({ key: 'p:' + t.id, icon: t.icon || '🎶', name: t.name, n: count(t.id), tab: t.id });
        });
        var model = [{ key: 'audio', icon: '🎵', name: tr('Аудио', 'Audio'), n: count('all'), tab: 'all', kids: audioKids, root: true }];
        if (byId.videos) {
            var videoKids = byId.fav ? [{ key: 'v:fav', icon: '❤️', name: byId.fav.name, n: favCount(true), tab: 'fav', favMode: 'video' }] : [];
            model.push({ key: 'video', icon: '🎬', name: tr('Видео', 'Video'), n: count('videos'), tab: 'videos', kids: videoKids, root: true });
        }
        return model;
    }
    function kidsOf(node) {
        if (node.kids) return node.kids;
        if (!node.lazySubs) return [];
        var tabId = node.lazySubs;
        return subGroups(tabId).slice(0, MAX_CHILDREN).map(function(g) {
            return { key: null, icon: tabId === 'artists' ? '👤' : (tabId === 'albums' ? '📀' : (tabId === 'tags' ? '🔖' : '📁')),
                     name: g.name, n: g.n, tab: tabId, sub: g.name };
        });
    }
    function isCurrent(node) {
        var cur = window.activePlaylistTabV71 || 'all';
        if (node.tab !== cur) return false;
        if (node.favMode) return (window._favSubTabV216 || 'audio') === node.favMode;
        var prop = SUB_PROP[node.tab];
        if (node.sub !== undefined) return Boolean(prop) && window[prop] === node.sub;
        return !prop || !window[prop];
    }

    function rowHtml(node, depth, path) {
        var hasKids = Boolean(node.kids ? node.kids.length : node.lazySubs);
        var open = hasKids && node.key && openMap[node.key];
        var cur = isCurrent(node);
        var html = '<div class="jlt-row-v446' + (cur ? ' jlt-cur-v446' : '') + (node.root ? ' jlt-root-v446' : '') + '" style="padding-left:' + (6 + depth * 18) + 'px;" data-path="' + path + '">' +
            '<span class="jlt-arrow-v446" data-act="toggle">' + (hasKids ? (open ? '▾' : '▸') : '') + '</span>' +
            '<span class="jlt-name-v446" data-act="pick"><span class="jlt-icon-v446">' + node.icon + '</span>' + esc(node.name) + '</span>' +
            '<span class="jlt-cnt-v446" data-act="pick">' + node.n + '</span></div>';
        if (open) {
            var kids = kidsOf(node);
            if (!kids.length) {
                html += '<div class="jlt-empty-v446" style="padding-left:' + (30 + (depth + 1) * 18) + 'px;">' + tr('пусто', 'empty') + '</div>';
            }
            for (var i = 0; i < kids.length; i++) html += rowHtml(kids[i], depth + 1, path + '.' + i);
        }
        return html;
    }
    function nodeByPath(path) {
        var parts = String(path).split('.').map(Number), list = buildModel(), node = null;
        for (var i = 0; i < parts.length; i++) {
            node = list[parts[i]];
            if (!node) return null;
            list = kidsOf(node);
        }
        return node;
    }

    function ensureStyle() {
        if (document.getElementById('jennyListTreeStyleV446')) return;
        var st = document.createElement('style');
        st.id = 'jennyListTreeStyleV446';
        st.textContent =
            '#' + BTN_ID + '{flex:0 0 auto;width:34px;height:34px;margin-left:6px;padding:0;border-radius:9px;border:1px solid var(--border-uniform,#30363d);background:#161b22;color:#c9d1d9;font-size:16px;line-height:1;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;}' +
            '#' + MODAL_ID + ' .jlt-card-v446{width:100%;max-width:460px;height:100%;max-height:100%;background:#080b10;border:1.5px solid var(--border-uniform,#7341be);border-radius:14px;display:flex;flex-direction:column;overflow:hidden;}' +
            '#' + MODAL_ID + ' .jlt-body-v446{flex:1;overflow-y:auto;padding:6px 6px 14px 6px;-webkit-overflow-scrolling:touch;}' +
            '#' + MODAL_ID + ' .jlt-row-v446{display:flex;align-items:center;min-height:38px;border-radius:8px;color:#c9d1d9;font-size:13.5px;}' +
            '#' + MODAL_ID + ' .jlt-root-v446{font-weight:900;font-size:14.5px;color:#e6edf3;margin-top:4px;}' +
            '#' + MODAL_ID + ' .jlt-cur-v446{background:rgba(88,166,255,0.16);outline:1px solid rgba(88,166,255,0.55);}' +
            '#' + MODAL_ID + ' .jlt-arrow-v446{flex:0 0 34px;height:38px;display:inline-flex;align-items:center;justify-content:center;color:#8b949e;font-size:15px;cursor:pointer;}' +
            '#' + MODAL_ID + ' .jlt-name-v446{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:9px 4px;cursor:pointer;}' +
            '#' + MODAL_ID + ' .jlt-icon-v446{display:inline-block;width:24px;}' +
            '#' + MODAL_ID + ' .jlt-cnt-v446{flex:0 0 auto;min-width:30px;text-align:right;padding:9px 10px 9px 6px;color:#8b949e;font-size:12px;font-family:monospace;cursor:pointer;}' +
            '#' + MODAL_ID + ' .jlt-empty-v446{color:#6e7681;font-size:12px;padding-top:4px;padding-bottom:6px;}';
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
        m.addEventListener('click', function(ev) {
            var t = ev.target;
            if (t === m || (t.closest && t.closest('#btnListTreeCloseV446'))) { hide(); return; }
            var actEl = t.closest ? t.closest('[data-act]') : null;
            var row = t.closest ? t.closest('.jlt-row-v446') : null;
            if (!actEl || !row) return;
            var node = nodeByPath(row.getAttribute('data-path'));
            if (!node) { render(); return; }
            if (actEl.getAttribute('data-act') === 'toggle') {
                if (node.key && (node.kids ? node.kids.length : node.lazySubs)) {
                    openMap[node.key] = !openMap[node.key];
                    saveOpen();
                    render();
                }
                return;
            }
            pick(node, ev);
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
    function pick(node, ev) {
        try { navigator.vibrate(15); } catch (e) {}
        try {
            var prop = SUB_PROP[node.tab];
            if (typeof window.selectPlaylistTabV71 === 'function' && (window.activePlaylistTabV71 || 'all') !== node.tab) {
                window.selectPlaylistTabV71(node.tab, null);
            }
            if (node.favMode) window._favSubTabV216 = node.favMode;       // «Избранное»: аудио или видео
            if (prop) {
                // подсписок ставится напрямую (а не «переключателем» toggleSubFilterChipV74_3 — тот при повторном
                // нажатии снял бы выбор); нажатие на саму ветку показывает её целиком, без выбранного подсписка
                window[prop] = (node.sub !== undefined) ? node.sub : null;
            }
            if (typeof window.renderPlaylistStripChipsV71 === 'function') window.renderPlaylistStripChipsV71();
            if (typeof window.renderActivePlaylistTracksV71 === 'function') window.renderActivePlaylistTracksV71(true);
        } catch (e) {}
        hide();
    }
    window.openListTreeV446 = function(ev) {
        if (ev && ev.stopPropagation) ev.stopPropagation();
        try { navigator.vibrate(15); } catch (e) {}
        var m = ensureModal();
        render();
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
