/* دليل الدوا — client-side search over the Egyptian drug dataset. No network calls after load. */
(function () {
  'use strict';

  var view = document.getElementById('view');
  var qInput = document.getElementById('q');
  var qClear = document.getElementById('qclear');

  var S = {
    ready: false,
    error: false,
    rows: [],
    dict: { sci: [], mfr: [], cls: [], route: [] },
    forms: {},
    asOf: '',
    src: '',
    nEn: [], nAr: [], nSci: [], nBrand: [],
    molGroups: new Map(),
    famGroups: new Map(),
    sort: 'price',
    sciNorm: [],       // [{i, n, count}] for ingredient suggestions
    filterSci: null,
    minP: null,
    maxP: null,
    panel: '',
    fq: '',
    curQ: '',
    base: [],
    renderToken: 0
  };

  var MAX_ROWS = 80;
  var GROUP_CAP = 12;

  /* ---------- text helpers ---------- */

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function norm(s) {
    if (!s) return '';
    s = String(s).toLowerCase();
    s = s.replace(/[\u064B-\u0652\u0670\u0640\u06D6-\u06ED]/g, '');
    s = s.replace(/[\u0623\u0625\u0622\u0671]/g, '\u0627')
      .replace(/\u0649/g, '\u064A')
      .replace(/\u0626/g, '\u064A')
      .replace(/\u0624/g, '\u0648')
      .replace(/\u0629/g, '\u0647');
    s = s.replace(/[^\p{L}\p{N}]+/gu, ' ');
    return s.trim().replace(/\s+/g, ' ');
  }

  function qTokens(q) {
    return norm(q).split(' ').filter(Boolean).map(function (t) {
      return t.replace(/^\u0627\u0644(?=..+$)/, '');
    });
  }

  function shortSci(s, cap) {
    if (!s) return '';
    cap = cap || 38;
    var txt = s.replace(/\s*\+\s*/g, ' + ');
    if (txt.length <= cap) return txt;
    var cut = txt.slice(0, cap);
    var sp = cut.lastIndexOf(' ');
    if (sp > cap * 0.55) cut = cut.slice(0, sp);
    return cut.replace(/[\s+]+$/, '') + '…';
  }

  function prettySci(s) {
    if (!s) return '';
    return s.split('+').map(function (p) {
      p = p.replace(/\s+/g, ' ').trim();
      p = p.replace(/\(/g, ' (').replace(/\s+/g, ' ').trim();
      return p.toLowerCase().replace(/(^|[\s(\/])([a-z\u00e0-\u00ff])/g, function (m, a, b) {
        return a + b.toUpperCase();
      });
    }).join(' + ');
  }

  function money(n) {
    if (!n && n !== 0) return '—';
    return (Math.round(n * 100) / 100) % 1 === 0 ? String(Math.round(n)) : n.toFixed(2);
  }

  function hasUnitLine(r) {
    return r[11] > 0 && (r[10] > 1 || r[12] === 'مل' || r[12] === 'جم');
  }

  function perUnit(n) {
    if (!n) return '';
    return n < 1 ? n.toFixed(3) : n.toFixed(2);
  }

  function row(i) { return S.rows[i]; }
  function sciOf(r) { return S.dict.sci[r[3]] || ''; }
  function mfrOf(r) { return S.dict.mfr[r[4]] || ''; }
  function clsOf(r) { return S.dict.cls[r[5]] || ''; }
  function routeOf(r) { return S.dict.route[r[6]] || ''; }
  function formLabel(r) { return S.forms[r[8]] || S.forms.other; }
  function prettyCls(s) {
    if (!s) return '';
    return s.split(/[.\/]/).map(function (p) { return p.trim(); }).filter(Boolean)
      .map(function (w) {
        if (w.length <= 5 && w === w.toUpperCase()) return w;
        return w.toLowerCase().replace(/^([a-z])/, function (m) { return m.toUpperCase(); });
      }).join(' ');
  }
  function arName(r) { return r[2] || r[0]; }

  var SFDA_URL = 'https://www.sfda.gov.sa/ar/drugs-list';
  var AR_MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر'];
  function priceAsOfLabel() {
    var m = /^(\d{4})-(\d{2})/.exec(S.asOf || '');
    if (!m) return S.asOf || '';
    var mi = parseInt(m[2], 10) - 1;
    return AR_MONTHS[mi] ? AR_MONTHS[mi] + ' ' + m[1] : S.asOf;
  }
  function sfdaLink(txt) {
    return '<a class="eda-link" href="' + SFDA_URL + '" target="_blank" rel="noopener noreferrer">' + txt + '</a>';
  }

  var ROUTE_AR = {
    'ORAL.SOLID': 'فموي — صلب',
    'ORAL.LIQUID': 'فموي — سائل',
    'TOPICAL': 'استخدام خارجي',
    'INJECTION': 'حقن',
    'EYE': 'قطرة عين',
    'EAR': 'قطرة أذن',
    'RECTAL': 'شرجي',
    'VAGINAL': 'مهبلي',
    'SPRAY': 'بخاخ',
    'MOUTH': 'فموي — غرغرة',
    'SOAP': 'صابون',
    'EFF': 'فموي — فوار',
    'UNKNOWN': 'غير محدد'
  };
  function routeLabel(r) { return ROUTE_AR[routeOf(r)] || routeOf(r) || 'غير محدد'; }

  /* ---------- loading ---------- */

  function boot() {
    view.innerHTML = '<div class="skel">جاري تحميل قاعدة البيانات…</div>';
    fetch('data/drugs.json', { credentials: 'omit', cache: 'no-cache' })
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (d) {
        S.rows = d.rows;
        S.dict = d.dict;
        S.forms = d.forms || {};
        S.asOf = d.asOf || '';
        S.src = d.src || '';
        index();
        S.ready = true;
        var ft = document.getElementById('ft-asof');
        if (ft) ft.textContent = priceAsOfLabel();
        route();
      })
      .catch(function (e) {
        S.error = true;
        view.innerHTML = '<div class="empty"><div class="e-t">تعذّر تحميل البيانات</div><div style="margin-top:6px">افتح الصفحة مرة أخرى مع اتصال بالإنترنت لتخزين البيانات على الجهاز.</div></div>';
        console.error(e);
      });
  }

  function index() {
    var n = S.rows.length;
    S.mfrGroups = new Map();
    S.mfrNames = new Map();
    S.nEn = new Array(n);
    S.nBrand = new Array(n);
    S.nAr = new Array(n);
    S.nSci = new Array(n);
    S.nMfr = new Array(n);
    var sciSeen = new Map();
    for (var i = 0; i < n; i++) {
      var r = S.rows[i];
      S.nEn[i] = norm(r[0] + ' ' + (r[1] || ''));
      S.nBrand[i] = norm(r[0]);
      S.nAr[i] = norm(r[2] || '');
      var sci = sciOf(r);
      S.nSci[i] = norm(sci);
      S.nMfr[i] = norm(mfrOf(r));
      if (S.nMfr[i]) {
        var mg = S.mfrGroups.get(S.nMfr[i]);
        if (!mg) { mg = []; S.mfrGroups.set(S.nMfr[i], mg); S.mfrNames.set(S.nMfr[i], mfrOf(r)); }
        mg.push(i);
      }
      var fk = famKey(r);
      if (fk) {
        var fl = S.famGroups.get(fk);
        if (!fl) { fl = []; S.famGroups.set(fk, fl); }
        fl.push(i);
      }
      if (sci) {
        var g = S.molGroups.get(r[3]);
        if (!g) { g = []; S.molGroups.set(r[3], g); }
        g.push(i);
        if (!sciSeen.has(r[3])) sciSeen.set(r[3], S.nSci[i]);
      }
    }
    S.sciNorm = [];
    S.molGroups.forEach(function (list, idx) {
      S.sciNorm.push({ i: idx, n: sciSeen.get(idx), count: list.length });
    });
  }

  /* ---------- therapeutic families ---------- */

  // Therapeutic family comes straight from the ATC group (level 1) that the
  // build step writes into the class dictionary: one Arabic label per letter.
  function famKey(r) { return clsOf(r) ? String(r[5]) : ''; }
  function famAr(key) { return S.dict.cls[+key] || ''; }

  function familyOf(r) {
    var fk = famKey(r);
    if (!fk) return null;
    var all = S.famGroups.get(fk) || [];
    var sameForm = [], anyForm = [];
    for (var i = 0; i < all.length; i++) {
      var x = row(all[i]);
      if (r[3] && x[3] === r[3]) continue;
      anyForm.push(all[i]);
      if (x[8] === r[8]) sameForm.push(all[i]);
    }
    var narrow = sameForm.length >= 3;
    var items = narrow ? sameForm : anyForm;
    if (items.length < 3) return null;
    var withU = 0;
    for (var j = 0; j < items.length; j++) { if (row(items[j])[11] > 0) withU++; }
    var byUnit = withU >= Math.max(2, Math.ceil(items.length * 0.7));
    items.sort(function (a, b) {
      var pa = priceKey(a, byUnit), pb = priceKey(b, byUnit);
      return pa === pb ? 0 : (pa < pb ? -1 : 1);
    });
    var total = items.length;
    if (items.length > 60) items = items.slice(0, 60);
    return { key: fk, ar: famAr(fk), items: items, total: total, byUnit: byUnit, narrow: narrow };
  }

  function wildRe(tok) {
    var esc = tok.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\\\*/g, '.*');
    try { return new RegExp(esc); } catch (e) { return null; }
  }

  function wildHit(i, re) {
    var f = [S.nBrand[i], S.nEn[i], S.nAr[i], S.nSci[i], S.nMfr[i]];
    for (var k = 0; k < f.length; k++) {
      var v = f[k];
      if (!v) continue;
      if (re.test(v)) return true;
    }
    return false;
  }

  /* ---------- search ---------- */

  function scoreField(hay, tok, w) {
    if (!hay) return 0;
    if (hay === tok) return 100 * w;
    if (hay.indexOf(tok) === 0) return 82 * w;
    var at = hay.indexOf(tok);
    if (at > 0) {
      var boundary = hay.charAt(at - 1) === ' ';
      return (boundary ? 70 : 54) * w;
    }
    if (tok.length >= 3) {
      var need = tok.length <= 4 ? 0.8 : (tok.length <= 6 ? 0.68 : 0.6);
      if (dice(hay, tok) >= need) return 20 * w;
    }
    return 0;
  }

  function bigrams(s) {
    var out = new Set();
    for (var i = 0; i < s.length - 1; i++) out.add(s.slice(i, i + 2));
    return out;
  }
  var diceCache = new Map();
  function dice(hay, tok) {
    var words = hay.split(' ');
    var best = 0;
    for (var w = 0; w < words.length; w++) {
      var word = words[w];
      if (Math.abs(word.length - tok.length) > 4) continue;
      var key = word + '|' + tok;
      var v = diceCache.get(key);
      if (v === undefined) {
        var a = bigrams(word), b = bigrams(tok), shared = 0;
        b.forEach(function (g) { if (a.has(g)) shared++; });
        v = (a.size + b.size) ? (2 * shared) / (a.size + b.size) : 0;
        diceCache.set(key, v);
      }
      if (v > best) best = v;
    }
    return best;
  }

  function search(q) {
    var raw = String(q).trim().toLowerCase().split(/\s+/).filter(Boolean);
    var toks = [], wres = [];
    for (var ri = 0; ri < raw.length; ri++) {
      var rt = raw[ri];
      if (rt.indexOf('*') >= 0) {
        var rx = wildRe(rt);
        toks.push(null);
        if (rx) wres.push(rx);
      } else {
        var nt = norm(rt).replace(/^\u0627\u0644(?=..+$)/, '');
        if (nt) toks.push(nt);
      }
    }
    if (!toks.length && !wres.length) return { hits: [], mols: [] };
    var hits = [];
    for (var i = 0; i < S.rows.length; i++) {
      var total = 0, ok = true;
      for (var t = 0; t < toks.length; t++) {
        var tok = toks[t];
        if (tok === null) continue;
        var b = Math.max(
          scoreField(S.nAr[i], tok, 1.0),
          scoreField(S.nBrand[i], tok, 1.0),
          scoreField(S.nEn[i], tok, 0.9),
          scoreField(S.nSci[i], tok, 0.8),
          scoreField(S.nMfr[i], tok, 0.75)
        );
        if (b === 0) { ok = false; break; }
        total += b;
      }
      if (ok && wres.length) {
        for (var w = 0; w < wres.length; w++) {
          if (!wildHit(i, wres[w])) { ok = false; break; }
          total += 60;
        }
      }
      if (ok) hits.push([total, i]);
    }
    if (hits.length) {
      var solid = false;
      for (var h = 0; h < hits.length; h++) { if (hits[h][0] >= 40) { solid = true; break; } }
      if (solid) hits = hits.filter(function (x) { return x[0] >= 40; });
    }
    hits.sort(function (a, b) {
      if (b[0] !== a[0]) return b[0] - a[0];
      var ra = S.rows[a[1]], rb = S.rows[b[1]];
      var wa = S.nBrand[a[1]].split(' ').length, wb = S.nBrand[b[1]].split(' ').length;
      if (wa !== wb) return wa - wb;
      var cmp = S.nBrand[a[1]].localeCompare(S.nBrand[b[1]]);
      if (cmp) return cmp;
      return ra[7] - rb[7];
    });

    // ingredient matches: query equals / prefixes a molecule name
    var qn = norm(q);
    var mols = [];
    if (qn.length >= 4 && q.indexOf('*') < 0) {
      for (var m = 0; m < S.sciNorm.length; m++) {
        var sn = S.sciNorm[m];
        if (!sn.n) continue;
        if (sn.n === qn || sn.n.indexOf(qn) === 0 || (' ' + sn.n).indexOf(' ' + qn) > 0) {
          mols.push(sn);
        }
      }
      mols.sort(function (a, b) { return b.count - a.count; });
      mols = mols.slice(0, 2);
    }
    return { hits: hits, mols: mols };
  }

  /* ---------- shared partials ---------- */

  function rowHtml(i, opts) {
    var r = row(i);
    opts = opts || {};
    var sci = sciOf(r);
    var hasAr = !!(r[2] || '').trim();
    var sub = hasAr
      ? esc(r[0]) + (r[1] ? ' <span class="sp">' + esc(r[1]) + '</span>' : '')
      : esc(r[1] || '');
    var unit = hasUnitLine(r) ? '<small>' + perUnit(r[11]) + ' / ' + esc(r[12]) + '</small>' : '';
    return '<a class="row" href="#/d/' + i + '">' +
      '<div class="row-main">' +
      '<div class="nm">' + esc(arName(r)) + '</div>' +
      '<div class="sub">' + sub + '</div>' +
      (opts.mol !== false && sci ? '<span class="mol ltr">' + esc(shortSci(prettySci(sci))) + '</span>' : '') +
      '</div>' +
      '<div class="px"><b class="num">' + money(r[7]) + ' <i>ر.س</i></b>' + unit + '</div>' +
      '</a>';
  }

  function sortBarHtml() {
    function b(v, t) {
      return '<button type="button" data-sort="' + v + '"' + (S.sort === v ? ' class="on"' : '') + '>' + t + '</button>';
    }
    return '<div class="sortbar" role="group" aria-label="ترتيب النتائج">' +
      '<span class="sb-k">الترتيب</span>' + b('price', 'الأرخص أولاً') + b('alpha', 'أبجدي') + '</div>';
  }

  /* image search query: brand + strength + form, so a syrup never returns tablets */
  var FORM_EN = {
    tablet: 'tablets', caplet: 'tablets', capsule: 'capsules', eff: 'effervescent tablets',
    liquid: 'syrup', drops: 'drops', injection: 'injection', suppository: 'suppositories',
    cream: 'cream', ointment: 'ointment', gel: 'gel', spray: 'spray', sachet: 'sachets',
    solution: 'solution', lotion: 'lotion', shampoo: 'shampoo', soap: 'soap', patch: 'patch',
    powder: 'powder', mouthwash: 'mouthwash', nebulizer: 'nebulizer solution', pessary: 'pessaries',
    foam: 'foam', serum: 'serum', oil: 'oil', paste: 'paste', emulsion: 'emulsion'
  };
  var SPEC_FORM = [
    [/SUSP/, 'suspension'], [/SYRUP|SYR\b/, 'syrup'], [/SOLUTION|SOLN/, 'solution'],
    [/F\.C\.TABS?|FILM/, 'film-coated tablets'], [/TABS?\b/, 'tablets'], [/CAPS?\b/, 'capsules'],
    [/SUPP/, 'suppositories'], [/INJ|VIAL|AMP/, 'injection'], [/CREAM/, 'cream'],
    [/OINT/, 'ointment'], [/GEL/, 'gel'], [/SPRAY/, 'spray'], [/SACHET/, 'sachets'],
    [/POWDER/, 'powder'], [/DROPS?\b/, 'drops'], [/EFF/, 'effervescent tablets']
  ];
  function formWordEn(r) {
    var spec = (r[1] || '').toUpperCase();
    for (var i = 0; i < SPEC_FORM.length; i++) {
      if (SPEC_FORM[i][0].test(spec)) return SPEC_FORM[i][1];
    }
    return FORM_EN[r[8]] || '';
  }
  var FORM_IN_NAME = /TABLET|TABS?\b|CAPSULE|CAPS?\b|SYRUP|SUSP|SOLUTION|SOLN|INJ|CREAM|OINT|GEL|SPRAY|SACHET|POWDER|DROPS?\b|INHALER|SHAMPOO|WASH|SUPPOSITOR|LOTION|SOAP/;
  function imgQuery(r) {
    var base = r[0] || '';
    var spec = r[1] || '';
    if (spec) {
      var k = base.toUpperCase().indexOf(spec.toUpperCase());
      if (k > 0) base = base.slice(0, k).trim();
    }
    var parts = [base];
    var flatBase = base.replace(/\s+/g, '').toUpperCase();
    if (r[9] && flatBase.indexOf(r[9].replace(/\s+/g, '').toUpperCase()) < 0) parts.push(r[9]);
    if (!FORM_IN_NAME.test(base.toUpperCase())) {
      var fw = formWordEn(r);
      if (fw) parts.push(fw);
    }
    return parts.join(' ').replace(/\s+/g, ' ').trim();
  }

  function molBtnHtml(r) {
    if (!r[3]) return '';
    var list = S.molGroups.get(r[3]) || [];
    if (list.length < 2) return '';
    return '<a class="mol-btn" href="#/m/' + r[3] + '">كل الأدوية بنفس المادة الفعالة' +
      '<span class="mb-n num">' + list.length + '</span></a>';
  }

  function molCardHtml(m) {
    var name = prettySci(S.dict.sci[m.i]);
    return '<a class="mol-card" href="#/m/' + m.i + '">' +
      '<div class="mc-l"><div class="mc-k">مادة فعالة</div>' +
      '<div class="mc-n ltr">' + esc(name) + '</div>' +
      '<div class="mc-c">' + m.count + ' دواء بنفس التركيب</div></div>' +
      '<span class="mc-go"><svg viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></svg></span>' +
      '</a>';
  }

  /* ---------- views ---------- */

  function renderHome() {
    var n = S.rows.length.toLocaleString('en-US');
    var chips = ['Panadol', 'Augmentin', 'Concor', 'فولتارين', 'نيكسيوم', 'Insulin'];
    var html = '<div class="hero">' +
      '<h1>دليل سريع لأدوية السوق السعودي</h1>' +
      '<p>ابحث بالاسم التجاري أو المادة الفعالة أو الشركة، وشاهد البدائل بنفس الشكل والتركيز مرتبة بالسعر.</p>' +
      '</div>' +
      '<div class="fact-strip">' +
      '<div><span>أدوية</span><b class="num">' + n + '</b></div>' +
      '<div><span>آخر تحديث للأسعار</span><b>' + esc(priceAsOfLabel()) + '</b></div>' +
      '<div><span>إعلانات</span><b>لا يوجد</b></div>' +
      '</div>' +
      '<div class="sec-t">جرّب</div><div class="chips">' +
      chips.map(function (c) { return '<button class="chip" data-q="' + esc(c) + '">' + esc(c) + '</button>'; }).join('') +
      '</div>' +
      '<div class="sec-t">كيف تستخدمه</div>' +
      '<div class="card pad"><ol class="how">' +
      '<li>اكتب اسم الدواء أو المادة الفعالة أو الشركة، بالعربي أو الإنجليزي.</li>' +
      '<li>افتح صفحة الدواء: السعر المرجعي، والبدائل بنفس المادة الفعالة والشكل والتركيز مرتبة بسعر الوحدة.</li>' +
      '<li>ثبّت التطبيق على الشاشة الرئيسية، ويعمل بعدها بدون إنترنت.</li>' +
      '</ol><div class="hint-star">غير متأكد من الحروف؟ اكتب <b>*</b> بدل الناقص: ' +
      '<span class="ltr">*gm*n*600</span> يعرض أوجمنتين 600.</div></div>' +
      '<div class="note">' +
      '<b>المصدر:</b> قائمة الأدوية البشرية المسجلة في الهيئة العامة للغذاء والدواء، والأسعار كما وردت فيها بتاريخ ' + esc(priceAsOfLabel()) + '. ' + sfdaLink('قائمة الهيئة') + '<br>' +
      '<b>تنبيه:</b> الأسعار المرجعية الرسمية وقد تتغير، والبيانات للاستخدام المهني كمرجع فقط. ' +
      'لا تُستخدم كتوصية علاجية — القرار النهائي للطبيب أو الصيدلي.</div>';
    view.innerHTML = html;
    view.querySelectorAll('.chip').forEach(function (b) {
      b.addEventListener('click', function () {
        qInput.value = b.getAttribute('data-q');
        syncDir(qInput.value);
        qInput.focus();
        go('#/s/' + encodeURIComponent(qInput.value));
      });
    });
    document.title = 'دليل الدوا السعودي — أسعار وبدائل الأدوية في السعودية';
  }

  function renderCompany(name) {
    var nn = norm(name);
    var list = S.mfrGroups.get(nn) || [];
    if (!list.length) { renderNotFound(); return; }
    var disp = S.mfrNames.get(nn) || name;
    var shown = list;
    var html = '<div class="res-head"><span class="c">' + list.length.toLocaleString('en-US') + ' دواء</span>' +
      '<span class="c">شركة <span class="ltr">' + esc(disp) + '</span></span></div>' +
      '<div class="list">' + shown.map(function (i) { return rowHtml(i); }).join('') + '</div>' +
      '<div class="note quiet">كل الأدوية المسجلة باسم الشركة دي في القاعدة. الأسعار كما وردت في قائمة الهيئة وقد تتغير.</div>';
    view.innerHTML = html;
    document.title = 'أدوية شركة ' + disp + ' — دليل الدوا السعودي';
    window.scrollTo(0, 0);
  }

  function sciCounts(idxs) {
    var m = new Map();
    idxs.forEach(function (i) {
      var k = row(i)[3];
      if (k == null || k < 0) return;
      m.set(k, (m.get(k) || 0) + 1);
    });
    return m;
  }

  function matchesFilters(i) {
    var r = row(i);
    if (S.filterSci != null && r[3] !== S.filterSci) return false;
    if (S.minP != null && r[7] < S.minP) return false;
    if (S.maxP != null && r[7] > S.maxP) return false;
    return true;
  }

  function countFilters(lo, hi) {
    var n = 0;
    for (var i = 0; i < S.base.length; i++) {
      var j = S.base[i];
      var r = row(j);
      if (S.filterSci != null && r[3] !== S.filterSci) continue;
      if (lo != null && r[7] < lo) continue;
      if (hi != null && r[7] > hi) continue;
      n++;
    }
    return n;
  }

  function brandChips(q, topIdx) {
    if (topIdx == null) return '';
    var r = row(topIdx);
    var qn = norm(q);
    var bn = S.nBrand[topIdx];
    if (!qn || !bn) return '';
    if (bn !== qn && bn.indexOf(qn) !== 0) return '';
    var sci = r[3];
    if (sci == null || sci < 0) return '';
    var list = S.molGroups.get(sci) || [];
    var seen = {}, picks = [];
    for (var k = 0; k < list.length; k++) {
      var j = list[k];
      var b = S.nBrand[j];
      if (!b || b === bn || seen[b]) continue;
      seen[b] = 1;
      picks.push(j);
    }
    if (!picks.length) return '';
    picks.sort(function (a, b) { return row(a)[7] - row(b)[7]; });
    picks = picks.slice(0, 6);
    return '<div class="bchips"><span class="bc-k">بدائل بنفس المادة الفعالة</span>' +
      picks.map(function (j) {
        return '<button type="button" class="chip bchip" data-q="' + esc(row(j)[0]) + '">' + esc(arName(row(j))) + '</button>';
      }).join('') + '</div>';
  }

  function panelHtml(counts, lo, hi) {
    if (S.panel === 'sci') {
      var q = S.fq || '';
      var qn = norm(q);
      var items = [];
      counts.forEach(function (c, k) {
        var name = S.dict.sci[k] || '';
        if (!name) return;
        if (qn && norm(name).indexOf(qn) < 0) return;
        items.push([k, name, c]);
      });
      items.sort(function (a, b) { return b[2] - a[2]; });
      var total = items.length;
      var shown = items.slice(0, 60);
      return '<div class="panel-in">' +
        '<input type="search" id="fq" class="fq" placeholder="ابحث في المواد الفعالة" value="' + esc(q) + '">' +
        '<div class="sci-list">' + shown.map(function (it) {
          return '<button type="button" class="sci-item' + (S.filterSci === it[0] ? ' on' : '') + '" data-sci="' + it[0] + '">' +
            '<span class="ltr">' + esc(prettySci(it[1])) + '</span><span class="cnt num">' + it[2] + '</span></button>';
        }).join('') +
        (total > shown.length ? '<div class="more">و ' + (total - shown.length) + ' مادة أخرى — اكتب في البحث</div>' : '') +
        '</div></div>';
    }
    if (S.panel === 'price') {
      var l = Math.floor(lo), h = Math.ceil(hi);
      if (h <= l) h = l + 1;
      var a = S.minP == null ? l : Math.max(l, S.minP);
      var b = S.maxP == null ? h : Math.min(h, S.maxP);
      var n = countFilters(Math.round(a), Math.round(b));
      return '<div class="panel-in">' +
        '<div class="pr-row"><span>من</span><b class="num" id="pmin">' + Math.round(a) + '</b>' +
        '<span>إلى</span><b class="num" id="pmax">' + Math.round(b) + '</b><span>ر.س</span></div>' +
        '<input type="range" class="rng" id="rmin" min="' + l + '" max="' + h + '" step="1" value="' + Math.round(a) + '">' +
        '<input type="range" class="rng" id="rmax" min="' + l + '" max="' + h + '" step="1" value="' + Math.round(b) + '">' +
        '<button type="button" class="apply" id="papply" data-price-apply="1" data-lo="' + Math.round(a) + '" data-hi="' + Math.round(b) + '">' +
        (n ? 'عرض ' + n + ' نتيجة' : 'لا نتائج في هذا النطاق') + '</button>' +
        '</div>';
    }
    return '';
  }

  function renderSearch(q) {
    if (q !== S.curQ) { S.curQ = q; S.filterSci = null; S.minP = null; S.maxP = null; S.panel = ''; S.fq = ''; }
    var res = search(q);
    S.base = res.hits.map(function (h) { return h[1]; });
    var counts = sciCounts(S.base);
    var idxs = S.base.filter(matchesFilters);
    var lo = Infinity, hi = 0;
    for (var i = 0; i < S.base.length; i++) {
      var pr = row(S.base[i])[7];
      if (pr > 0) { if (pr < lo) lo = pr; if (pr > hi) hi = pr; }
    }
    if (!isFinite(lo)) { lo = 0; hi = 0; }
    var filtered = S.filterSci != null || S.minP != null || S.maxP != null;

    var html = '';
    if (res.mols.length) html += res.mols.map(molCardHtml).join('');
    html += '<div class="res-head"><span class="c">' +
      (idxs.length ? idxs.length.toLocaleString('en-US') + ' نتيجة' : 'لا توجد نتائج') +
      '</span><span class="c">' + esc(q) + '</span></div>';

    if (!idxs.length) {
      html += '<div class="card empty"><div class="e-t">لا يوجد دواء بهذا الاسم</div>' +
        '<div style="margin-top:6px">جرّب جزءاً من الاسم أو المادة الفعالة بالإنجليزي، مثل Panadol.</div></div>';
      view.innerHTML = html;
      document.title = q + ' — دليل الدوا السعودي';
      return;
    }

    html += brandChips(q, idxs[0]);

    if (S.base.length > 1) {
      var sciLabel = S.filterSci != null ? prettySci(S.dict.sci[S.filterSci] || '') : '';
      html += '<div class="filters">' +
        '<button type="button" class="fbtn' + (S.panel === 'sci' ? ' open' : '') + (S.filterSci != null ? ' on' : '') + '" data-panel="sci">' +
        (S.filterSci != null ? 'المادة: <span class="ltr">' + esc(shortSci(sciLabel, 22)) + '</span>' : 'المادة الفعالة') +
        '<span class="fb-n">' + counts.size + '</span></button>' +
        '<button type="button" class="fbtn' + (S.panel === 'price' ? ' open' : '') + ((S.minP != null || S.maxP != null) ? ' on' : '') + '" data-panel="price">' +
        ((S.minP != null || S.maxP != null) ? 'السعر: ' + money(S.minP == null ? lo : S.minP) + '–' + money(S.maxP == null ? hi : S.maxP) : 'السعر') +
        '</button>' +
        (filtered ? '<button type="button" class="fbtn clr" data-clear="1">مسح</button>' : '') +
        '</div>' + panelHtml(counts, lo, hi);
    }

    var shown = idxs.slice(0, MAX_ROWS);
    html += '<div class="list">' + shown.map(function (i) { return rowHtml(i); }).join('') +
      (idxs.length > MAX_ROWS ? '<div class="more">تعرض أول ' + MAX_ROWS + ' نتيجة من ' + idxs.length + ' — أكمل الاسم لنتائج أدق</div>' : '') +
      '</div>';
    view.innerHTML = html;
    document.title = q + ' — دليل الدوا السعودي';
    wireSearch();
  }

  function wireSearch() {
    var fq = document.getElementById('fq');
    if (fq) {
      fq.addEventListener('input', function () {
        S.fq = this.value;
        var counts = sciCounts(S.base);
        var qn = norm(S.fq);
        var items = [];
        counts.forEach(function (c, k) {
          var name = S.dict.sci[k] || '';
          if (!name) return;
          if (qn && norm(name).indexOf(qn) < 0) return;
          items.push([k, name, c]);
        });
        items.sort(function (a, b) { return b[2] - a[2]; });
        var total = items.length;
        var shown = items.slice(0, 60);
        var list = document.querySelector('.sci-list');
        if (list) {
          list.innerHTML = shown.map(function (it) {
            return '<button type="button" class="sci-item' + (S.filterSci === it[0] ? ' on' : '') + '" data-sci="' + it[0] + '">' +
              '<span class="ltr">' + esc(prettySci(it[1])) + '</span><span class="cnt num">' + it[2] + '</span></button>';
          }).join('') +
          (total > shown.length ? '<div class="more">و ' + (total - shown.length) + ' مادة أخرى — اكتب في البحث</div>' : '');
        }
      });
    }
    var rmin = document.getElementById('rmin'), rmax = document.getElementById('rmax');
    if (rmin && rmax) {
      var upd = function (e) {
        var a = +rmin.value, b = +rmax.value;
        if (a > b) {
          if (e && e.target === rmin) { b = a; rmax.value = b; } else { a = b; rmin.value = a; }
        }
        document.getElementById('pmin').textContent = a;
        document.getElementById('pmax').textContent = b;
        var n = countFilters(a, b);
        var btn = document.getElementById('papply');
        btn.setAttribute('data-lo', a); btn.setAttribute('data-hi', b);
        btn.textContent = n ? 'عرض ' + n + ' نتيجة' : 'لا نتائج في هذا النطاق';
      };
      rmin.addEventListener('input', upd);
      rmax.addEventListener('input', upd);
    }
  }

  function groupKey(r) { return (r[8] || 'other') + '|' + (r[9] || ''); }

  function useUnitPrice(items) {
    var withPpu = 0;
    for (var i = 0; i < items.length; i++) { if (row(items[i])[11] > 0) withPpu++; }
    return withPpu >= Math.max(2, Math.ceil(items.length * 0.7));
  }

  function priceKey(i, byUnit) {
    var r = row(i);
    return byUnit ? (r[11] || Infinity) : r[7];
  }

  function buildGroups(idxs, currentIdx) {
    var map = new Map();
    idxs.forEach(function (i) {
      var k = groupKey(row(i));
      if (!map.has(k)) map.set(k, []);
      map.get(k).push(i);
    });
    var groups = [];
    map.forEach(function (list, k) {
      var parts = k.split('|');
      var byUnit = useUnitPrice(list);
      if (S.sort === 'alpha') {
        list.sort(function (a, b) {
          return arName(row(a)).localeCompare(arName(row(b)), 'ar');
        });
      } else {
        list.sort(function (a, b) {
          if (currentIdx != null) {
            if (a === currentIdx) return -1;
            if (b === currentIdx) return 1;
          }
          var pa = priceKey(a, byUnit), pb = priceKey(b, byUnit);
          return pa === pb ? 0 : (pa < pb ? -1 : 1);
        });
      }
      var knownForm = parts[0] && parts[0] !== 'other';
      var knownStrength = !!parts[1];
      var cur = currentIdx != null ? row(currentIdx) : null;
      var sameAsCur = !cur || (cur[8] === parts[0] && (cur[9] || '') === parts[1]);
      var why = '';
      if (!knownStrength) why = 'تركيز غير محدد';
      else if (!knownForm) why = 'شكل غير محدد';
      else if (cur && !sameAsCur) why = cur[8] !== parts[0] ? 'شكل مختلف' : 'تركيز مختلف';
      groups.push({
        form: parts[0], strength: parts[1], items: list, byUnit: byUnit,
        comparable: knownForm && knownStrength && list.length >= 2 && sameAsCur,
        refWhy: why
      });
    });
    groups.sort(function (a, b) {
      var ca = currentIdx != null && a.items.indexOf(currentIdx) >= 0 ? 1 : 0;
      var cb = currentIdx != null && b.items.indexOf(currentIdx) >= 0 ? 1 : 0;
      if (ca !== cb) return cb - ca;
      if (a.items.length !== b.items.length) return b.items.length - a.items.length;
      return a.form.localeCompare(b.form);
    });
    return groups;
  }

  function refReason(r, refForm, refStrength) {
    var st = r[9] || '';
    if (!st) return 'تركيز غير محدد';
    if (refForm && r[8] !== refForm) return 'شكل مختلف';
    if (refStrength && st !== refStrength) return 'تركيز مختلف';
    return 'مرجع فقط';
  }

  function altListHtml(g, currentIdx) {
    var byUnit = g.byUnit != null ? g.byUnit : useUnitPrice(g.items);
    var comparable = g.comparable !== false;
    var showRef = !comparable && g.refWhy !== '';
    var best = null, bestP = Infinity;
    if (comparable) {
      g.items.forEach(function (i) {
        var p = priceKey(i, byUnit);
        if (p < bestP) { bestP = p; best = i; }
      });
    }
    var shown = g.items.slice(0, GROUP_CAP);
    var rest = g.items.slice(GROUP_CAP);
    function item(i) {
      var r = row(i);
      var p = priceKey(i, byUnit);
      var isCur = i === currentIdx;
      var isBest = comparable && i === best;
      var diff = (comparable && bestP > 0 && isFinite(p) && p > bestP) ? Math.round((p / bestP - 1) * 100) : 0;
      var why = comparable ? '' : (g.refWhy !== undefined ? g.refWhy : refReason(r, g.refForm, g.refStrength));
      return '<a class="alt' + (isCur ? ' cur' : '') + '" href="#/d/' + i + '">' +
        '<div><div class="an">' + esc(arName(r)) +
        (isBest ? '<span class="badge">الأرخص</span>' : '') +
        (isCur ? '<span class="badge here">الحالي</span>' : '') +
        '</div><div class="ab">' + esc(r[0]) + (r[1] ? ' · <span class="ltr">' + esc(r[1]) + '</span>' : '') + '</div></div>' +
        '<div class="ap"><b class="num">' + money(r[7]) + '</b>' +
        (hasUnitLine(r) ? '<small>' + perUnit(r[11]) + ' / ' + esc(r[12]) + '</small>' : '') +
        (diff ? '<small class="diff" dir="ltr">+' + diff + '%</small>' : '') +
        (why ? '<small class="why">' + why + '</small>' : '') +
        '</div></a>';
    }
    var html = '<div class="card list">' + shown.map(item).join('');
    if (rest.length) {
      html += '<details class="more-alt"><summary>عرض ' + rest.length + ' بديل آخر</summary>' + rest.map(item).join('') + '</details>';
    }
    html += '</div>';
    if (showRef) {
      html += '<div class="note quiet ref-note">مرجع فقط — مش بديل مباشر. راجع الطبيب أو الصيدلي قبل الصرف.</div>';
    }
    return html;
  }

  function renderMolecule(sciIdx) {
    var list = S.molGroups.get(sciIdx) || [];
    var name = prettySci(S.dict.sci[sciIdx] || '');
    if (!list.length) { renderNotFound(); return; }
    var prices = list.map(function (i) { return row(i)[7]; }).filter(Boolean);
    var lo = Math.min.apply(null, prices), hi = Math.max.apply(null, prices);
    var html = '<div class="dp-top"><h1 class="dp-name ltr">' + esc(name) + '</h1>' +
      '<div class="dp-en">' + list.length + ' دواء مسجل بنفس المادة الفعالة · من ' + money(lo) + ' إلى ' + money(hi) + ' ر.س</div>' +
      '<a class="back" href="#/"><svg viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></svg> بحث جديد</a></div>';
    html += sortBarHtml() +
      '<div class="lead-note">مقارنة سعر بس: الأرخص والفرق بيتحسبوا جوّه نفس الشكل والتركيز بالظبط. أي شكل أو تركيز مختلف مرجع فقط.</div>';
    var groups = buildGroups(list, null);
    groups.forEach(function (g) {
      html += '<div class="grp"><div class="grp-h"><span class="gt">' + esc(S.forms[g.form] || S.forms.other) + '</span>' +
        (g.strength ? '<span class="gs ltr">' + esc(g.strength) + '</span>' : '<span class="gs">تركيز غير محدد</span>') +
          (g.comparable || g.refWhy === '' ? '' : '<span class="badge ref">مرجع فقط</span>') +
        (g.byUnit && S.sort === 'price' ? '<span class="gu">بسعر الوحدة</span>' : '') +
        '<span class="gc">' + g.items.length + '</span></div>' + altListHtml(g, null) + '</div>';
    });
    html += '<div class="note">' + (S.sort === 'alpha'
      ? 'كل مجموعة بنفس الشكل والتركيز، ومرتبة أبجدياً. '
      : 'كل مجموعة بنفس الشكل والتركيز، ومرتبة بسعر الوحدة (قرص/كبسولة/كيس/مل). ') +
      'إذا لم يكن حجم العبوة واضحاً في اسم الصنف، تُرتَّب بسعر العبوة دون نسبة فرق. ' +
      'الأسعار المرجعية الرسمية وقد تتغير — راجع السعر قبل البيع.</div>';
    view.innerHTML = html;
    document.title = name + ' — دليل الدوا السعودي';
  }

  function renderDrug(i) {
    var r = row(i);
    if (!r) { renderNotFound(); return; }
    var sci = sciOf(r);
    var facts = [];
    if (sci) facts.push(['المادة الفعالة', '<a class="fact-link ltr" href="#/m/' + r[3] + '">' + esc(prettySci(sci)) + '</a>']);
    if (mfrOf(r)) facts.push(['الشركة', '<a class="fact-link ltr" href="#/c/' + encodeURIComponent(mfrOf(r)) + '">' + esc(mfrOf(r)) + '</a>']);
    if (formLabel(r)) facts.push(['الشكل', esc(formLabel(r)) + (r[9] ? ' · <span class="ltr">' + esc(r[9]) + '</span>' : '')]);
    if (r[10]) facts.push(['العبوة', '<span class="num">' + r[10] + '</span> ' + esc(unitWord(r))]);
    if (routeLabel(r)) facts.push(['طريقة الاستخدام', esc(routeLabel(r))]);
    if (clsOf(r)) facts.push(['التصنيف', '<span class="ltr">' + esc(prettyCls(clsOf(r))) + '</span>']);

    var warn = '<div class="note"><b>تنبيه:</b> هذه معلومات مرجعية فقط وليست توصية طبية. ' +
      'السعر المرجعي من بيانات ' + esc(priceAsOfLabel()) + ' وقد يكون تغيّر. ' +
      'السعر الرسمي تحدده الهيئة العامة للغذاء والدواء، والمرجع النهائي هو السعر المطبوع على العلبة. ' +
      sfdaLink('تحقق من الصنف في قائمة الهيئة') + '</div>';

    var html = '<div class="dp-top">' +
      '<h1 class="dp-name">' + esc(arName(r)) + '</h1>' +
      '<div class="dp-en ltr">' + esc(r[0]) + '</div>' +
      (r[1] ? '<div class="dp-spec ltr">' + esc(r[1]) + '</div>' : '') +
      '<a class="img-link" href="https://www.google.com/search?tbm=isch&amp;q=' + encodeURIComponent(imgQuery(r)) +
      '" target="_blank" rel="noopener noreferrer"><span>صور الدواء</span><span class="il-src">على جوجل</span></a>' +
      '</div>' +
      '<div class="price-card">' +
      '<div><div class="pl-k">السعر المرجعي</div>' +
      '<div class="pl-v num">' + money(r[7]) + ' <i>ر.س</i></div>' +
      '<div class="pl-d">آخر تحديث للأسعار: ' + esc(priceAsOfLabel()) + '</div></div>' +
      (hasUnitLine(r) ? '<div class="pl-side"><div class="u num">' + perUnit(r[11]) + ' ر.س</div><div class="uk">سعر ' + esc(r[12]) + '</div></div>' : '') +
      '</div>' +
      molBtnHtml(r) +
      '<div class="facts">' + facts.map(function (f) {
        return '<dl class="fact"><dt>' + f[0] + '</dt><dd>' + f[1] + '</dd></dl>';
      }).join('') + '</div>' +
      warn;

    if (sci && (S.molGroups.get(r[3]) || []).length > 1) {
      var list = S.molGroups.get(r[3]);
      var groups = buildGroups(list, i);
      var total = list.length - 1;
      html += '<div class="sec-t">البدائل بنفس المادة الفعالة · ' + total + ' دواء</div>' + sortBarHtml();
      html += '<div class="lead-note">مقارنة سعر بس: الأرخص والفرق بيتحسبوا جوّه نفس الشكل والتركيز بالظبط. أي شكل أو تركيز مختلف مرجع فقط ومش بديل مباشر.</div>';
      groups.forEach(function (g) {
        html += '<div class="grp" style="margin-top:10px"><div class="grp-h"><span class="gt">' +
          esc(S.forms[g.form] || S.forms.other) + '</span>' +
          (g.strength ? '<span class="gs ltr">' + esc(g.strength) + '</span>' : '<span class="gs">تركيز غير محدد</span>') +
          (g.comparable || g.refWhy === '' ? '' : '<span class="badge ref">مرجع فقط</span>') +
          '<span class="gc">' + g.items.length + '</span></div>' + altListHtml(g, i) + '</div>';
      });
    } else {
      html += '<div class="note quiet" style="margin-top:14px">لا تتوفر بدائل مسجلة بنفس المادة الفعالة لهذا الدواء في القاعدة.</div>';
    }

    var fam = familyOf(r);
    if (fam) {
      html += '<div class="sec-t">من نفس العائلة الدوائية · ' + esc(fam.ar) + ' · ' + fam.total + ' دواء</div>' +
        '<div class="lead-note">مقارنة سعر بس — دي تركيبات مختلفة، مرجع فقط.</div>' +
        altListHtml({ items: fam.items, byUnit: fam.byUnit, comparable: false, refWhy: '' }, null) +
        '<div class="note quiet">أدوية تُستخدم في نفس المجموعة العلاجية' + (fam.narrow ? ' وبنفس الشكل' : '') + ' لكن بتركيبات مختلفة — ليست بدائل مباشرة. ' +
        (fam.total > fam.items.length ? 'معروض أرخص ' + fam.items.length + ' من ' + fam.total + '. ' : '') +
        'راجع الطبيب أو الصيدلي.</div>';
    }

    view.innerHTML = html;
    document.title = arName(r) + ' — دليل الدوا السعودي';
    window.scrollTo(0, 0);
  }

  var UNIT_WORDS = { 'قرص': 'قرص', 'كبسولة': 'كبسولة', 'كيس': 'كيس', 'لبوسة': 'لبوسة', 'أمبول': 'أمبول', 'لاصقة': 'لاصقة', 'مل': 'مل', 'جم': 'جم' };
  function unitWord(r) { return UNIT_WORDS[r[12]] || ''; }

  function renderNotFound() {
    view.innerHTML = '<div class="empty"><div class="e-t">الصفحة غير موجودة</div>' +
      '<div style="margin-top:8px"><a href="#/" style="color:var(--accent)">ارجع للبحث</a></div></div>';
  }

  /* ---------- routing ---------- */

  function go(hash) {
    if (location.hash === hash) { route(); return; }
    location.hash = hash;
  }

  function route() {
    if (!S.ready) return;
    var h = location.hash.replace(/^#/, '') || '/';
    var sm = h.match(/[?&]sort=(alpha|price)/);
    if (sm) S.sort = sm[1];
    h = h.split('?')[0];
    var parts = h.split('/').filter(function (x) { return x !== ''; });
    if (parts[0] === 'd' && parts[1] != null) {
      renderDrug(parseInt(parts[1], 10));
    } else if (parts[0] === 'm' && parts[1] != null) {
      renderMolecule(parseInt(parts[1], 10));
    } else if (parts[0] === 'c' && parts[1] != null) {
      renderCompany(decodeURIComponent(parts.slice(1).join('/')));
    } else if (parts[0] === 's' && parts[1] != null) {
      var q = decodeURIComponent(parts.slice(1).join('/'));
      qInput.value = q;
      syncDir(q);
      renderSearch(q);
    } else {
      renderHome();
    }
  }

  /* ---------- input ---------- */

  var tId = null;

  function syncDir(v) {
    qInput.dir = v && !/[\u0600-\u06FF]/.test(v) ? 'ltr' : 'rtl';
  }

  qInput.addEventListener('input', function () {
    var v = qInput.value.trim();
    syncDir(v);
    qClear.hidden = !v;
    clearTimeout(tId);
    tId = setTimeout(function () {
      if (!S.ready) return;
      if (!v) { go('#/'); return; }
      var hash = '#/s/' + encodeURIComponent(v);
      history.replaceState(null, '', hash);
      renderSearch(v);
    }, 130);
  });

  qInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { qInput.blur(); }
    if (e.key === 'Escape') { qInput.value = ''; qClear.hidden = true; go('#/'); }
  });

  qClear.addEventListener('click', function () {
    qInput.value = '';
    qClear.hidden = true;
    go('#/');
    qInput.focus();
  });

  view.addEventListener('click', function (e) {
    var t = e.target && e.target.closest ? e.target : null;
    if (!t) return;
    var qb = t.closest('[data-q]');
    if (qb) {
      var qv = qb.getAttribute('data-q');
      qInput.value = qv;
      syncDir(qv);
      go('#/s/' + encodeURIComponent(qv));
      return;
    }
    var pb = t.closest('[data-panel]');
    if (pb) {
      var pv = pb.getAttribute('data-panel');
      S.panel = S.panel === pv ? '' : pv;
      renderSearch(S.curQ);
      return;
    }
    var sb = t.closest('[data-sci]');
    if (sb) {
      var sv = parseInt(sb.getAttribute('data-sci'), 10);
      S.filterSci = S.filterSci === sv ? null : sv;
      S.panel = '';
      renderSearch(S.curQ);
      return;
    }
    var ab = t.closest('[data-price-apply]');
    if (ab) {
      S.minP = parseInt(ab.getAttribute('data-lo'), 10);
      S.maxP = parseInt(ab.getAttribute('data-hi'), 10);
      S.panel = '';
      renderSearch(S.curQ);
      return;
    }
    var cb = t.closest('[data-clear]');
    if (cb) {
      S.filterSci = null; S.minP = null; S.maxP = null; S.panel = '';
      renderSearch(S.curQ);
      return;
    }
    var b = t.closest('[data-sort]');
    if (!b) return;
    var v = b.getAttribute('data-sort');
    if (v === S.sort) return;
    S.sort = v;
    var y = window.scrollY;
    var base = (location.hash.split('?')[0]) || '#/';
    history.replaceState(null, '', base + '?sort=' + v);
    route();
    window.scrollTo(0, y);
  });

  window.addEventListener('hashchange', route);

  /* ---------- service worker ---------- */

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('sw.js').catch(function () {});
    });
  }

  boot();
})();
