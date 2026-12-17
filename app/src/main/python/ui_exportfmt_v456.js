/* [FIX-EXPORT-FORMAT-LIST-V456] Окно экспорта: выбор формата файла и умный выбор по умолчанию.
 *
 * Зачем:
 *  - XFLAC нужен, чтобы выжать место из звука «без потерь» (flac, wav и подобные). Гнать в него
 *    mp3 на 32 кбит бессмысленно. Поэтому при открытии окна экспорта режим ставится сам:
 *      исходник без потерь  -> XFLAC Ultra (как было по умолчанию),
 *      обычный сжатый трек  -> «Авто = исходник» (сохраняется в родном формате).
 *  - Нужен выбор из всех форматов, в которые умеет сохранять встроенный ffmpeg — выпадающий список
 *    «Формат файла» под кнопками режима сжатия. Сервер читает его из поля export_format (player.py).
 *
 * Как связаны список и кнопки (побеждает последнее нажатие):
 *  - выбрал формат в списке, а была нажата кнопка XFLAC/WAV -> кнопки переключаются на «Авто = исходник»
 *    (битрейт как у исходника); кнопки 16k…256k остаются и задают битрейт выбранного формата;
 *  - нажал кнопку XFLAC или «чистый WAV» -> список возвращается на «Авто».
 * Старый код окна не тронут: функции обёрнуты.
 */
