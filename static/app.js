'use strict';

/* File-print · 前端交互 */

const $ = (id) => document.getElementById(id);

const NUP_GRID = {
  1: [1, 1],
  2: [1, 2],
  4: [2, 2],
  6: [2, 3],
  9: [3, 3],
};

const PAPER_LABEL = {
  A4: 'A4',
  A3: 'A3',
  A5: 'A5',
  A6: 'A6',
  B5: 'B5',
  Letter: 'Letter',
  auto: '跟随首份',
};

const METHOD_LABEL = {
  sumatrapdf: 'SumatraPDF',
  ghostscript: 'Ghostscript',
  shellexecute: 'Windows 默认程序',
  none: '无可用通道',
};

const state = {
  items: [],
  bookletBackup: null,
  opts: {
    booklet: false,
    bookletBinding: "left",
    nup: 4,
    paper: 'A4',
    orientation: 'auto',
    margin_mm: 8,
    gutter_mm: 4,
    order: 'z',
    scale: 'fit',
    center: true,
    border: false,
    page_numbers: { enabled: false, start: 1, format: '{n}/{total}', size: 8 },
    watermark: { enabled: false, text: '仅供内部使用', opacity: 0.12, size: 48, angle: 45 },
    sheet_numbers: { enabled: false, format: '第 {n} 张 / 共 {total} 张', size: 8 },
    break_between_files: true,
  },
  previewTimer: 0,
  previewSeq: 0,
  previewAbort: null,
  lastPreviewError: '',
  busy: '',
  uploading: false,
  // 已送印（含排队中）的文件 id；打印中入队时据此只挑新文件，避免重复打印
  printedItemIds: new Set(),
  filter: '',
  selected: new Set(),
  selectionAnchor: -1,
  fileView: (function () { try { return localStorage.getItem('fileView') || 'list'; } catch (e) { return 'list'; } })(),
  clearTimer: 0,
  sortBy: 'name',
  sortDesc: false,
  fileDirection: 'forward',
  nameRank: null,
  dragId: null,
  pp: { token: '', total: 0, index: 0, nup: 1, zoom: 1, fit: true, loading: false, size: [] },
};

let printPollTimer = 0;
let printElapsedTimer = 0;
let printElapsedStart = 0;
let printElapsedJob = '';
let printJobId = '';
const printQueue = [];
let printAttentionData = null;
let lastAttentionPage = 0;
let reprintInFlight = false;

const els = {
  dropZone: $('dropZone'),
  fileInput: $('fileInput'),
  pickFiles: $('pickFiles'),
  pickFolder: $('pickFolder'),
  folderInput: $('folderInput'),
  uploadProgress: $('uploadProgress'),
  uploadBar: $('uploadBar'),
  uploadText: $('uploadText'),
  emptyState: $('emptyState'),
  fileList: $('fileList'),
  fileCounter: $('fileCounter'),
  clearAllBtn: $('clearAllBtn'),
  selectionBar: $('selectionBar'),
  selectAll: $('selectAll'),
  selectionCount: $('selectionCount'),
  deleteSelected: $('deleteSelected'),
  viewButtons: $('viewButtons'),
  previewImg: $('previewImg'),
  previewLoading: $('previewLoading'),
  previewPlaceholder: $('previewPlaceholder'),
  previewStage: $('previewStage'),
  previewSizeBadge: $('previewSizeBadge'),
  previewSheets: $('previewSheets'),
  previewSource: $('previewSource'),
  previewDims: $('previewDims'),
  nupButtons: $('nupButtons'),
  nupHint: $('nupHint'),
  miniGrid: $('miniGrid'),
  miniGridCaption: $('miniGridCaption'),
  paper: $('paper'),
  orientation: $('orientation'),
  margin: $('margin'),
  marginValue: $('marginValue'),
  gutter: $('gutter'),
  gutterValue: $('gutterValue'),
  orderButtons: $('orderButtons'),
  scaleButtons: $('scaleButtons'),
  border: $('border'),
  pageNumbers: $('pageNumbers'),
  pageStart: $('pageStart'),
  watermark: $('watermark'),
  watermarkText: $('watermarkText'),
  sheetNumbers: $('sheetNumbers'),
  breakFiles: $('breakFiles'),
  booklet: $('booklet'),
  bookletHint: $('bookletHint'),
  bookletBinding: $("bookletBinding"),
  bookletBindingButtons: $("bookletBindingButtons"),
  refreshPrinters: $('refreshPrinters'),
  printer: $('printer'),
  copies: $('copies'),
  duplex: $('duplex'),
  printQuality: $('printQuality'),
  printFit: $('printFit'),
  printPageByPage: $('printPageByPage'),
  printColor: $('printColor'),
  testPrintBtn: $('testPrintBtn'),
  printResult: $('printResult'),
  printResultTitle: $('printResultTitle'),
  printResultMessage: $('printResultMessage'),
  printResultCommand: $('printResultCommand'),
  printProgress: $('printProgress'),
  printProgressPhase: $('printProgressPhase'),
  printProgressCount: $('printProgressCount'),
  printProgressFill: $('printProgressFill'),
  printPauseBtn: $('printPauseBtn'),
  printResumeBtn: $('printResumeBtn'),
  printCancelBtn: $('printCancelBtn'),
  printAttention: $('printAttention'),
  printAttentionReason: $('printAttentionReason'),
  printAttentionPageInfo: $('printAttentionPageInfo'),
  printAttentionPage: $('printAttentionPage'),
  printReprintPageBtn: $('printReprintPageBtn'),
  printReprintFromBtn: $('printReprintFromBtn'),
  printReprintAllBtn: $('printReprintAllBtn'),
  printResumePanel: $('printResumePanel'),
  printResumeInfo: $('printResumeInfo'),
  printResumeLastBtn: $('printResumeLastBtn'),
  printResumeDismissBtn: $('printResumeDismissBtn'),
  estimateSheets: $('estimateSheets'),
  estimateSource: $('estimateSource'),
  rangeWarning: $('rangeWarning'),
  buildBtn: $('buildBtn'),
  printBtn: $('printBtn'),
  printQueue: $('printQueue'),
  printQueueCount: $('printQueueCount'),
  printQueueList: $('printQueueList'),
  buildDownload: $('buildDownload'),
  toastContainer: $('toastContainer'),
  logBtn: $('logBtn'),
  log: {
    root: $('logModal'), backdrop: $('logBackdrop'), body: $('logBody'),
    path: $('logPath'), refresh: $('logRefresh'), open: $('logOpen'),
    copy: $('logCopy'), close: $('logClose'),
  },
  openPreview: $('openPreview'),
  searchToggle: $('searchToggle'),
  searchBox: $('searchBox'),
  fileSearch: $('fileSearch'),
  sortBy: $('sortBy'),
  sortDirBtn: $('sortDirBtn'),
  sortHint: $('sortHint'),
  fileDirectionButtons: $('fileDirectionButtons'),
  directionHint: $('directionHint'),
  pp: {
    root: $('printPreview'),
    scrim: document.querySelector('#printPreview .pp-scrim'),
    meta: $('ppMeta'),
    strip: $('ppStrip'),
    canvas: $('ppCanvas'),
    paper: $('ppPaper'),
    image: $('ppImage'),
    shimmer: $('ppShimmer'),
    error: $('ppError'),
    prev: $('ppPrev'),
    next: $('ppNext'),
    counter: $('ppCounter'),
    sheetInfo: $('ppSheetInfo'),
    print: $('ppPrint'),
    close: $('ppClose'),
    zoomIn: $('ppZoomIn'),
    zoomOut: $('ppZoomOut'),
    zoomFit: $('ppZoomFit'),
    zoomLabel: $('ppZoomLabel'),
    progress: $('ppProgress'),
  },
};function toast(message, type = 'info', timeout = 3400) {
  if (!message) return;
  while (els.toastContainer.children.length >= 4) {
    els.toastContainer.firstElementChild.remove();
  }
  const node = document.createElement('div');
  node.className = `toast toast-${type}`;
  node.textContent = message;
  els.toastContainer.appendChild(node);
  requestAnimationFrame(() => node.classList.add('is-visible'));
  window.setTimeout(() => {
    node.classList.remove('is-visible');
    window.setTimeout(() => node.remove(), 280);
  }, timeout);
}

async function api(path, options = {}) {
  const config = { ...options };
  config.headers = { ...(options.headers || {}) };
  if (config.body && !config.headers['Content-Type']) {
    config.headers['Content-Type'] = 'application/json';
  }
  const response = await fetch(path, config);
  let data = {};
  try {
    data = await response.json();
  } catch (error) {
    data = {};
  }
  if (!response.ok) {
    throw new Error(data.error || `请求失败（HTTP ${response.status}）`);
  }
  return data;
}