;(function() {
    if (window._jennyExportFmtV456Installed) return;
    window._jennyExportFmtV456Installed = true;

    var LOSSLESS = ['.xflac', '.flac', '.wav', '.wv', '.ape', '.alac', '.aiff', '.aif', '.tta', '.dsf', '.dff'];
    // «свой» — плеер показывает такие файлы в списке; остальные сохранятся в папку, но в списке плеера их может не быть
    var FORMATS = [
        ['auto', '🎯 Авто (по кнопкам выше)'],
        ['opus', 'OPUS (.opus)'],
        ['mp3',  'MP3 (.mp3)'],
        ['ogg',  'OGG Vorbis (.ogg)'],
        ['m4a',  'AAC в M4A (.m4a)'],
        ['aac',  'AAC (.aac)'],
        ['flac', 'FLAC без потерь (.flac)'],
        ['wav',  'WAV без сжатия (.wav)'],
        ['wv',   'WavPack без потерь (.wv)'],
        ['alac', 'Apple Lossless (.m4a)'],
        ['aiff', 'AIFF без сжатия (.aiff) *'],
        ['tta',  'True Audio без потерь (.tta) *'],
        ['ac3',  'Dolby AC-3 (.ac3) *'],
        ['eac3', 'Dolby E-AC-3 (.eac3) *'],
        ['mp2',  'MP2 (.mp2) *'],
        ['wma',  'WMA (.wma) *'],
        ['dts',  'DTS (.dts) *'],
        ['spx',  'Speex, речь (.spx) *']
    ];
    function tr(ru, en) { return (typeof window.tr === 'function') ? window.tr(ru, en) : ru; }
    function cfg() { window.appConfig = window.appConfig || {}; return window.appConfig; }
    function saveCfg() { try { localStorage.setItem('ytm_config', JSON.stringify(window.appConfig)); } catch (e) {} }
    function curFmt() { var f = String(cfg().exportFormatV456 || 'auto'); return FORMATS.some(function(x) { return x[0] === f; }) ? f : 'auto'; }
    function isLosslessName(fn) {
        var m = /\.[A-Za-z0-9]+$/.exec(String(fn || ''));
        return Boolean(m) && LOSSLESS.indexOf(m[0].toLowerCase()) >= 0;
    }
    window._jennyExportIsLosslessV456 = isLosslessName;      // для проверки в отладчике

    function ensureRow() {
        var grp = document.getElementById('brBtnGroupV79');
        if (!grp) return null;
        var row = document.getElementById('expFmtRowV456');
        if (!row) {
            row = document.createElement('div');
            row.id = 'expFmtRowV456';
            row.style.cssText = 'display:flex;align-items:center;gap:6px;padding:2px 0;';
            var opts = FORMATS.map(function(x) { return '<option value="' + x[0] + '">' + x[1] + '</option>'; }).join('');
            row.innerHTML =
                '<span style="font-size:11px;color:#3fb950;font-weight:bold;white-space:nowrap;">📦 ' + tr('Формат файла:', 'File format:') + '</span>' +
                '<select id="selExportFormatV456" style="flex:1;min-width:0;padding:6px 6px;font-size:11.5px;border-radius:6px;border:1px solid #30363d;background:#161b22;color:#e6edf3;">' + opts + '</select>';
            var note = document.createElement('div');
            note.id = 'expFmtNoteV456';
            note.style.cssText = 'font-size:10px;color:#8b949e;line-height:1.3;';
            grp.insertAdjacentElement('afterend', row);
            row.insertAdjacentElement('afterend', note);
            row.querySelector('select').addEventListener('change', function() { window.selectExportFormatV456(this.value); });
        }
        return row;
    }
    function syncUi() {
        if (!ensureRow()) return;
        var f = curFmt(), sel = document.getElementById('selExportFormatV456'), note = document.getElementById('expFmtNoteV456');
        if (sel && sel.value !== f) sel.value = f;
        if (sel) sel.style.borderColor = (f === 'auto') ? '#30363d' : '#3fb950';
        if (note) {
            var br = String(cfg().pocketBitrateV77 || '');
            var txt = '';
            if (f === 'auto') {
                if (br === 'orig') txt = tr('Сейчас: тот же формат и битрейт, что у исходного файла.', 'Now: same format and bitrate as the source file.');
                else if (/^\d+k$/.test(br)) txt = tr('Сейчас: OPUS с битрейтом ', 'Now: OPUS at ') + br + '.';
            } else {
                txt = tr('Битрейт: ', 'Bitrate: ') + (br === 'orig' ? tr('как у исходника', 'same as source') : br) + tr(' (для форматов без потерь не используется).', ' (ignored for lossless formats).');
                var lab = '';
                FORMATS.forEach(function(x) { if (x[0] === f) lab = x[1]; });
                if (/\*$/.test(lab)) txt += ' ' + tr('* Файл сохранится в папку с музыкой, но в списке плеера может не появиться.', '* The file is saved to the music folder but may not show in the player list.');
            }
            note.textContent = txt;
            note.style.display = txt ? 'block' : 'none';
        }
        try {
            var btn = document.getElementById('btnExpConfirmRunV69');
            if (btn && f !== 'auto' && btn.textContent.indexOf('→') < 0) btn.textContent += ' → ' + f;
        } catch (e) {}
    }

    window.selectExportFormatV456 = function(f) {
        f = String(f || 'auto');
        if (!FORMATS.some(function(x) { return x[0] === f; })) f = 'auto';
        cfg().exportFormatV456 = f;
        saveCfg();
        var br = String(cfg().pocketBitrateV77 || '');
        if (f !== 'auto' && (br.indexOf('xflac') === 0 || br === 'wav_pcm' || !br)) {
            // выбран конкретный формат: кнопки XFLAC/WAV больше не подходят — ставим «битрейт как у исходника»
            if (typeof _selBr === 'function') _selBr.call(window, 'orig');
        } else if (typeof window.updateExportConfirmBtnLabelV79 === 'function') {
            window.updateExportConfirmBtnLabelV79();
        }
        syncUi();
    };

    // кнопки режима сжатия: XFLAC и «чистый WAV» возвращают список на «Авто»
    var _selBr = window.selectExportBitrateV79;
    window.selectExportBitrateV79 = function(br) {
        try {
            var b = String(br || '');
            // до старой функции: она сразу перерисовывает подпись кнопки «Экспорт»
            if ((b.indexOf('xflac') === 0 || b === 'wav_pcm') && curFmt() !== 'auto') { cfg().exportFormatV456 = 'auto'; saveCfg(); }
        } catch (e) {}
        var r = (typeof _selBr === 'function') ? _selBr.apply(this, arguments) : undefined;
        try { syncUi(); } catch (e) {}
        return r;
    };
    var _updLbl = window.updateExportConfirmBtnLabelV79;
    window.updateExportConfirmBtnLabelV79 = function() {
        var r = (typeof _updLbl === 'function') ? _updLbl.apply(this, arguments) : undefined;
        try {
            var f = curFmt(), btn = document.getElementById('btnExpConfirmRunV69');
            if (btn && f !== 'auto') btn.textContent += ' → ' + f;
        } catch (e) {}
        return r;
    };

    // открытие окна экспорта: режим по умолчанию ставится по типу текущего трека
    var _exp = window.exportCurrentTrack;
    window.exportCurrentTrack = function() {
        var want = null;
        try {
            var fn = window.currentPlayingTrack;
            if (fn) want = isLosslessName(fn) ? 'xflac_ultra' : 'orig';
            if (want) { cfg().pocketBitrateV77 = want; cfg().exportFormatV456 = 'auto'; saveCfg(); }
        } catch (e) {}
        var r = (typeof _exp === 'function') ? _exp.apply(this, arguments) : undefined;
        try {
            if (want && typeof window.selectExportBitrateV79 === 'function') window.selectExportBitrateV79(want);
            syncUi();
        } catch (e) {}
        return r;
    };
})();