function formatSize(bytes) {
  const value = Number(bytes);
  if (!Number.isFinite(value) || value <= 0) return '0 KB';
  if (value < 1024 * 1024) return `${Math.max(1, Math.round(value / 1024))} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

function clampInt(value, fallback, min, max) {
  const number = Number.parseInt(value, 10);
  if (!Number.isFinite(number)) return fallback;
  return Math.min(max, Math.max(min, number));
}

function updateRangeFill(input) {
  const min = Number(input.min) || 0;
  const max = Number(input.max) || 100;
  const value = Number(input.value) || 0;
  const percent = max > min ? ((value - min) / (max - min)) * 100 : 0;
  input.style.setProperty('--range-fill', `${percent.toFixed(2)}%`);
}function validateRange(spec) {
  const text = String(spec || '').trim();
  if (!text) return true;
  for (const raw of text.split(',')) {
    const part = raw.trim();
    if (!part) continue;
    if (/^\d+$/.test(part)) continue;
    if (/^\d*\s*-\s*\d*$/.test(part) && /\d/.test(part)) continue;
    return false;
  }
  return true;
}

function selectedPageCount(item) {
  const text = String(item.range || '').trim();
  if (!text) return item.pages;
  const seen = new Set();
  let recognized = false;
  for (const raw of text.split(',')) {
    const part = raw.trim();
    if (!part) continue;
    const single = /^(\d+)$/.exec(part);
    const range = /^(\d*)\s*-\s*(\d*)$/.exec(part);
    if (single) {
      recognized = true;
      const number = Number(single[1]);
      if (number >= 1 && number <= item.pages) seen.add(number);
    } else if (range && (range[1] || range[2])) {
      recognized = true;
      let start = range[1] ? Number(range[1]) : 1;
      let end = range[2] ? Number(range[2]) : item.pages;
      start = Math.max(1, Math.min(item.pages, start));
      end = Math.max(1, Math.min(item.pages, end));
      if (start <= end) {
        for (let page = start; page <= end; page += 1) seen.add(page);
      }
    }
  }
  return recognized ? seen.size : item.pages;
}

function hasInvalidRanges() {
  return state.items.some((item) => !validateRange(item.range));
}

function updateButtons() {
  const hasFiles = state.items.length > 0;
  const invalid = !hasFiles || hasInvalidRanges();
  const printing = state.busy === 'print';
  els.buildBtn.disabled = invalid || Boolean(state.busy);
  els.testPrintBtn.disabled = invalid || Boolean(state.busy);
  if (els.openPreview) els.openPreview.disabled = invalid || Boolean(state.busy);
  // 打印进行中仍可点（变成「加入队列」），其它忙碌状态一律禁用
  els.printBtn.disabled = invalid || (Boolean(state.busy) && !printing);
  const label = els.printBtn.querySelector('.btn-label');
  if (label) label.textContent = printing ? '加入队列' : '打印';
}

function setBusy(kind, busy) {
  state.busy = busy ? kind : '';
  els.buildBtn.classList.toggle('is-loading', busy && kind === 'build');
  els.printBtn.classList.toggle('is-loading', busy && kind === 'print');
  const buildSpinner = els.buildBtn.querySelector('.btn-spinner');
  const printSpinner = els.printBtn.querySelector('.btn-spinner');
  if (buildSpinner) buildSpinner.hidden = !(busy && kind === 'build');
  if (printSpinner) printSpinner.hidden = !(busy && kind === 'print');
  updateButtons();
}function refreshRangeState() {
  const invalid = hasInvalidRanges();
  els.rangeWarning.hidden = !invalid;
  for (const card of els.fileList.querySelectorAll('.file-card')) {
    const item = state.items.find((entry) => entry.id === card.dataset.id);
    const input = card.querySelector('.file-pages');
    if (item && input) input.classList.toggle('is-invalid', !validateRange(item.range));
  }
  updateButtons();
}

function duplexActive() {
  return els.duplex.value === 'long' || els.duplex.value === 'short';
}

function estimateSheetText(sheets, booklet = false) {
  const faces = Math.max(0, Number(sheets) || 0);
  if (faces <= 0) return '预计 0 张纸';
  if (!booklet && duplexActive()) {
    return `预计 ${Math.ceil(faces / 2)} 张纸（拼版 ${faces} 面）`;
  }
  return `预计 ${faces} 张纸`;
}

function updateEstimateFromItems() {
  const counts = state.items.map((item) => selectedPageCount(item));
  const total = counts.reduce((sum, count) => sum + count, 0);
  const nup = Math.max(1, Number(state.opts.nup) || 1);
  if (state.opts.booklet) {
    const sheets = state.items.reduce((sum, item) => {
      const count = selectedPageCount(item);
      if (count <= 0) return sum;
      const divisor = String(item.kind || 'pdf').toLowerCase() === 'image' ? 2 : 4;
      return sum + Math.ceil(count / divisor);
    }, 0);
    els.estimateSheets.textContent = estimateSheetText(sheets, true);
    els.estimateSource.textContent = `源 ${total} 页`;
    return;
  }
  let sheets = total ? Math.ceil(total / nup) : 0;
  if (state.opts.break_between_files) {
    const groups = [];
    let currentIsImage = false;
    state.items.forEach((item) => {
      const count = selectedPageCount(item);
      if (count <= 0) return;
      const isImage = String(item.kind || 'pdf').toLowerCase() === 'image';
      if (isImage && groups.length && currentIsImage) {
        groups[groups.length - 1] += count;
      } else {
        groups.push(count);
        currentIsImage = isImage;
      }
    });
    sheets = groups.reduce((sum, count) => sum + Math.ceil(count / nup), 0);
  }
  els.estimateSheets.textContent = estimateSheetText(sheets);
  els.estimateSource.textContent = `源 ${total} 页`;
}

function resetPreview() {
  els.previewImg.hidden = true;
  els.previewImg.removeAttribute('src');
  els.previewPlaceholder.hidden = false;
  els.previewLoading.hidden = true;
  els.previewSizeBadge.textContent = '等待文件';
  els.previewSheets.textContent = '0';
  els.previewSource.textContent = '0';
  els.previewDims.textContent = '—';
  els.estimateSheets.textContent = '预计 0 张纸';
  els.estimateSource.textContent = '源 0 页';
}function schedulePreview() {
  state.previewSeq += 1;
  window.clearTimeout(state.previewTimer);
  if (state.previewAbort) {
    state.previewAbort.abort();
    state.previewAbort = null;
  }
  if (!state.items.length) {
    resetPreview();
    updateButtons();
    return;
  }
  updateEstimateFromItems();
  if (hasInvalidRanges()) {
    els.previewLoading.hidden = true;
    refreshRangeState();
    return;
  }
  const seq = state.previewSeq;
  state.previewTimer = window.setTimeout(() => runPreview(seq), 300);
}

async function runPreview(seq) {
  if (seq !== state.previewSeq || !state.items.length) return;
  const controller = new AbortController();
  state.previewAbort = controller;
  els.previewLoading.hidden = false;
  try {
    const data = await api('/api/preview', {
      method: 'POST',
      signal: controller.signal,
      body: JSON.stringify({ items: itemsPayload(), opts: buildOpts() }),
    });
    if (seq !== state.previewSeq) return;
    state.lastPreviewError = '';
    els.previewImg.src = data.thumb;
    els.previewImg.hidden = false;
    els.previewPlaceholder.hidden = true;
    const displayedSheets = Number.isFinite(Number(data.paper_sheets))
      ? Number(data.paper_sheets)
      : (() => {
          if (!state.opts.booklet) return Number(data.sheets ?? 0);
          return state.items.reduce((sum, item) => {
            const count = selectedPageCount(item);
            const kind = String(item.kind || 'pdf').toLowerCase();
            return count > 0 ? sum + Math.ceil(count / (kind === 'image' ? 2 : 4)) : sum;
          }, 0);
        })();
    els.previewSheets.textContent = String(displayedSheets);
    els.previewSource.textContent = String(data.source_pages ?? 0);
    const size = Array.isArray(data.size) ? data.size : [];
    els.previewDims.textContent = size.length >= 2
      ? `${Number(size[0]).toFixed(2)} × ${Number(size[1]).toFixed(2)} pt`
      : '—';
    const paperLabel = PAPER_LABEL[state.opts.paper] || state.opts.paper;
    const orientationLabel = data.orientation === 'landscape' ? '横向' : '纵向';
    els.previewSizeBadge.textContent = `${state.opts.nup}-up · ${paperLabel} ${orientationLabel}`;
    updateNupUI(data.grid);
    els.estimateSheets.textContent = estimateSheetText(displayedSheets, Boolean(state.opts.booklet));
    els.estimateSource.textContent = `源 ${data.source_pages} 页`;
  } catch (error) {
    if (error.name === 'AbortError' || seq !== state.previewSeq) return;
    const message = error.message || '预览生成失败';
    if (message !== state.lastPreviewError) {
      state.lastPreviewError = message;
      toast(message, 'error');
    }
  } finally {
    if (seq === state.previewSeq) els.previewLoading.hidden = true;
    if (state.previewAbort === controller) state.previewAbort = null;
  }
}

const IMAGE_NAME = /\.(jpe?g|jfif|jpe|png|bmp|dib|tiff?|webp|gif|psd)$/i;
const PDF_NAME = /\.pdf$/i;
const DOC_NAME = /\.(docx?|docm|wps|wpt|txt|xlsx|xlsm|xls|et|ett|pptx?|ppsx|dps|dpt)$/i;
const VECTOR_NAME = /\.(eps|ai|cdr)$/i;

function mediaFiles(files) {
  return Array.from(files || []).filter((file) => {
    const name = file.name || '';
    return PDF_NAME.test(name) || IMAGE_NAME.test(name) || DOC_NAME.test(name) || VECTOR_NAME.test(name);
  });
}

// 与服务端 core/sorting.py 同一套自然排序：数字段按数值比较。
function naturalParts(name) {
  const text = String(name || '').trim().toLowerCase();
  const parts = [];
  for (const chunk of text.split(/(\d+)/)) {
    if (!chunk) continue;
    parts.push(/^\d+$/.test(chunk) ? [1, Number(chunk), ''] : [0, 0, chunk]);
  }
  return parts.length ? parts : [[0, 0, '']];
}

function compareNames(left, right) {
  const a = naturalParts(left);
  const b = naturalParts(right);
  const length = Math.min(a.length, b.length);
  for (let index = 0; index < length; index += 1) {
    const [aKind, aNumber, aText] = a[index];
    const [bKind, bNumber, bText] = b[index];
    if (aKind !== bKind) return aKind - bKind;
    if (aKind === 1) {
      if (aNumber !== bNumber) return aNumber - bNumber;
    } else if (aText !== bText) {
      return aText < bText ? -1 : 1;
    }
  }
  return a.length - b.length;
}

// 服务端用系统排序（中文拼音 + 数字大小）给出文件名基准顺序，优先采用它；
// 拿不到时退回本地自然排序，两者只在中文拼音场景下有差别。
function compareByRank(left, right) {
  const rank = state.nameRank;
  if (rank && rank.has(left.id) && rank.has(right.id)) {
    return rank.get(left.id) - rank.get(right.id);
  }
  return compareNames(left.name, right.name);
}

function sortItems() {
  if (state.sortBy === 'manual') return; // 手动模式保留用户拖出来的顺序
  const factor = state.sortDesc ? -1 : 1;
  state.items.sort((left, right) => {
    let result = 0;
    if (state.sortBy === 'pages') {
      result = (Number(left.pages) || 0) - (Number(right.pages) || 0);
    } else if (state.sortBy === 'created') {
      result = (Number(left.created) || 0) - (Number(right.created) || 0);
    } else {
      result = compareByRank(left, right);
    }
    if (!result) result = compareNames(left.name, right.name); // 同值时保持文件名次序稳定
    return result * factor;
  });
}

// 服务端只提供文件名的基准 rank；最终顺序由当前排序方式决定。
function applyOrder(ids) {
  state.nameRank = Array.isArray(ids) && ids.length
    ? new Map(ids.map((id, index) => [String(id), index]))
    : null;
  sortItems();
}

function sortHintText() {
  if (state.sortBy === 'manual') {
    return state.sortDesc
      ? '拖动文件卡片调整顺序；↑ 按钮可切换升序降序（手动模式下不生效）'
      : '按住文件卡片拖动，即可调整拼版与打印顺序';
  }
  if (state.sortBy === 'pages') {
    return state.sortDesc ? '页数多的在前，同页数按文件名排列' : '页数少的在前，同页数按文件名排列';
  }
  if (state.sortBy === 'created') {
    return state.sortDesc ? '后加入的在前，同时间按文件名排列' : '先加入的在前，同时间按文件名排列';
  }
  return state.sortDesc ? '文件名倒序，数字按大小、中文按拼音' : '中文按拼音、数字按大小，与资源管理器一致';
}

function updateSortUI() {
  if (els.sortBy) els.sortBy.value = state.sortBy;
  if (els.sortDirBtn) {
    els.sortDirBtn.textContent = state.sortDesc ? '↓' : '↑';
    els.sortDirBtn.title = `当前：${state.sortDesc ? '降序' : '升序'}，点击切换`;
    els.sortDirBtn.setAttribute('aria-label', `当前${state.sortDesc ? '降序' : '升序'}，点击切换`);
  }
  if (els.sortHint) els.sortHint.textContent = sortHintText();
  for (const card of els.fileList.querySelectorAll('.file-card')) {
    const sortable = state.sortBy === 'manual';
    card.classList.toggle('is-sortable', sortable);
    card.draggable = sortable;
  }
  if (els.directionHint) {
    els.directionHint.textContent = state.fileDirection === 'reverse'
      ? '从列表最后一份开始往前排'
      : '按列表从上到下排列';
  }
  updateSegmented(els.fileDirectionButtons, 'direction', state.fileDirection);
}

function changeSort(mode, desc = state.sortDesc) {
  state.sortBy = mode;
  state.sortDesc = Boolean(desc);
  sortItems();
  updateSortUI();
  renderFiles();
  schedulePreview();
}

function moveItemByDrag(sourceId, targetId) {
  const from = state.items.findIndex((item) => item.id === sourceId);
  const to = state.items.findIndex((item) => item.id === targetId);
  if (from < 0 || to < 0 || from === to) return false;
  const [moved] = state.items.splice(from, 1);
  state.items.splice(to, 0, moved);
  return true;
}

function walkEntry(entry, output) {
  return new Promise((resolve) => {
    if (!entry) {
      resolve();
      return;
    }
    if (entry.isFile) {
      entry.file(
        (file) => {
          output.push(file);
          resolve();
        },
        () => resolve(),
      );
      return;
    }
    if (!entry.isDirectory) {
      resolve();
      return;
    }
    const reader = entry.createReader();
    const readBatch = () => {
      reader.readEntries(
        async (batch) => {
          if (!batch.length) {
            resolve();
            return;
          }
          for (const child of batch) await walkEntry(child, output);
          readBatch();
        },
        () => resolve(),
      );
    };
    readBatch();
  });
}

async function collectDroppedFiles(dataTransfer) {
  const items = Array.from(dataTransfer.items || []);
  const entries = items
    .map((item) => (item.webkitGetAsEntry ? item.webkitGetAsEntry() : null))
    .filter(Boolean);
  if (!entries.length) return Array.from(dataTransfer.files || []);
  const output = [];
  for (const entry of entries) await walkEntry(entry, output);
  return output;
}
const UPLOAD_BATCH_COUNT = 20;
const UPLOAD_BATCH_BYTES = 40 * 1024 * 1024;

function uploadBatch(batch, index, total, onDone, onFail) {
  const form = new FormData();
  for (const file of batch) form.append('files[]', file, file.name);
  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/upload');
  xhr.responseType = 'json';
  els.uploadText.textContent = `正在上传 第 ${index}/${total} 批 · 0%`;
  xhr.upload.onprogress = (event) => {
    if (!event.lengthComputable) return;
    const percent = Math.round((event.loaded / event.total) * 100);
    els.uploadBar.style.width = `${percent}%`;
    els.uploadText.textContent = `正在上传 第 ${index}/${total} 批 · ${percent}%`;
  };
  xhr.onload = () => {
    const data = xhr.response || {};
    if (xhr.status >= 200 && xhr.status < 300 && Array.isArray(data.items)) {
      onDone(data);
    } else {
      onFail(data.error || `上传失败（HTTP ${xhr.status}）`);
    }
  };
  xhr.onerror = () => onFail('上传失败，请检查本地服务是否运行');
  xhr.send(form);
}

function uploadFiles(files, sourceLabel = '') {
  const all = Array.from(files || []);
  const accepted = mediaFiles(all);
  const skipped = all.length - accepted.length;
  if (!accepted.length) {
    toast('没有可上传的文件', 'error');
    return;
  }
  if (skipped > 0) toast(`已忽略 ${skipped} 个不支持的文件`, 'info');
  if (state.uploading) {
    toast('正在上传，请稍候', 'info');
    return;
  }
  const batches = [];
  let batch = [];
  let batchBytes = 0;
  for (const file of accepted) {
    const bytes = Number(file.size) || 0;
    if (batch.length && (batch.length >= UPLOAD_BATCH_COUNT || batchBytes + bytes > UPLOAD_BATCH_BYTES)) {
      batches.push(batch);
      batch = [];
      batchBytes = 0;
    }
    batch.push(file);
    batchBytes += bytes;
  }
  if (batch.length) batches.push(batch);

  state.uploading = true;
  els.dropZone.classList.add('is-uploading');
  els.uploadProgress.hidden = false;
  els.uploadBar.style.width = '0%';
  let batchIndex = 0;
  let added = 0;
  let finished = false;

  const finish = (message, type) => {
    if (finished) return;
    finished = true;
    state.uploading = false;
    els.dropZone.classList.remove('is-uploading');
    if (message) toast(message, type || 'info');
    window.setTimeout(() => {
      if (state.uploading) return;
      els.uploadProgress.hidden = true;
      els.uploadBar.style.width = '0%';
      els.uploadText.textContent = '正在上传 0%';
    }, 900);
  };

  const sendNext = () => {
    if (batchIndex >= batches.length) {
      els.uploadBar.style.width = '100%';
      els.uploadText.textContent = '上传完成';
      renderFiles();
      schedulePreview();
      const successText = sourceLabel
        ? `已添加 ${added} 份文件 · 来自「${sourceLabel}」（含子文件夹）`
        : `已添加 ${added} 份文件`;
      finish(successText, 'success');
      return;
    }
    const current = batchIndex + 1;
    uploadBatch(
      batches[batchIndex], current, batches.length,
      (data) => {
        for (const item of data.items) {
          state.items.push({ ...item, range: '', rotate: 0 });
          added += 1;
        }
        applyOrder(data.order);
        batchIndex += 1;
        sendNext();
      },
      (message) => {
        els.uploadText.textContent = '上传失败';
        renderFiles();
        schedulePreview();
        const failText = `第 ${current}/${batches.length} 批上传失败：${message}`;
        finish(sourceLabel ? `${failText} · 来自「${sourceLabel}」` : failText, 'error');
      },
    );
  };
  sendNext();
}

/** 等待 pywebview 注入原生桥（桌面窗口模式）。浏览器里立即返回 null，不白等。 */
function bridgeReady(timeout = 1500) {
  if (typeof window.pywebview === 'undefined') return Promise.resolve(null);
  const current = window.pywebview && window.pywebview.api;
  if (current && current.choose_folder) return Promise.resolve(current);
  return new Promise((resolve) => {
    let settled = false;
    const done = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    window.addEventListener('pywebviewready', () => {
      const api = window.pywebview && window.pywebview.api;
      done(api && api.choose_folder ? api : null);
    }, { once: true });
    window.setTimeout(() => {
      const api = window.pywebview && window.pywebview.api;
      done(api && api.choose_folder ? api : null);
    }, timeout);
  });
}

/** 桌面模式：路径交给 Python 递归扫盘，不经过浏览器内存，几万个文件也不会崩。 */
async function importFolderByPath(path) {
  if (state.uploading) {
    toast('正在导入，请稍候', 'info');
    return;
  }
  state.uploading = true;
  els.dropZone.classList.add('is-uploading');
  els.uploadProgress.hidden = false;
  els.uploadBar.style.width = '100%';
  els.uploadText.textContent = '正在扫描并导入…';
  try {
    const response = await fetch('/api/import-folder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !Array.isArray(data.items)) {
      throw new Error(data.error || `导入失败（HTTP ${response.status}）`);
    }
    for (const item of data.items) {
      state.items.push({ ...item, range: '', rotate: 0 });
    }
    applyOrder(data.order);
    renderFiles();
    schedulePreview();
    const parts = [`已导入 ${data.items.length} 份文件 · 来自「${data.folder}」`];
    if (data.skipped) parts.push(`忽略 ${data.skipped} 个不支持的文件`);
    if (data.truncated) parts.push(`文件过多，跳过 ${data.truncated} 个`);
    if (data.failed_count) parts.push(`${data.failed_count} 个导入失败`);
    toast(parts.join('，'), data.failed_count ? 'error' : 'info', 5200);
  } catch (error) {
    toast(`导入文件夹失败：${error.message}`, 'error', 5200);
  } finally {
    state.uploading = false;
    els.dropZone.classList.remove('is-uploading');
    window.setTimeout(() => {
      if (state.uploading) return;
      els.uploadProgress.hidden = true;
      els.uploadBar.style.width = '0%';
      els.uploadText.textContent = '正在上传 0%';
    }, 900);
  }
}

function bindUpload() {
  els.pickFiles.addEventListener('click', (event) => {
    event.stopPropagation();
    els.fileInput.click();
  });
  els.pickFolder.addEventListener('click', async (event) => {
    event.stopPropagation();
    // 桌面窗口里必须走 Python 原生对话框：WebView2 自己的文件夹选择器
    // 在部分机器上会让整个进程直接闪退，而且不给任何异常。
    const bridge = await bridgeReady();
    if (!bridge) {
      els.folderInput.click();
      return;
    }
    let picked;
    try {
      picked = await bridge.choose_folder();
    } catch (error) {
      toast(`无法打开文件夹选择框：${error}`, 'error', 5200);
      return;
    }
    if (!picked || !picked.ok) {
      if (picked && !picked.canceled) {
        toast(picked.message || '没有选中文件夹', 'error', 5200);
      }
      return;
    }
    await importFolderByPath(picked.path);
  });
  els.fileInput.addEventListener('change', () => {
    uploadFiles(els.fileInput.files);
    els.fileInput.value = '';
  });
  els.folderInput.addEventListener('change', () => {
    const files = Array.from(els.folderInput.files || []);
    const folder = files[0]?.webkitRelativePath?.split('/')[0] || '文件夹';
    uploadFiles(files, folder);
    els.folderInput.value = '';
  });
  els.dropZone.addEventListener('click', (event) => {
    if (event.target.closest('button, input, a, .upload-progress')) return;
    els.fileInput.click();
  });
  els.dropZone.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    els.fileInput.click();
  });
  let dragDepth = 0;
  els.dropZone.addEventListener('dragenter', (event) => {
    event.preventDefault();
    dragDepth += 1;
    els.dropZone.classList.add('is-drag');
  });
  els.dropZone.addEventListener('dragover', (event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'copy';
  });
  els.dropZone.addEventListener('dragleave', () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) els.dropZone.classList.remove('is-drag');
  });
  els.dropZone.addEventListener('drop', async (event) => {
    event.preventDefault();
    dragDepth = 0;
    els.dropZone.classList.remove('is-drag');
    const files = await collectDroppedFiles(event.dataTransfer);
    uploadFiles(files);
  });
}

function renderFiles() {
  const ids = new Set(state.items.map((item) => item.id));
  for (const id of Array.from(state.selected)) {
    if (!ids.has(id)) state.selected.delete(id);
  }
  els.fileList.innerHTML = '';
  els.fileList.dataset.view = state.fileView;
  els.emptyState.hidden = state.items.length > 0;
  els.fileCounter.textContent = `${state.items.length} 份文件`;
  for (const item of state.items) {
    els.fileList.appendChild(createFileCard(item));
  }
  applyFilter();
  refreshRangeState();
  updateButtons();
  resetClearAllState();
}

function applyFilter() {
  const keyword = String(state.filter || '').trim().toLowerCase();
  let visible = 0;
  for (const card of els.fileList.querySelectorAll('.file-card')) {
    const name = String(card.dataset.name || '').toLowerCase();
    const hit = !keyword || name.includes(keyword);
    card.classList.toggle('is-filtered-out', !hit);
    if (hit) visible += 1;
  }
  els.fileList.classList.toggle('is-filtering', Boolean(keyword));
  els.fileCounter.textContent = keyword
    ? `匹配 ${visible} / ${state.items.length}`
    : `${state.items.length} 份文件`;
  syncSelectionUI();
  return visible;
}

function applySelectionClasses() {
  for (const card of els.fileList.querySelectorAll('.file-card')) {
    const selected = state.selected.has(card.dataset.id);
    card.classList.toggle('is-selected', selected);
    const box = card.querySelector('.chk input');
    if (box) box.checked = selected;
  }
}

function syncSelectionUI() {
  const cards = Array.from(els.fileList.querySelectorAll('.file-card'));
  const visible = cards.filter((card) => !card.classList.contains('is-filtered-out'));
  const selectedVisible = visible.filter((card) => state.selected.has(card.dataset.id)).length;
  els.selectionBar.hidden = state.items.length === 0;
  els.selectionCount.textContent = `已选 ${state.selected.size} 项`;
  els.deleteSelected.hidden = state.selected.size === 0;
  els.selectAll.disabled = visible.length === 0;
  els.selectAll.checked = visible.length > 0 && selectedVisible === visible.length;
  els.selectAll.indeterminate = selectedVisible > 0 && selectedVisible < visible.length;
}

function resetClearAllState() {
  if (state.clearTimer) {
    window.clearTimeout(state.clearTimer);
    state.clearTimer = 0;
  }
  if (!els.clearAllBtn) return;
  els.clearAllBtn.classList.remove('is-confirming');
  const label = els.clearAllBtn.querySelector('.clear-all-label');
  if (label) label.textContent = '清除列表';
  els.clearAllBtn.disabled = state.items.length === 0;
}

async function clearAllItems() {
  if (!state.items.length) return;
  if (!els.clearAllBtn.classList.contains('is-confirming')) {
    els.clearAllBtn.classList.add('is-confirming');
    const label = els.clearAllBtn.querySelector('.clear-all-label');
    if (label) label.textContent = `确认清除 · ${state.items.length} 份`;
    window.clearTimeout(state.clearTimer);
    state.clearTimer = window.setTimeout(resetClearAllState, 4000);
    return;
  }

  window.clearTimeout(state.clearTimer);
  state.clearTimer = 0;
  els.clearAllBtn.disabled = true;
  try {
    const data = await api('/api/items', { method: 'DELETE' });
    const removed = Number(data.removed) || 0;
    state.items = [];
    state.selected.clear();
    state.printedItemIds.clear();
    state.filter = '';
    els.fileSearch.value = '';
    renderFiles();
    resetPreview();
    toast(`已清除 ${removed} 份文件`, 'success');
  } catch (error) {
    toast(error.message || '清除失败', 'error');
  } finally {
    resetClearAllState();
  }
}

async function deleteSelectedItems() {
  if (!state.selected.size) return;
  const ids = Array.from(state.selected);
  els.deleteSelected.disabled = true;
  try {
    const data = await api('/api/items/delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    });
    const removed = Number(data.removed) || 0;
    const removedIds = new Set(ids);
    state.items = state.items.filter((item) => !removedIds.has(item.id));
    for (const id of ids) {
      state.selected.delete(id);
      state.printedItemIds.delete(id);
    }
    renderFiles();
    schedulePreview();
    toast(`已删除 ${removed} 份文件`, 'success');
  } catch (error) {
    toast(error.message || '删除失败', 'error');
  } finally {
    els.deleteSelected.disabled = false;
    syncSelectionUI();
  }
}

function toggleSelectAll() {
  const visible = Array.from(els.fileList.querySelectorAll('.file-card'))
    .filter((card) => !card.classList.contains('is-filtered-out'));
  if (!visible.length) {
    syncSelectionUI();
    return;
  }
  const allSelected = visible.every((card) => state.selected.has(card.dataset.id));
  for (const card of visible) {
    if (allSelected) {
      state.selected.delete(card.dataset.id);
    } else {
      state.selected.add(card.dataset.id);
    }
  }
  applySelectionClasses();
  syncSelectionUI();
}

function createFileCard(item) {
  const card = document.createElement('article');
  card.className = 'file-card';
  if (state.sortBy === 'manual') card.classList.add('is-sortable');
  card.draggable = state.sortBy === 'manual';
  card.dataset.id = item.id;
  card.dataset.name = item.name;

  const chk = document.createElement('label');
  chk.className = 'chk';
  const box = document.createElement('input');
  box.type = 'checkbox';
  box.checked = state.selected.has(item.id);
  box.setAttribute('aria-label', `选择 ${item.name}`);
  chk.appendChild(box);

  const thumb = document.createElement('img');
  thumb.className = 'file-thumb';
  thumb.src = item.thumb;
  thumb.alt = `${item.name} 首页缩略图`;
  thumb.loading = 'lazy';

  const info = document.createElement('div');
  info.className = 'file-info';
  const name = document.createElement('div');
  name.className = 'file-name';
  name.textContent = item.name;
  name.title = item.name;
  const meta = document.createElement('div');
  meta.className = 'file-meta';
  const rotateText = item.rotate ? ` · 旋转 ${item.rotate}°` : '';
  const kindText = item.kind === 'image' ? `图片 ${item.pages} 页` : `共 ${item.pages} 页`;
  meta.textContent = `${kindText} · ${formatSize(item.size)}${rotateText}`;
  info.append(name, meta);

  const controls = document.createElement('div');
  controls.className = 'file-controls';
  const pagesRow = document.createElement('div');
  pagesRow.className = 'file-pages-row';
  const label = document.createElement('label');
  label.textContent = '页码';
  const input = document.createElement('input');
  input.className = 'file-pages';
  input.type = 'text';
  input.value = item.range;
  input.placeholder = '全部';
  input.setAttribute('aria-label', `${item.name} 页码范围`);
  input.title = '页码范围示例：1-3,5、8-、-3。留空表示全部页面';
  pagesRow.append(label, input);

  const buttons = document.createElement('div');
  buttons.className = 'card-more-wrap';
  const more = document.createElement('button');
  more.type = 'button';
  more.className = 'card-more';
  more.setAttribute('aria-expanded', 'false');
  more.setAttribute('aria-label', `${item.name} 的更多操作`);
  more.innerHTML = '<i></i><i></i><i></i>';
  const menu = document.createElement('div');
  menu.className = 'card-menu';
  menu.hidden = true;
  const actions = [
    ['rotate', '旋转 90°', ''],
    ['remove', '移出列表', 'is-danger'],
  ];
  for (const [action, label, extra] of actions) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.action = action;
    button.className = extra || '';
    button.textContent = label;
    menu.appendChild(button);
  }
  buttons.append(more, menu);
  controls.append(pagesRow, buttons);
  card.classList.toggle('is-selected', box.checked);
  card.append(chk, thumb, info, controls);
  return card;
}function closeCardMenus(except) {
  for (const wrap of els.fileList.querySelectorAll('.card-more-wrap.is-open')) {
    if (wrap === except) continue;
    wrap.classList.remove('is-open');
    const trigger = wrap.querySelector('.card-more');
    const menu = wrap.querySelector('.card-menu');
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
    if (menu) menu.hidden = true;
  }
}

function bindSortControls() {
  els.fileList.dataset.view = state.fileView;
  updateSegmented(els.viewButtons, 'view', state.fileView);
  els.viewButtons.addEventListener('click', (event) => {
    const button = event.target.closest('.seg-btn');
    if (!button) return;
    state.fileView = button.dataset.view || 'list';
    try { localStorage.setItem('fileView', state.fileView); } catch (e) {}
    updateSegmented(els.viewButtons, 'view', state.fileView);
    els.fileList.dataset.view = state.fileView;
  });

  els.sortBy.addEventListener('change', (event) => {
    changeSort(event.target.value || 'name');
  });
  els.sortDirBtn.addEventListener('click', () => {
    changeSort(state.sortBy, !state.sortDesc);
  });
  els.fileDirectionButtons.addEventListener('click', (event) => {
    const button = event.target.closest('.seg-btn');
    if (!button) return;
    const direction = button.dataset.direction || 'forward';
    if (direction === state.fileDirection) return;
    state.fileDirection = direction;
    updateSortUI();
    schedulePreview();
  });

  els.fileList.addEventListener('dragstart', (event) => {
    if (state.sortBy !== 'manual') {
      event.preventDefault();
      return;
    }
    const card = event.target.closest('.file-card');
    if (!card) return;
    state.dragId = card.dataset.id;
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', card.dataset.id);
    card.classList.add('is-dragging');
  });
  els.fileList.addEventListener('dragover', (event) => {
    if (state.sortBy !== 'manual' || !state.dragId) return;
    const card = event.target.closest('.file-card');
    if (!card || card.dataset.id === state.dragId) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    for (const other of els.fileList.querySelectorAll('.is-drop-target')) {
      other.classList.remove('is-drop-target');
    }
    card.classList.add('is-drop-target');
  });
  els.fileList.addEventListener('dragleave', (event) => {
    const card = event.target.closest('.file-card');
    if (card && !card.contains(event.relatedTarget)) card.classList.remove('is-drop-target');
  });
  els.fileList.addEventListener('drop', (event) => {
    if (state.sortBy !== 'manual' || !state.dragId) return;
    const card = event.target.closest('.file-card');
    event.preventDefault();
    if (card && card.dataset.id !== state.dragId && moveItemByDrag(state.dragId, card.dataset.id)) {
      renderFiles();
      schedulePreview();
      toast('顺序已更新', 'success', 1800);
    }
    state.dragId = null;
    for (const other of els.fileList.querySelectorAll('.is-dragging, .is-drop-target')) {
      other.classList.remove('is-dragging', 'is-drop-target');
    }
  });
  els.fileList.addEventListener('dragend', () => {
    state.dragId = null;
    for (const card of els.fileList.querySelectorAll('.is-dragging, .is-drop-target')) {
      card.classList.remove('is-dragging', 'is-drop-target');
    }
  });
}

function bindFileList() {
  els.fileList.addEventListener('change', (event) => {
    const box = event.target.closest('.chk input');
    if (!box) return;
    const card = box.closest('.file-card');
    if (!card) return;

    const visibleCards = Array.from(els.fileList.querySelectorAll('.file-card'))
      .filter((c) => !c.classList.contains('is-filtered-out'));
    const currentIndex = visibleCards.indexOf(card);

    if (event.shiftKey && state.selectionAnchor >= 0 && currentIndex >= 0) {
      // Windows 风格：Shift 从上次点击处连选到当前
      const wantChecked = box.checked;
      const lo = Math.min(state.selectionAnchor, currentIndex);
      const hi = Math.max(state.selectionAnchor, currentIndex);
      for (let index = lo; index <= hi; index += 1) {
        const target = visibleCards[index];
        if (!target) continue;
        const id = target.dataset.id;
        if (wantChecked) state.selected.add(id);
        else state.selected.delete(id);
      }
    } else {
      if (box.checked) state.selected.add(card.dataset.id);
      else state.selected.delete(card.dataset.id);
      state.selectionAnchor = currentIndex;
    }

    applySelectionClasses();
    syncSelectionUI();
  });

  els.fileList.addEventListener('input', (event) => {
    const input = event.target.closest('.file-pages');
    if (!input) return;
    const card = input.closest('.file-card');
    const item = state.items.find((entry) => entry.id === card?.dataset.id);
    if (!item) return;
    item.range = input.value;
    refreshRangeState();
    schedulePreview();
  });

  els.fileList.addEventListener('focusout', (event) => {
    const input = event.target.closest('.file-pages');
    if (!input) return;
    const card = input.closest('.file-card');
    const item = state.items.find((entry) => entry.id === card?.dataset.id);
    if (item && !validateRange(item.range)) {
      toast('页码范围格式不正确，请使用 1-3,5 这类写法', 'error');
    }
  });

  els.fileList.addEventListener('click', (event) => {
    // 点在控件（复选框/页码输入/按钮/菜单）上时，不按卡片处理选择
    if (event.target.closest('.chk, .file-pages, .card-more-wrap, [data-action], button, input, select, a')) return;
    const card = event.target.closest('.file-card');
    if (!card) return;
    const visibleCards = Array.from(els.fileList.querySelectorAll('.file-card'))
      .filter((c) => !c.classList.contains('is-filtered-out'));
    const currentIndex = visibleCards.indexOf(card);
    if (currentIndex < 0) return;
    const id = card.dataset.id;

    if (event.shiftKey && state.selectionAnchor >= 0) {
      // Shift：连选上次点击处到当前
      event.preventDefault();
      const lo = Math.min(state.selectionAnchor, currentIndex);
      const hi = Math.max(state.selectionAnchor, currentIndex);
      for (let index = lo; index <= hi; index += 1) {
        const target = visibleCards[index];
        if (target) state.selected.add(target.dataset.id);
      }
    } else if (event.ctrlKey || event.metaKey) {
      // Ctrl：切换当前文件
      if (state.selected.has(id)) state.selected.delete(id);
      else state.selected.add(id);
      state.selectionAnchor = currentIndex;
    } else {
      // 普通点击：只选当前这一个
      state.selected.clear();
      state.selected.add(id);
      state.selectionAnchor = currentIndex;
    }

    applySelectionClasses();
    syncSelectionUI();
  });

  els.fileList.addEventListener('click', (event) => {
    const more = event.target.closest('.card-more');
    if (!more) return;
    event.stopPropagation();
    const wrap = more.closest('.card-more-wrap');
    if (!wrap) return;
    const menu = wrap.querySelector('.card-menu');
    const isOpen = wrap.classList.contains('is-open');
    closeCardMenus();
    if (isOpen) {
      wrap.classList.remove('is-open');
      more.setAttribute('aria-expanded', 'false');
      if (menu) menu.hidden = true;
      return;
    }
    wrap.classList.add('is-open');
    more.setAttribute('aria-expanded', 'true');
    if (menu) menu.hidden = false;
  });

  document.addEventListener('click', (event) => {
    if (event.target.closest('.card-more-wrap')) return;
    closeCardMenus();
  });

  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (els.fileList.querySelector('.card-more-wrap.is-open')) {
      closeCardMenus();
      return;
    }
    if (els.pp.root && !els.pp.root.hidden) return;
    if (event.target.closest('#fileList')) return;  // 列表内点击由卡片选择逻辑负责
    if (event.target.closest('.selection-bar')) return;  // 全选/删除栏不清空
    if (!state.selected.size) return;
    state.selected.clear();
    applySelectionClasses();
    syncSelectionUI();
  });

  els.fileList.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-action]');
    if (!button) return;
    closeCardMenus();
    const card = button.closest('.file-card');
    const item = state.items.find((entry) => entry.id === card?.dataset.id);
    if (!item) return;
    const action = button.dataset.action;
    if (action === 'rotate') {
      item.rotate = (item.rotate + 90) % 360;
      renderFiles();
      schedulePreview();
      return;
    }
    if (action === 'remove') {
      button.disabled = true;
      try {
        await api(`/api/item/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
        state.items = state.items.filter((entry) => entry.id !== item.id);
        state.selected.delete(item.id);
        renderFiles();
        schedulePreview();
        toast(`已删除 ${item.name}`, 'success');
      } catch (error) {
        button.disabled = false;
        toast(error.message, 'error');
      }
    }
  });
}function itemsPayload() {
  // 逆序在这里统一处理：预览、生成、打印三条链路共用，顺序必然一致。
  const ordered = state.fileDirection === 'reverse'
    ? [...state.items].reverse()
    : state.items;
  return ordered.map((item) => ({
    id: item.id,
    pages: item.range,
    rotate: item.rotate,
  }));
}

function buildOpts() {
  const margin = Number(els.margin.value);
  const gutter = Number(els.gutter.value);
  state.opts.margin_mm = Number.isFinite(margin) ? margin : 8;
  state.opts.gutter_mm = Number.isFinite(gutter) ? gutter : 4;
  state.opts.paper = els.paper.value;
  state.opts.orientation = els.orientation.value;
  state.opts.border = els.border.checked;
  state.opts.page_numbers = {
    enabled: els.pageNumbers.checked,
    start: clampInt(els.pageStart.value, 1, 0, 99999),
    format: '{n}/{total}',
    size: 8,
  };
  state.opts.watermark = {
    enabled: els.watermark.checked,
    text: els.watermarkText.value.trim() || '仅供内部使用',
    opacity: 0.12,
    size: 48,
    angle: 45,
  };
  state.opts.sheet_numbers = {
    enabled: els.sheetNumbers.checked,
    format: '第 {n} 张 / 共 {total} 张',
    size: 8,
  };
  state.opts.break_between_files = els.breakFiles.checked;
  return {
    booklet: !!state.opts.booklet,
    booklet_binding: state.opts.bookletBinding,
    nup: state.opts.nup,
    paper: state.opts.paper,
    orientation: state.opts.orientation,
    margin_mm: state.opts.margin_mm,
    gutter_mm: state.opts.gutter_mm,
    order: state.opts.order,
    scale: state.opts.scale,
    center: true,
    border: state.opts.border,
    page_numbers: state.opts.page_numbers,
    watermark: state.opts.watermark,
    sheet_numbers: state.opts.sheet_numbers,
    break_between_files: state.opts.break_between_files,
  };
}function predictedGrid() {
  const base = (NUP_GRID[state.opts.nup] || NUP_GRID[4]).slice();
  if (base[0] === base[1]) return base;
  const wide = Math.max(base[0], base[1]);
  const narrow = Math.min(base[0], base[1]);
  // 横向纸张左右并排（列多），纵向纸张上下叠放（行多）
  return state.opts.orientation === 'landscape' ? [wide, narrow] : [narrow, wide];
}

function updateNupUI(grid) {
  const fallback = predictedGrid();
  const valid = Array.isArray(grid) && grid.length >= 2;
  const cols = valid ? Number(grid[0]) : fallback[0];
  const rows = valid ? Number(grid[1]) : fallback[1];
  els.nupHint.textContent = `${cols} 列 × ${rows} 行`;
  els.miniGridCaption.textContent = `每行 ${cols} 页，共 ${rows} 行`;
  els.miniGrid.style.gridTemplateColumns = `repeat(${cols}, 12px)`;
  els.miniGrid.innerHTML = '';
  for (let index = 0; index < cols * rows; index += 1) {
    const cell = document.createElement('span');
    cell.style.width = '12px';
    cell.style.height = '12px';
    els.miniGrid.appendChild(cell);
  }
  for (const button of els.nupButtons.querySelectorAll('.seg-btn')) {
    button.classList.toggle('is-active', Number(button.dataset.nup) === state.opts.nup);
  }
}

function updateSegmented(container, key, value) {
  for (const button of container.querySelectorAll('.seg-btn')) {
    button.classList.toggle('is-active', button.dataset[key] === String(value));
  }
}function bindSettings() {
  els.nupButtons.addEventListener('click', (event) => {
    const button = event.target.closest('.seg-btn');
    if (!button) return;
    state.opts.nup = Number(button.dataset.nup) || 4;
    updateNupUI();
    schedulePreview();
  });
  els.orderButtons.addEventListener('click', (event) => {
    const button = event.target.closest('.seg-btn');
    if (!button) return;
    state.opts.order = button.dataset.order || 'z';
    updateSegmented(els.orderButtons, 'order', state.opts.order);
    schedulePreview();
  });
  els.scaleButtons.addEventListener('click', (event) => {
    const button = event.target.closest('.seg-btn');
    if (!button) return;
    state.opts.scale = button.dataset.scale || 'fit';
    updateSegmented(els.scaleButtons, 'scale', state.opts.scale);
    schedulePreview();
  });
  els.paper.addEventListener('change', () => {
    updateNupUI();
    schedulePreview();
  });
  els.orientation.addEventListener('change', () => {
    updateNupUI();
    schedulePreview();
  });
  els.duplex.addEventListener('change', () => {
    updateEstimateFromItems();
  });
  els.margin.addEventListener('input', () => {
    els.marginValue.textContent = `${els.margin.value} mm`;
    updateRangeFill(els.margin);
    schedulePreview();
  });
  els.gutter.addEventListener('input', () => {
    els.gutterValue.textContent = `${els.gutter.value} mm`;
    updateRangeFill(els.gutter);
    schedulePreview();
  });
  els.border.addEventListener('change', schedulePreview);
  els.pageNumbers.addEventListener('change', schedulePreview);
  els.pageStart.addEventListener('input', schedulePreview);
  els.watermark.addEventListener('change', schedulePreview);
  els.watermarkText.addEventListener('input', schedulePreview);
  els.sheetNumbers.addEventListener('change', schedulePreview);
  els.breakFiles.addEventListener('change', () => {
    state.opts.break_between_files = els.breakFiles.checked;
    schedulePreview();
  });
  els.booklet.addEventListener('change', () => {
    state.opts.booklet = els.booklet.checked;
    if (!state.opts.booklet) {
      state.opts.bookletBinding = "left";
      updateSegmented(els.bookletBindingButtons, "binding", "left");
    }
    const locked = state.opts.booklet;
    if (locked) {
      state.bookletBackup = {
        nup: state.opts.nup,
        paper: state.opts.paper,
        orientation: state.opts.orientation,
        break_between_files: state.opts.break_between_files,
        duplex: els.duplex.value,
      };
      state.opts.nup = 2;
      state.opts.paper = 'A3';
      state.opts.orientation = 'landscape';
      state.opts.break_between_files = true;
      els.duplex.value = "short";
    } else {
      const backup = state.bookletBackup || {
        nup: 4,
        paper: 'A4',
        orientation: 'auto',
        break_between_files: true,
        duplex: els.duplex.value,
      };
      Object.assign(state.opts, backup);
      els.duplex.value = backup.duplex;
      state.bookletBackup = null;
    }
    els.paper.value = state.opts.paper;
    els.orientation.value = state.opts.orientation;
    els.breakFiles.checked = state.opts.break_between_files;
    for (const control of [...els.nupButtons.querySelectorAll('button'), els.paper, els.orientation, els.breakFiles]) {
      control.disabled = locked;
    }
    updateNupUI();
    els.bookletHint.hidden = !locked;
    els.bookletBinding.hidden = !locked;
    updateEstimateFromItems();
    schedulePreview();
  });
  els.bookletBindingButtons.addEventListener("click", (event) => {
    const button = event.target.closest(".seg-btn");
    if (!button) return;
    state.opts.bookletBinding = button.dataset.binding === "right" ? "right" : "left";
    updateSegmented(els.bookletBindingButtons, "binding", state.opts.bookletBinding);
    schedulePreview();
  });
}

function showPrintResult(data, dryRun) {
  els.printResult.hidden = false;
  els.printResult.classList.toggle('is-ok', Boolean(data.ok));
  els.printResult.classList.toggle('is-error', !data.ok);
  const method = METHOD_LABEL[data.method] || data.method || '未知通道';
  els.printResultTitle.textContent = dryRun
    ? `测试通道 · ${method}`
    : (data.ok ? `已发送 · ${method}` : '打印未完成');
  els.printResultMessage.textContent = data.message || '没有返回说明';
  if (data.cmd) {
    els.printResultCommand.textContent = data.cmd;
    els.printResultCommand.hidden = false;
  } else {
    els.printResultCommand.textContent = '';
    els.printResultCommand.hidden = true;
  }
}

async function loadPrinters() {
  els.printer.disabled = true;
  els.printer.innerHTML = '';
  const loading = document.createElement('option');
  loading.value = '';
  loading.textContent = '正在读取打印机…';
  els.printer.appendChild(loading);
  try {
    const data = await api('/api/printers');
    const printers = Array.isArray(data.printers) ? data.printers : [];
    els.printer.innerHTML = '';
    if (!printers.length) {
      const empty = document.createElement('option');
      empty.value = '';
      empty.textContent = '未找到可用打印机';
      els.printer.appendChild(empty);
      return;
    }
    for (const name of printers) {
      const option = document.createElement('option');
      option.value = name;
      option.textContent = name;
      els.printer.appendChild(option);
    }
    const preferred = printers.find((name) => /print to pdf/i.test(name));
    els.printer.value = preferred || printers[0];
  } catch (error) {
    els.printer.innerHTML = '';
    const failed = document.createElement('option');
    failed.value = '';
    failed.textContent = '读取打印机失败';
    els.printer.appendChild(failed);
    toast(error.message, 'error');
  } finally {
    els.printer.disabled = false;
  }
}async function buildPdf() {
  if (els.buildBtn.disabled || state.busy) return;
  setBusy('build', true);
  try {
    const data = await api('/api/build', {
      method: 'POST',
      body: JSON.stringify({ items: itemsPayload(), opts: buildOpts() }),
    });
    const nativeApi = window.pywebview && window.pywebview.api;
    const nativeMode = Boolean(nativeApi && typeof nativeApi.save_build === 'function');
    const fileName = `拼版打印_${String(data.job_id || '').slice(0, 8)}.pdf`;

    if (nativeMode) {
      // 内嵌窗口：WebView2 不接管浏览器下载，改为原生「另存为」对话框
      const saved = await nativeApi.save_build(data.job_id);
      if (saved && saved.ok) {
        toast(`已保存到 ${saved.path}`, 'success');
        document.dispatchEvent(
          new CustomEvent('pdfprint:done', { detail: { kind: 'build', ok: true } }),
        );
      } else if (saved && saved.canceled) {
        toast('已取消保存，可再次点击「生成 PDF」', 'info');
        document.dispatchEvent(
          new CustomEvent('pdfprint:done', { detail: { kind: 'build', ok: false } }),
        );
      } else {
        toast((saved && saved.message) || '保存失败', 'error');
        document.dispatchEvent(
          new CustomEvent('pdfprint:done', { detail: { kind: 'build', ok: false } }),
        );
      }
      return;
    }

    const link = document.createElement('a');
    link.href = data.download;
    link.download = fileName;
    link.rel = 'noopener';
    link.style.display = 'none';
    document.body.appendChild(link);
    link.click();
    window.setTimeout(() => link.remove(), 2000);
    const sheets = Number(data.paper_sheets) || Number(data.sheets) || 0;
    if (els.buildDownload) {
      els.buildDownload.href = data.download;
      els.buildDownload.setAttribute('download', link.download);
      els.buildDownload.textContent = `下载成品 PDF · ${sheets} 张`;
      els.buildDownload.hidden = false;
    }
    toast(`已生成 ${sheets} 张纸的 PDF`, 'success');
    document.dispatchEvent(new CustomEvent('pdfprint:done', { detail: { kind: 'build', ok: true } }));
  } catch (error) {
    toast(error.message, 'error');
    document.dispatchEvent(new CustomEvent('pdfprint:done', { detail: { kind: 'build', ok: false } }));
  } finally {
    setBusy('build', false);
  }
}

function stopPrintElapsed() {
  if (printElapsedTimer) {
    window.clearInterval(printElapsedTimer);
    printElapsedTimer = 0;
  }
}

function formatElapsed(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

function stopPrintPolling() {
  if (printPollTimer) {
    window.clearTimeout(printPollTimer);
    printPollTimer = 0;
  }
  stopPrintElapsed();
}

function setPrintCancelButton(cancelling = false) {
  els.printCancelBtn.disabled = cancelling;
  els.printCancelBtn.textContent = cancelling ? '正在取消…' : '取消打印';
}

function setPrintPauseButtons(data) {
  if (data && data.state === 'attention') {
    els.printPauseBtn.hidden = true;
    els.printResumeBtn.hidden = true;
    els.printPauseBtn.disabled = true;
    els.printResumeBtn.disabled = true;
    return;
  }
  const paused = Boolean(data && (data.paused || data.state === 'paused'));
  const canPause = Boolean(data && data.can_pause);
  els.printPauseBtn.hidden = paused;
  els.printResumeBtn.hidden = !paused;
  els.printPauseBtn.disabled = !canPause;
  els.printResumeBtn.disabled = !canPause;
}

function resetPrintButtons() {
  els.printPauseBtn.hidden = false;
  els.printResumeBtn.hidden = true;
  els.printPauseBtn.disabled = false;
  els.printResumeBtn.disabled = false;
  setPrintCancelButton(false);
}

function hideReprintPanel() {
  els.printAttention.hidden = true;
  lastAttentionPage = 0;
  printAttentionData = null;
  reprintInFlight = false;
}

function getReprintPage(data) {
  const total = Math.max(0, Number(data && data.pages_total) || 0);
  const raw = String(els.printAttentionPage.value || '').trim();
  const page = Number(raw);
  const valid = /^[0-9]+$/.test(raw) && Number.isInteger(page) && page >= 1 && page <= total;
  return { page, total, valid };
}

function syncReprintButtons() {
  const info = getReprintPage(printAttentionData);
  const disabled = reprintInFlight || !info.valid;
  els.printReprintPageBtn.disabled = disabled;
  els.printReprintFromBtn.disabled = disabled;
  els.printReprintAllBtn.disabled = disabled;
  els.printReprintFromBtn.textContent = info.valid ? `从第 ${info.page} 页继续` : '从当前页继续';
}

function syncReprintPanel(data) {
  printAttentionData = data;
  els.printAttention.hidden = false;
  const total = Math.max(0, Number(data.pages_total) || 0);
  const backendPage = Math.max(
    1,
    Math.min(total || 1, Number(data.resume_page || data.attention_page) || 1),
  );
  if (lastAttentionPage !== backendPage) {
    els.printAttentionPage.value = String(backendPage);
    lastAttentionPage = backendPage;
  }
  els.printAttentionReason.textContent = data.attention_reason || '打印通道报告异常停顿，可选择补打方式。';
  els.printAttentionPageInfo.textContent = total > 0
    ? `异常停在原第 ${backendPage} 页 · 共 ${total} 页`
    : '页码数据异常，请等待状态更新。';
  syncReprintButtons();
}

function reprintPrint(action) {
  if (!printJobId || els.printAttention.hidden || reprintInFlight) return;
  const info = getReprintPage(printAttentionData);
  if (!info.valid) {
    syncReprintButtons();
    toast('请输入有效页码', 'error');
    return;
  }
  const currentJobId = printJobId;
  reprintInFlight = true;
  syncReprintButtons();
  (async () => {
    try {
      const result = await api(`/api/print/${encodeURIComponent(currentJobId)}/reprint`, {
        method: 'POST',
        body: JSON.stringify({ action, page: info.page }),
      });
      if (printJobId !== currentJobId) return;
      if (!result.ok || !result.job_id) throw new Error(result.error || result.message || '补打失败');
      stopPrintPolling();
      hideReprintPanel();
      printJobId = String(result.job_id);
      els.printProgress.hidden = false;
      setPrintCancelButton(false);
      renderPrintProgress({
        state: 'printing',
        phase: '补打准备中…',
        pages_total: 0,
        pages_done: 0,
        percent: 0,
        can_pause: false,
      });
      toast('已提交补打任务', 'info');
      pollPrintJob(printJobId);
    } catch (error) {
      if (printJobId !== currentJobId) return;
      reprintInFlight = false;
      syncReprintButtons();
      toast(error.message || '补打失败', 'error');
    }
  })();
}

function renderPrintProgress(data) {
  els.printProgress.hidden = false;
  els.printProgressPhase.textContent = data.phase || '正在打印…';
  const total = Number(data.pages_total) || 0;
  const done = Number(data.pages_done) || 0;
  const hasPercent = data.percent !== null && data.percent !== undefined && Number.isFinite(Number(data.percent));
  const percent = Number(data.percent);
  const width = hasPercent ? Math.max(0, Math.min(100, percent)) : 0;
  els.printProgressFill.style.width = hasPercent ? `${width}%` : '100%';
  els.printProgressFill.classList.toggle('indeterminate', !hasPercent);
  if (hasPercent) {
    stopPrintElapsed();
    printElapsedJob = '';
    els.printProgressCount.textContent = total > 0 ? `${Math.round(width)}%` : '';
  } else {
    const jobKey = String(data.job_id || '');
    if (!printElapsedTimer || printElapsedJob !== jobKey) {
      stopPrintElapsed();
      printElapsedJob = jobKey;
      printElapsedStart = Date.now();
      printElapsedTimer = window.setInterval(() => {
        els.printProgressCount.textContent = `已用时 ${formatElapsed(Date.now() - printElapsedStart)}`;
      }, 1000);
    }
    els.printProgressCount.textContent = `已用时 ${formatElapsed(Date.now() - printElapsedStart)}`;
  }
  setPrintPauseButtons(data);
}

function finishPrintJob(data) {
  stopPrintPolling();
  if (data.state === 'failed' && data.can_reprint) {
    hideReprintPanel();
    els.printProgress.hidden = true;
    resetPrintButtons();
    setBusy('print', false);
    showPrintResult(data, false);
    syncReprintPanel(data);
    toast(`打印中断，可从第 ${Number(data.resume_page) || 1} 页继续`, 'error');
    return;
  }
  hideReprintPanel();
  printJobId = '';
  els.printProgress.hidden = true;
  resetPrintButtons();
  setBusy('print', false);

  if (data.state === 'done') {
    showPrintResult(data, false);
    toast(data.message || '打印任务已完成', 'success');
    document.dispatchEvent(
      new CustomEvent('pdfprint:done', { detail: { kind: 'print', ok: true } }),
    );
    drainPrintQueue();
    return;
  }

  if (data.state === 'failed') {
    showPrintResult(data, false);
    toast(data.message || '打印失败', 'error');
    clearPrintQueue(true);
  } else {
    toast('已取消打印', 'info');
    clearPrintQueue(true);
  }
  document.dispatchEvent(
    new CustomEvent('pdfprint:done', { detail: { kind: 'print', ok: false } }),
  );
}

function abortPrintPolling(message) {
  stopPrintPolling();
  hideReprintPanel();
  printJobId = '';
  els.printProgress.hidden = true;
  resetPrintButtons();
  setBusy('print', false);
  toast(message || '打印任务状态读取失败', 'error');
  document.dispatchEvent(
    new CustomEvent('pdfprint:done', { detail: { kind: 'print', ok: false } }),
  );
}

async function pollPrintJob(jobId) {
  if (printJobId !== jobId) return;
  try {
    const data = await api(`/api/print/${encodeURIComponent(jobId)}`);
    if (printJobId !== jobId) return;
    if (data.state === 'done' || data.state === 'failed' || data.state === 'cancelled') {
      finishPrintJob(data);
      return;
    }
    renderPrintProgress(data);
    if (data.state === 'attention') {
      syncReprintPanel(data);
    } else {
      hideReprintPanel();
    }
    printPollTimer = window.setTimeout(() => pollPrintJob(jobId), 500);
  } catch (error) {
    if (printJobId !== jobId) return;
    abortPrintPolling(error.message);
  }
}

async function cancelPrint() {
  if (!printJobId || els.printProgress.hidden) return;
  const jobId = printJobId;
  setPrintCancelButton(true);
  try {
    const data = await api(`/api/print/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' });
    if (printJobId !== jobId) return;
    if (!data.ok && data.state && ['done', 'cancelled', 'failed'].includes(data.state)) {
      pollPrintJob(jobId);
    }
  } catch (error) {
    if (printJobId !== jobId) return;
    setPrintCancelButton(false);
    toast(error.message, 'error');
  }
}

async function pausePrint() {
  if (!printJobId || els.printProgress.hidden) return;
  const jobId = printJobId;
  els.printPauseBtn.disabled = true;
  try {
    const data = await api(`/api/print/${encodeURIComponent(jobId)}/pause`, { method: 'POST' });
    if (printJobId !== jobId) return;
    if (!data.ok) {
      toast(data.message || '无法暂停', 'error');
      els.printPauseBtn.disabled = false;
      return;
    }
    pollPrintJob(jobId);
  } catch (error) {
    if (printJobId !== jobId) return;
    els.printPauseBtn.disabled = false;
    toast(error.message, 'error');
  }
}

async function resumePrint() {
  if (!printJobId || els.printProgress.hidden) return;
  const jobId = printJobId;
  els.printResumeBtn.disabled = true;
  try {
    const data = await api(`/api/print/${encodeURIComponent(jobId)}/resume`, { method: 'POST' });
    if (printJobId !== jobId) return;
    if (!data.ok) {
      toast(data.message || '无法继续', 'error');
      els.printResumeBtn.disabled = false;
      return;
    }
    pollPrintJob(jobId);
  } catch (error) {
    if (printJobId !== jobId) return;
    els.printResumeBtn.disabled = false;
    toast(error.message, 'error');
  }
}

async function printPdf(dryRun, queuedBody) {
  if (dryRun) {
    if (state.busy) return;
    if (!state.items.length || hasInvalidRanges()) {
      toast('请先添加 PDF 并检查页码范围', 'error');
      return;
    }
    els.testPrintBtn.disabled = true;
    try {
      const body = {
        items: itemsPayload(),
        opts: buildOpts(),
        printer: els.printer.value,
        copies: clampInt(els.copies.value, 1, 1, 99),
        duplex: els.duplex.value,
        quality: els.printQuality.value,
        fit: els.printFit.checked,
        page_by_page: els.printPageByPage.checked,
        color: els.printColor.value === 'color',
      };
      body.dry_run = true;
      const data = await api('/api/print', { method: 'POST', body: JSON.stringify(body) });
      showPrintResult(data, dryRun);
      if (data.ok) {
        toast(dryRun ? '打印通道可用' : '打印任务已发送', 'success');
      } else {
        toast(data.message || '打印失败', 'error');
      }
      document.dispatchEvent(
        new CustomEvent('pdfprint:done', {
          detail: { kind: dryRun ? 'test' : 'print', ok: Boolean(data.ok) },
        }),
      );
    } catch (error) {
      toast(error.message, 'error');
      document.dispatchEvent(
        new CustomEvent('pdfprint:done', {
          detail: { kind: dryRun ? 'test' : 'print', ok: false },
        }),
      );
    } finally {
      updateButtons();
    }
    return;
  }

  if (!queuedBody) {
    if (!state.items.length || hasInvalidRanges()) {
      toast('请先添加 PDF 并检查页码范围', 'error');
      return;
    }
    if (state.busy === 'print') {
      const freshBody = collectFreshPrintBody();
      if (!freshBody) {
        toast('没有新文件需要排队（正在打印的文件不会重复加入）', 'info');
        return;
      }
      printQueue.push(freshBody);
      renderPrintQueue();
      toast(`已加入打印队列（第 ${printQueue.length} 个）`, 'info');
      return;
    }
    if (state.busy) return;
    return submitPrintBody(collectPrintBody());
  }
  return submitPrintBody(queuedBody);
}

function collectPrintBody() {
  return {
    items: itemsPayload(),
    opts: buildOpts(),
    printer: els.printer.value,
    copies: clampInt(els.copies.value, 1, 1, 99),
    duplex: els.duplex.value,
    quality: els.printQuality.value,
    fit: els.printFit.checked,
    page_by_page: els.printPageByPage.checked,
    color: els.printColor.value === 'color',
  };
}

// 打印中追加队列时，只打包尚未送印的新文件；把这些 id 视为已占用，避免重复入队。
function collectFreshPrintBody() {
  const full = collectPrintBody();
  const fresh = (full.items || []).filter((item) => !state.printedItemIds.has(item.id));
  if (!fresh.length) return null;
  for (const item of fresh) state.printedItemIds.add(item.id);
  full.items = fresh;
  return full;
}

async function submitPrintBody(body) {
  for (const item of (body.items || [])) state.printedItemIds.add(item.id);
  setBusy('print', true);
  try {
    const data = await api('/api/print', { method: 'POST', body: JSON.stringify(body) });
    if (!data.async || !data.job_id) {
      showPrintResult(data, false);
      toast(data.ok ? (data.message || '打印任务已发送') : (data.message || '打印失败'), data.ok ? 'success' : 'error');
      document.dispatchEvent(
        new CustomEvent('pdfprint:done', { detail: { kind: 'print', ok: Boolean(data.ok) } }),
      );
      setBusy('print', false);
      return;
    }

    closePrintPreview();
    stopPrintPolling();
    printJobId = String(data.job_id);
    els.printProgress.hidden = false;
    setPrintCancelButton(false);
    renderPrintProgress(data);
    pollPrintJob(printJobId);
  } catch (error) {
    abortPrintPolling(error.message);
  }
}

function printTaskLabel(body) {
  const names = (body.items || []).map((it) => {
    const item = state.items.find((entry) => entry.id === it.id);
    return item ? item.name : '已移除的文件';
  });
  const head = names.slice(0, 2).join('、');
  const more = names.length > 2 ? ` 等 ${names.length} 个文件` : '';
  const copies = Number(body.copies) > 1 ? ` × ${body.copies} 份` : '';
  return `${head}${more}${copies}`;
}

function renderPrintQueue() {
  if (!els.printQueue) return;
  els.printQueue.hidden = printQueue.length === 0;
  if (els.printQueueCount) els.printQueueCount.textContent = String(printQueue.length);
  if (!els.printQueueList) return;
  els.printQueueList.innerHTML = '';
  printQueue.forEach((body, index) => {
    const row = document.createElement('li');
    const text = document.createElement('span');
    text.textContent = printTaskLabel(body);
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'print-queue-remove';
    remove.textContent = '移除';
    remove.addEventListener('click', () => {
      printQueue.splice(index, 1);
      renderPrintQueue();
    });
    row.append(text, remove);
    els.printQueueList.appendChild(row);
  });
}

function drainPrintQueue() {
  if (!printQueue.length || state.busy) return;
  const next = printQueue.shift();
  renderPrintQueue();
  window.setTimeout(() => printPdf(false, next), 400);
}

function clearPrintQueue(notify) {
  if (!printQueue.length) return;
  printQueue.length = 0;
  renderPrintQueue();
  if (notify) toast('已清空待打印队列', 'info');
}

/* ---------- 打印预览 ---------- */

function ppFormatSize() {
  const size = Array.isArray(state.pp.size) ? state.pp.size : [];
  if (size.length < 2) return '';
  return `${Number(size[0]).toFixed(0)} × ${Number(size[1]).toFixed(0)} pt`;
}

function ppLayout() {
  const img = els.pp.image;
  const canvas = els.pp.canvas;
  if (!img || !canvas) return;
  if (!img.naturalWidth || !img.naturalHeight) return;
  const padding = 44;
  const width = Math.max(120, canvas.clientWidth - padding);
  const height = Math.max(120, canvas.clientHeight - padding);
  const ratio = img.naturalWidth / img.naturalHeight;
  let drawWidth = width;
  let drawHeight = drawWidth / ratio;
  if (drawHeight > height) {
    drawHeight = height;
    drawWidth = drawHeight * ratio;
  }
  const scale = state.pp.fit ? 1 : state.pp.zoom;
  img.style.width = `${Math.round(drawWidth * scale)}px`;
  img.style.height = `${Math.round(drawHeight * scale)}px`;
  els.pp.zoomLabel.textContent = state.pp.fit ? '适应' : `${Math.round(state.pp.zoom * 100)}%`;
}

function ppSourceRange(index) {
  const nup = Math.max(1, Number(state.pp.nup) || 1);
  const total = Number(state.pp.sourceTotal) || nup;
  const start = index * nup + 1;
  const end = Math.min(start + nup - 1, total);
  if (start > total) return '空白页';
  return start === end ? `源页 ${start}` : `源页 ${start}–${end}`;
}

function ppLoadSheet(index) {
  const pp = state.pp;
  if (!pp.token || !pp.total) return;
  const safe = Math.max(0, Math.min(pp.total - 1, index));
  pp.index = safe;
  els.pp.counter.textContent = `${safe + 1} / ${pp.total}`;
  els.pp.prev.disabled = safe <= 0;
  els.pp.next.disabled = safe >= pp.total - 1;
  const dims = ppFormatSize();
  els.pp.sheetInfo.textContent = `${ppSourceRange(safe)}${dims ? ` · ${dims}` : ''}`;
  els.pp.error.hidden = true;
  els.pp.shimmer.hidden = false;
  els.pp.image.classList.remove('is-loaded');
  els.pp.image.hidden = true;

  for (const node of els.pp.strip.children) {
    node.classList.toggle('is-active', Number(node.dataset.index) === safe);
  }
  const active = els.pp.strip.children[safe];
  if (active && active.scrollIntoView) {
    active.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }

  const url = `/api/sheet_img/${pp.token}/${safe}`;
  const loader = new Image();
  pp.pending = loader;
  loader.onload = () => {
    if (pp.pending !== loader) return;
    els.pp.image.src = url;
    els.pp.image.hidden = false;
    els.pp.shimmer.hidden = true;
    ppLayout();
  };
  loader.onerror = () => {
    if (pp.pending !== loader) return;
    els.pp.shimmer.hidden = true;
    els.pp.error.hidden = false;
  };
  loader.src = url;
}

function ppBuildStrip() {
  els.pp.strip.innerHTML = '';
  for (let index = 0; index < state.pp.total; index += 1) {
    const thumb = document.createElement('button');
    thumb.type = 'button';
    thumb.className = 'pp-thumb';
    thumb.dataset.index = String(index);
    thumb.setAttribute('aria-label', `查看第 ${index + 1} 张`);
    const img = document.createElement('img');
    img.src = `/api/sheet_img/${state.pp.token}/${index}`;
    img.alt = `第 ${index + 1} 张缩略图`;
    img.loading = 'lazy';
    const label = document.createElement('span');
    label.textContent = String(index + 1);
    thumb.append(img, label);
    els.pp.strip.appendChild(thumb);
  }
}

async function openPrintPreview() {
  if (!state.items.length) {
    toast('请先添加 PDF 文件', 'error');
    return;
  }
  if (hasInvalidRanges()) {
    toast('页码范围格式不正确，请先修正高亮输入框', 'error');
    return;
  }
  const pp = els.pp;
  pp.root.hidden = false;
  document.body.classList.add('pp-open');
  requestAnimationFrame(() => pp.root.classList.add('is-open'));
  pp.progress.hidden = false;
  pp.meta.textContent = '正在拼版…';
  pp.strip.innerHTML = '';
  pp.image.hidden = true;
  pp.shimmer.hidden = false;
  pp.error.hidden = true;
  pp.counter.textContent = '—';
  pp.sheetInfo.textContent = '—';
  pp.print.disabled = true;
  pp.prev.disabled = true;
  pp.next.disabled = true;
  state.pp.fit = true;
  state.pp.zoom = 1;

  try {
    const data = await api('/api/sheets', {
      method: 'POST',
      body: JSON.stringify({ items: itemsPayload(), opts: buildOpts() }),
    });
    Object.assign(state.pp, {
      token: data.token,
      total: Number(data.total) || 0,
      paperSheets: Number.isFinite(Number(data.paper_sheets)) ? Number(data.paper_sheets) : Number(data.total) || 0,
      index: 0,
      nup: Number(data.nup) || state.opts.nup,
      sourceTotal: Number(data.source_pages) || 0,
      size: Array.isArray(data.size) ? data.size : [],
    });
    const label = PAPER_LABEL[state.opts.paper] || state.opts.paper;
    const dims = ppFormatSize();
    const sheetLabel = Number.isFinite(state.pp.paperSheets)
      ? state.pp.paperSheets
      : state.pp.total;
    pp.meta.textContent = `${sheetLabel} 张 · ${label}${dims ? ` · ${dims}` : ''}`;
    ppBuildStrip();
    ppLoadSheet(0);
    pp.print.disabled = false;
  } catch (error) {
    pp.meta.textContent = '预览生成失败';
    pp.shimmer.hidden = true;
    pp.error.hidden = false;
    pp.error.textContent = error.message || '预览生成失败';
    toast(error.message || '预览生成失败', 'error');
  } finally {
    pp.progress.hidden = true;
  }
}

function closePrintPreview() {
  const pp = els.pp;
  if (pp.root.hidden) return;
  pp.root.classList.remove('is-open');
  document.body.classList.remove('pp-open');
  window.setTimeout(() => {
    if (!pp.root.classList.contains('is-open')) pp.root.hidden = true;
  }, 240);
}

function bindPrintPreview() {
  if (!els.pp.root) return;
  els.openPreview.addEventListener('click', openPrintPreview);
  els.pp.close.addEventListener('click', closePrintPreview);
  if (els.pp.scrim) els.pp.scrim.addEventListener('click', closePrintPreview);
  els.pp.prev.addEventListener('click', () => ppLoadSheet(state.pp.index - 1));
  els.pp.next.addEventListener('click', () => ppLoadSheet(state.pp.index + 1));
  els.pp.strip.addEventListener('click', (event) => {
    const thumb = event.target.closest('.pp-thumb');
    if (!thumb) return;
    ppLoadSheet(Number(thumb.dataset.index) || 0);
  });
  els.pp.image.addEventListener('load', ppLayout);
  els.pp.zoomIn.addEventListener('click', () => {
    state.pp.fit = false;
    state.pp.zoom = Math.min(4, (state.pp.zoom || 1) * 1.25);
    ppLayout();
  });
  els.pp.zoomOut.addEventListener('click', () => {
    state.pp.fit = false;
    state.pp.zoom = Math.max(0.4, (state.pp.zoom || 1) / 1.25);
    ppLayout();
  });
  els.pp.zoomFit.addEventListener('click', () => {
    state.pp.fit = true;
    state.pp.zoom = 1;
    ppLayout();
  });
  els.pp.print.addEventListener('click', () => {
    if (els.pp.print.disabled) return;
    closePrintPreview();
    printPdf(false);
  });
  document.addEventListener('keydown', (event) => {
    if (els.pp.root.hidden) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      closePrintPreview();
      return;
    }
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      ppLoadSheet(state.pp.index - 1);
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      ppLoadSheet(state.pp.index + 1);
    } else if (event.key === '+' || event.key === '=') {
      event.preventDefault();
      els.pp.zoomIn.click();
    } else if (event.key === '-') {
      event.preventDefault();
      els.pp.zoomOut.click();
    }
  });
  window.addEventListener('resize', () => {
    if (!els.pp.root.hidden) window.clearTimeout(bindPrintPreview.timer);
    bindPrintPreview.timer = window.setTimeout(() => {
      if (!els.pp.root.hidden) ppLayout();
    }, 120);
  });
}

function renderLogLines(lines) {
  els.log.body.textContent = '';
  for (const line of lines || []) {
    const node = document.createElement('span');
    node.textContent = `${line}\n`;
    if (line.startsWith('[ERROR]')) node.className = 'is-error';
    else if (line.startsWith('[WARNING]')) node.className = 'is-warn';
    else if (line.startsWith('=====')) node.className = 'is-sep';
    els.log.body.appendChild(node);
  }
  els.log.body.scrollTop = els.log.body.scrollHeight;
}

async function refreshLog() {
  try {
    const data = await api('/api/logs?tail=400');
    els.log.path.textContent = data.path || '';
    els.log.path.title = data.path || '';
    renderLogLines(data.lines);
  } catch (error) {
    toast(error.message || '读取运行日志失败', 'error');
  }
}

function openLogModal() {
  els.log.root.hidden = false;
  document.body.classList.add('has-modal');
  refreshLog();
}

function closeLogModal() {
  els.log.root.hidden = true;
  document.body.classList.remove('has-modal');
}

function bindLog() {
  if (!els.logBtn || !els.log.root) return;
  els.logBtn.addEventListener('click', openLogModal);
  els.log.refresh.addEventListener('click', refreshLog);
  els.log.close.addEventListener('click', closeLogModal);
  els.log.backdrop.addEventListener('click', closeLogModal);
  els.log.copy.addEventListener('click', async () => {
    const value = els.log.body.textContent || '';
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
        toast('已复制', 'success');
        return;
      }
      throw new Error('clipboard unavailable');
    } catch (error) {
      const textarea = document.createElement('textarea');
      textarea.value = value;
      textarea.setAttribute('readonly', '');
      textarea.style.position = 'fixed';
      textarea.style.left = '-9999px';
      textarea.style.top = '0';
      document.body.appendChild(textarea);
      textarea.select();
      let copied = false;
      try {
        copied = document.execCommand('copy');
      } catch (fallbackError) {
        copied = false;
      }
      textarea.remove();
      if (copied) toast('已复制', 'success');
      else toast('复制失败，请手动选中', 'error');
    }
  });
  els.log.open.addEventListener('click', async () => {
    try {
      const data = await api('/api/logs/open', { method: 'POST' });
      if (!data.ok) throw new Error(data.message || '打开日志文件失败');
    } catch (error) {
      toast(error.message || '打开日志文件失败', 'error');
    }
  });
  document.addEventListener('keydown', (event) => {
    if (els.log.root.hidden || event.key !== 'Escape') return;
    event.preventDefault();
    closeLogModal();
  });
}

function bindSearch() {
  if (!els.searchToggle || !els.searchBox || !els.fileSearch) return;
  els.searchToggle.addEventListener('click', () => {
    const isOpen = els.searchBox.classList.contains('is-open');
    if (isOpen) {
      els.searchBox.classList.remove('is-open');
      els.searchToggle.setAttribute('aria-expanded', 'false');
      state.filter = '';
      els.fileSearch.value = '';
      applyFilter();
    } else {
      els.searchBox.classList.add('is-open');
      els.searchToggle.setAttribute('aria-expanded', 'true');
      els.fileSearch.focus();
    }
  });
  els.fileSearch.addEventListener('input', () => {
    state.filter = els.fileSearch.value;
    applyFilter();
  });
  els.fileSearch.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    event.stopPropagation();
    els.searchToggle.click();
  });
}

function bindActions() {
  els.buildBtn.addEventListener('click', buildPdf);
  els.printBtn.addEventListener('click', () => printPdf(false));
  els.testPrintBtn.addEventListener('click', () => printPdf(true));
  els.printCancelBtn.addEventListener('click', cancelPrint);
  els.printPauseBtn.addEventListener('click', pausePrint);
  els.printResumeBtn.addEventListener('click', resumePrint);
  els.printAttentionPage.addEventListener('input', syncReprintButtons);
  els.printReprintPageBtn.addEventListener('click', () => reprintPrint('page'));
  els.printReprintFromBtn.addEventListener('click', () => reprintPrint('from'));
  els.printReprintAllBtn.addEventListener('click', () => reprintPrint('all'));
  els.refreshPrinters.addEventListener('click', loadPrinters);
  els.selectAll.addEventListener('change', toggleSelectAll);
  els.deleteSelected.addEventListener('click', deleteSelectedItems);
  els.clearAllBtn.addEventListener('click', clearAllItems);
}

async function checkPrintResume() {
  try {
    const data = await api('/api/print/resume');
    const record = data && data.resume;
    if (!record) {
      els.printResumePanel.hidden = true;
      return;
    }
    const done = Number(record.pages_done) || 0;
    const total = Number(record.pages_total) || 0;
    els.printResumeInfo.textContent = `成品已完成 ${done}/${total} 页 · ${record.printer || '未指定打印机'}`;
    els.printResumePanel.hidden = false;
  } catch (error) {
    els.printResumePanel.hidden = true;
  }
}

async function startPrintResume() {
  els.printResumeLastBtn.disabled = true;
  try {
    const result = await api('/api/print/resume', { method: 'POST' });
    if (!result.ok || !result.job_id) throw new Error(result.error || '续打失败');
    els.printResumePanel.hidden = true;
    printJobId = String(result.job_id);
    els.printProgress.hidden = false;
    setPrintCancelButton(false);
    renderPrintProgress({
      state: 'printing',
      phase: '继续打印准备中…',
      pages_total: 0,
      pages_done: 0,
      percent: 0,
      can_pause: false,
    });
    toast(`已提交续打任务（剩余 ${result.pages_left || 0} 页）`, 'info');
    pollPrintJob(printJobId);
  } catch (error) {
    toast(error.message || '续打失败', 'error');
  } finally {
    els.printResumeLastBtn.disabled = false;
  }
}

async function dismissPrintResume() {
  els.printResumePanel.hidden = true;
  try {
    await api('/api/print/resume', { method: 'DELETE' });
  } catch (error) {
    // 忽略：下次启动会再次提示
  }
}

function init() {
  els.marginValue.textContent = `${els.margin.value} mm`;
  els.gutterValue.textContent = `${els.gutter.value} mm`;
  updateRangeFill(els.margin);
  updateRangeFill(els.gutter);
  state.opts.nup = Number(document.querySelector('#nupButtons .seg-btn.is-active')?.dataset.nup) || 4;
  state.opts.order = document.querySelector('#orderButtons .seg-btn.is-active')?.dataset.order || 'z';
  state.opts.scale = document.querySelector('#scaleButtons .seg-btn.is-active')?.dataset.scale || 'fit';
  state.opts.break_between_files = els.breakFiles.checked;
  state.opts.booklet = els.booklet.checked;
  state.opts.bookletBinding = document.querySelector("#bookletBindingButtons .seg-btn.is-active")?.dataset.binding || "left";
  updateSegmented(els.bookletBindingButtons, "binding", state.opts.bookletBinding);
  els.bookletBinding.hidden = !state.opts.booklet;
  updateNupUI();
  updateSegmented(els.orderButtons, 'order', state.opts.order);
  updateSegmented(els.scaleButtons, 'scale', state.opts.scale);
  renderFiles();
  resetPreview();
  bindUpload();
  bindFileList();
  bindSortControls();
  updateSortUI();
  bindSettings();
  bindActions();
  bindLog();
  bindSearch();
  bindPrintPreview();
  els.printResumeLastBtn.addEventListener('click', startPrintResume);
  els.printResumeDismissBtn.addEventListener('click', dismissPrintResume);
  checkPrintResume();
  loadPrinters();
}

document.addEventListener('dragover', (event) => event.preventDefault());
document.addEventListener('drop', (event) => event.preventDefault());
init();
