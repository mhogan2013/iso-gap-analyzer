/* ISO 9001:2015 Gap Analyzer — Frontend Logic */

'use strict';

// ── State ──────────────────────────────────────────────────────────────────
const state = {
  step: 1,           // 1=upload, 2=confirm, 3=analyzing, 4=report
  file: null,
  sessionId: null,
  uploadResult: null,
  analysisResults: [],
  report: null,
  actionPlanItems: [], // { idx, clause, clause_title, status, recommendation, itemState, note }
};

let pendingDeleteIdx = null;

// ── DOM refs ───────────────────────────────────────────────────────────────
const $ = id => document.getElementById(id);

// ── Step management ────────────────────────────────────────────────────────
function goToStep(n) {
  state.step = n;
  document.querySelectorAll('.step-panel').forEach(p => p.classList.remove('active'));
  $(`step-${n}`).classList.add('active');

  // Update step bar
  for (let i = 1; i <= 4; i++) {
    const dot = $(`dot-${i}`);
    const conn = $(`conn-${i}`);
    if (!dot) continue;
    dot.classList.remove('active', 'done');
    if (i < n) dot.classList.add('done');
    else if (i === n) dot.classList.add('active');
    if (conn) conn.classList.toggle('done', i < n);
  }
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

// ── Step 1: Upload ─────────────────────────────────────────────────────────
function initUpload() {
  const zone = $('upload-zone');
  const input = $('file-input');
  const browseLink = $('browse-link');
  const nextBtn = $('btn-upload-next');

  browseLink.addEventListener('click', () => input.click());
  $('replace-link').addEventListener('click', () => input.click());
  zone.addEventListener('click', e => { if (e.target !== browseLink) input.click(); });

  zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('drag-over'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('drag-over'));
  zone.addEventListener('drop', e => {
    e.preventDefault();
    zone.classList.remove('drag-over');
    const f = e.dataTransfer.files[0];
    if (f) setFile(f);
  });

  input.addEventListener('change', () => { if (input.files[0]) setFile(input.files[0]); });

  $('btn-remove-file').addEventListener('click', e => {
    e.stopPropagation();
    clearFile();
  });

  nextBtn.addEventListener('click', doUpload);
}

function setFile(file) {
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    showError('upload-error', 'Please select a PDF file.');
    return;
  }
  clearError('upload-error');
  state.file = file;
  $('file-name').textContent = file.name;
  $('file-size').textContent = formatBytes(file.size);
  $('file-selected').classList.add('show');
  $('upload-zone').classList.add('hidden');
  $('replace-hint').classList.remove('hidden');
  $('btn-upload-next').disabled = false;
}

function clearFile() {
  state.file = null;
  $('file-input').value = '';
  $('file-selected').classList.remove('show');
  $('upload-zone').classList.remove('hidden');
  $('replace-hint').classList.add('hidden');
  $('btn-upload-next').disabled = true;
  $('btn-upload-next').textContent = 'Next \u2192';
}

async function doUpload() {
  if (!state.file) return;
  const btn = $('btn-upload-next');
  btn.disabled = true;
  btn.textContent = 'Reading document…';
  clearError('upload-error');

  try {
    const form = new FormData();
    form.append('file', state.file);
    const res = await fetch('/api/upload', { method: 'POST', body: form });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Upload failed.');
    state.sessionId = data.session_id;
    state.uploadResult = data;
    populateConfirm(data);
    goToStep(2);
  } catch (err) {
    showError('upload-error', err.message);
    btn.disabled = false;
    btn.textContent = 'Next →';
  }
}

// ── Step 2: Confirm ────────────────────────────────────────────────────────
function populateConfirm(data) {
  $('conf-filename').textContent = data.filename;
  $('conf-pages').textContent = data.page_count;
  $('conf-sections').textContent = data.sections_detected;

  const list = $('headings-list');
  list.innerHTML = '';
  if (data.headings_preview.length === 0) {
    list.innerHTML = '<div class="text-muted" style="padding:8px 0;">No section headings detected — analysis will still run on full text.</div>';
  } else {
    data.headings_preview.forEach(h => {
      const item = document.createElement('div');
      item.className = 'heading-item';
      item.innerHTML = `
        <span class="log-title">${esc(h.heading)}</span>
        <span class="heading-page">p.${h.page}</span>`;
      list.appendChild(item);
    });
    if (data.sections_detected > 12) {
      const more = document.createElement('div');
      more.className = 'text-muted';
      more.style.paddingTop = '6px';
      more.textContent = `+ ${data.sections_detected - 12} more sections`;
      list.appendChild(more);
    }
  }
}

function initConfirm() {
  $('btn-start-analysis').addEventListener('click', startAnalysis);
  $('btn-back-upload').addEventListener('click', () => goToStep(1));
}

// ── Step 3: Analyzing ──────────────────────────────────────────────────────
function startAnalysis() {
  goToStep(3);
  state.analysisResults = [];
  $('clause-log').innerHTML = '';
  $('progress-bar-fill').style.width = '0%';
  $('progress-text').textContent = 'Starting…';
  $('spinner-status').textContent = 'Connecting to analysis engine…';

  const es = new EventSource(`/api/analyze/${state.sessionId}`);

  es.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    handleAnalysisEvent(ev, es);
  };

  es.onerror = () => {
    es.close();
    $('spinner-wrap').classList.add('hidden');
    showError('analysis-error', 'Connection lost. Please refresh and try again.');
  };
}

function handleAnalysisEvent(ev, es) {
  if (ev.event === 'start') {
    $('spinner-status').textContent = `Analyzing ${ev.total} clauses against your Quality Manual…`;
    $('progress-text').textContent = `0 / ${ev.total} clauses`;
  }

  if (ev.event === 'clause_start') {
    $('spinner-status').textContent = `Analyzing clause ${ev.clause}: ${ev.title}…`;
    addLogItem(ev.clause, ev.title, 'working');
  }

  if (ev.event === 'clause_done') {
    updateLogItem(ev.clause, ev.status);
    const pct = Math.round(ev.progress * 100);
    $('progress-bar-fill').style.width = pct + '%';
    $('progress-text').textContent = `${ev.index + 1} / ${ev.total} clauses`;
    state.analysisResults.push(ev);
  }

  if (ev.event === 'complete') {
    es.close();
    $('spinner-wrap').classList.add('hidden');
    $('progress-text').textContent = `Complete — ${ev.total} clauses analyzed`;
    setTimeout(() => loadReport(), 600);
  }

  if (ev.event === 'error') {
    es.close();
    $('spinner-wrap').classList.add('hidden');
    showError('analysis-error', ev.message || 'An error occurred during analysis.');
  }
}

function addLogItem(clause, title, statusClass) {
  const log = $('clause-log');
  const item = document.createElement('div');
  item.className = 'log-item';
  item.id = `log-${clause}`;
  item.innerHTML = `
    <span class="status-dot ${statusClass}"></span>
    <span class="log-clause">${esc(clause)}</span>
    <span class="log-title">${esc(title)}</span>
    <span class="log-status" id="log-status-${clause}"></span>`;
  log.appendChild(item);
  log.scrollTop = log.scrollHeight;
}

function updateLogItem(clause, status) {
  const dot = document.querySelector(`#log-${clause} .status-dot`);
  const statusEl = $(`log-status-${clause}`);
  if (dot) { dot.className = `status-dot ${status}`; }
  if (statusEl) {
    const labels = { ADDRESSED: 'Addressed', PARTIAL: 'Partial', ABSENT: 'Absent', ERROR: 'Review' };
    const colors = { ADDRESSED: '#1e7e34', PARTIAL: '#b45309', ABSENT: '#c62828', ERROR: '#9333ea' };
    statusEl.textContent = labels[status] || status;
    statusEl.style.color = colors[status] || '#555';
  }
}

// ── Step 4: Report ─────────────────────────────────────────────────────────
async function loadReport() {
  try {
    const res = await fetch(`/api/report/${state.sessionId}`);
    if (!res.ok) throw new Error('Could not load report.');
    state.report = await res.json();
    renderReport(state.report);
    goToStep(4);
  } catch (err) {
    showError('analysis-error', err.message);
  }
}

function renderReport(report) {
  const s = report.summary;

  // Summary stats
  $('stat-addressed').textContent = s.addressed;
  $('stat-partial').textContent   = s.partial;
  $('stat-absent').textContent    = s.absent;

  // Compliance bar
  const pct = s.compliance_pct;
  const color = pct >= 80 ? '#1e7e34' : pct >= 50 ? '#b45309' : '#c62828';
  $('compliance-pct-text').textContent = pct + '%';
  $('compliance-pct-text').style.color = color;
  $('compliance-bar-fill').style.width = pct + '%';
  $('compliance-bar-fill').style.background = color;
  $('compliance-sub').textContent = `${s.addressed} of ${s.total_clauses} clauses fully addressed`;

  // Findings by section
  renderFindingSection('findings-absent',    report.findings, 'ABSENT');
  renderFindingSection('findings-partial',   report.findings, 'PARTIAL');
  renderFindingSection('findings-addressed', report.findings, 'ADDRESSED');

  const errorSection = $('findings-error-wrap');
  if (s.error > 0) {
    errorSection.classList.remove('hidden');
    renderFindingSection('findings-error', report.findings, 'ERROR');
  }

  // Quality Manual link in persistent header
  const qmLink = $('report-qm-link');
  qmLink.textContent = report.quality_manual_filename || 'Quality Manual';
  qmLink.href = `/api/pdf/${state.sessionId}`;

  renderActionPlan(report);
}

function clauseSort(a, b) {
  const partsA = (a.clause || '').split('.').map(Number);
  const partsB = (b.clause || '').split('.').map(Number);
  for (let i = 0; i < Math.max(partsA.length, partsB.length); i++) {
    const diff = (partsA[i] || 0) - (partsB[i] || 0);
    if (diff !== 0) return diff;
  }
  return 0;
}

function renderFindingSection(containerId, findings, status) {
  const container = $(containerId);
  if (!container) return;
  container.innerHTML = '';

  const filtered = findings.filter(f => f.status === status).sort(clauseSort);
  if (filtered.length === 0) {
    container.innerHTML = '<p class="text-muted">None</p>';
    return;
  }

  filtered.forEach(f => {
    const qmRef = f.quality_manual_reference || {};
    let refHtml = '';
    if (status !== 'ABSENT' && status !== 'ERROR') {
      const parts = [];
      if (qmRef.page)    parts.push(`Page ${qmRef.page}`);
      if (qmRef.section) parts.push(`"${esc(qmRef.section)}"`);
      if (parts.length)  refHtml += `<div class="finding-ref"><strong>Quality Manual reference:</strong> ${parts.join(', ')}</div>`;
      if (qmRef.relevant_text) refHtml += `<div class="finding-excerpt">"${esc(qmRef.relevant_text)}"</div>`;
    }

    const gapHtml = f.gap_description
      ? `<div class="finding-gap"><strong>Gap:</strong> ${esc(f.gap_description)}</div>` : '';
    const recHtml = f.recommendation
      ? `<div class="finding-rec"><strong>Recommendation:</strong> ${esc(f.recommendation)}</div>` : '';

    const card = document.createElement('details');
    card.className = `finding-card ${status}`;
    card.innerHTML = `
      <summary class="finding-head">
        <span class="expand-icon"></span>
        <span class="finding-clause">Clause ${esc(f.clause)}</span>
        <span class="finding-title">${esc(f.clause_title || '')}</span>
        <span class="finding-badge badge-${status}">${statusLabel(status)}</span>
      </summary>
      <div class="finding-body">${refHtml}${gapHtml}${recHtml}</div>`;

    container.appendChild(card);
  });
}

function initReport() {
  $('btn-download-html').addEventListener('click', downloadActionPlan);
  $('btn-new-analysis').addEventListener('click', () => {
    clearFile();
    state.sessionId = null;
    state.uploadResult = null;
    state.analysisResults = [];
    state.report = null;
    state.actionPlanItems = [];
    const apTab = $('tab-action-plan');
    apTab.disabled = true;
    apTab.classList.remove('active');
    $('tab-report').classList.add('active');
    $('panel-report').classList.add('active');
    $('panel-action-plan').classList.remove('active');
    goToStep(1);
  });

  document.querySelectorAll('.report-tab').forEach(tab => {
    tab.addEventListener('click', () => {
      if (tab.disabled) return;
      document.querySelectorAll('.report-tab').forEach(t => t.classList.remove('active'));
      document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
      tab.classList.add('active');
      $(`panel-${tab.dataset.tab}`).classList.add('active');
    });
  });
}

// ── Action Plan ────────────────────────────────────────────────────────────

const TRASH_SVG = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 011-1h4a1 1 0 011 1v2"/></svg>`;

function renderActionPlan(report) {
  state.actionPlanItems = report.findings
    .map((f, idx) => ({ idx, clause: f.clause, clause_title: f.clause_title, status: f.status, recommendation: f.recommendation }))
    .filter(f => (f.status === 'ABSENT' || f.status === 'PARTIAL') && f.recommendation)
    .sort(clauseSort)
    .map(f => ({ ...f, itemState: 'active', note: '' }));

  if (state.actionPlanItems.length > 0) {
    $('tab-action-plan').disabled = false;
  }
  renderActionPlanList();
}

function renderActionPlanList() {
  const active    = state.actionPlanItems.filter(i => i.itemState === 'active');
  const completed = state.actionPlanItems.filter(i => i.itemState === 'completed');
  const deleted   = state.actionPlanItems.filter(i => i.itemState === 'deleted');

  const activeList = $('action-plan-active-list');
  activeList.innerHTML = '';
  if (active.length === 0 && completed.length === 0 && deleted.length === 0) {
    activeList.innerHTML = '<p class="text-muted">No action items.</p>';
  } else if (active.length === 0) {
    activeList.innerHTML = '<p class="text-muted" style="padding:12px 0;">All items have been addressed.</p>';
  } else {
    active.forEach(item => activeList.appendChild(buildApItem(item)));
  }

  const completedSection = $('action-plan-completed-section');
  const completedList    = $('action-plan-completed-list');
  $('ap-completed-count').textContent = completed.length;
  completedList.innerHTML = '';
  if (completed.length > 0) {
    completedSection.classList.remove('hidden');
    completed.forEach(item => completedList.appendChild(buildApItem(item)));
  } else {
    completedSection.classList.add('hidden');
  }

  const deletedSection = $('action-plan-deleted-section');
  const deletedList    = $('action-plan-deleted-list');
  $('ap-deleted-count').textContent = deleted.length;
  deletedList.innerHTML = '';
  if (deleted.length > 0) {
    deletedSection.classList.remove('hidden');
    deleted.forEach(item => deletedList.appendChild(buildApItem(item)));
  } else {
    deletedSection.classList.add('hidden');
  }
}

function buildApItem(item) {
  const div = document.createElement('div');
  div.className = `ap-item${item.itemState !== 'active' ? ' ' + item.itemState : ''}`;

  const badgeHtml = `<span class="finding-badge badge-${item.status}">${statusLabel(item.status)}</span>`;
  const recHtml   = `<span class="ap-item-rec">${esc(item.recommendation)}</span>`;

  if (item.itemState === 'active') {
    div.innerHTML = `
      <div class="ap-item-header">
        <input type="checkbox" class="ap-checkbox">
        <span class="ap-item-clause">Clause ${esc(item.clause)}</span>
        <span class="ap-item-title">${esc(item.clause_title)}</span>
        ${badgeHtml}
      </div>
      <div class="ap-item-body">
        ${recHtml}
        <button class="ap-item-trash" title="Delete item">${TRASH_SVG}</button>
      </div>`;
    div.querySelector('.ap-checkbox').addEventListener('change', () => {
      item.itemState = 'completed';
      renderActionPlanList();
    });
    div.querySelector('.ap-item-trash').addEventListener('click', () => openDeleteModal(item.idx));

  } else if (item.itemState === 'completed') {
    div.innerHTML = `
      <div class="ap-item-header">
        <input type="checkbox" class="ap-checkbox" checked>
        <span class="ap-item-clause">Clause ${esc(item.clause)}</span>
        <span class="ap-item-title">${esc(item.clause_title)}</span>
        ${badgeHtml}
      </div>
      <div class="ap-item-body">
        ${recHtml}
      </div>`;
    div.querySelector('.ap-checkbox').addEventListener('change', () => {
      item.itemState = 'active';
      renderActionPlanList();
    });

  } else { // deleted
    const noteHtml = item.note
      ? `<div class="ap-item-note">Note: ${esc(item.note)}</div>` : '';
    div.innerHTML = `
      <div class="ap-item-header">
        <span class="ap-item-clause">Clause ${esc(item.clause)}</span>
        <span class="ap-item-title">${esc(item.clause_title)}</span>
        ${badgeHtml}
      </div>
      <div class="ap-item-body">
        ${recHtml}
      </div>
      ${noteHtml}`;
  }

  return div;
}

function downloadActionPlan() {
  const report   = state.report || {};
  const filename = (report.quality_manual_filename || 'quality_manual')
    .replace(/\.pdf$/i, '').replace(/\s+/g, '_');
  const today    = new Date().toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
  const qmName   = report.quality_manual_filename || 'Quality Manual';

  const active    = state.actionPlanItems.filter(i => i.itemState === 'active');
  const completed = state.actionPlanItems.filter(i => i.itemState === 'completed');
  const deleted   = state.actionPlanItems.filter(i => i.itemState === 'deleted');
  const total     = active.length + completed.length;

  function apEsc(str) {
    return String(str || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }

  function badgeColor(status) {
    return status === 'ABSENT' ? '#c62828' : '#b45309';
  }

  function itemRow(item, opts = {}) {
    const color  = badgeColor(item.status);
    const label  = item.status === 'ABSENT' ? 'Absent' : 'Partial';
    const style  = opts.strikethrough ? 'text-decoration:line-through; opacity:0.55;' : '';
    const noteHtml = (opts.showNote && item.note)
      ? `<div style="font-size:12px;color:#888;font-style:italic;margin-top:4px;padding-left:20px;">Note: ${apEsc(item.note)}</div>` : '';
    return `
<div style="padding:12px 0;border-bottom:1px solid #e5e7eb;${style}">
  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
    <span style="font-weight:700;font-size:13px;white-space:nowrap;">Clause ${apEsc(item.clause)}</span>
    <span style="font-size:13px;color:#444;flex:1;">${apEsc(item.clause_title)}</span>
    <span style="font-size:11px;font-weight:700;color:#fff;background:${color};padding:2px 9px;border-radius:12px;white-space:nowrap;">${label}</span>
  </div>
  <div style="font-size:13px;color:#555;margin-top:5px;padding-left:20px;">${apEsc(item.recommendation)}</div>
  ${noteHtml}
</div>`;
  }

  function section(title, items, opts = {}) {
    if (items.length === 0) return '';
    return `
<div style="margin-bottom:32px;">
  <div style="font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:0.5px;color:#64748b;border-bottom:2px solid #dde3ef;padding-bottom:6px;margin-bottom:4px;">${title}</div>
  ${items.map(i => itemRow(i, opts)).join('')}
</div>`;
  }

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Action Plan Report</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0;}
  body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;font-size:15px;color:#1a1a2e;background:#fff;padding:40px;max-width:860px;margin:auto;}
  @media print{body{padding:20px;}}
</style>
</head>
<body>
<div style="border-bottom:3px solid #1a3a6b;padding-bottom:20px;margin-bottom:28px;">
  <div style="display:inline-flex;align-items:center;gap:8px;background:#1a3a6b;color:#fff;padding:8px 20px;border-radius:20px;font-size:12px;font-weight:600;letter-spacing:0.5px;margin-bottom:14px;">&#9679; ISO 9001:2015 Compliance Tool</div>
  <h1 style="font-size:22px;font-weight:700;color:#1a3a6b;margin-bottom:6px;">Action Plan Report</h1>
  <div style="font-size:13px;color:#64748b;">Quality Manual: <strong style="color:#1a1a2e;">${apEsc(qmName)}</strong> &nbsp;|&nbsp; Generated: ${today}</div>
</div>

<div style="display:flex;gap:16px;margin-bottom:32px;flex-wrap:wrap;">
  <div style="background:#f1f4fb;border-radius:8px;padding:14px 20px;text-align:center;min-width:100px;">
    <div style="font-size:28px;font-weight:800;color:#1a3a6b;">${total}</div>
    <div style="font-size:12px;color:#64748b;margin-top:2px;">Total Items</div>
  </div>
  <div style="background:#fff3e0;border-radius:8px;padding:14px 20px;text-align:center;min-width:100px;">
    <div style="font-size:28px;font-weight:800;color:#b45309;">${active.length}</div>
    <div style="font-size:12px;color:#64748b;margin-top:2px;">Pending</div>
  </div>
  <div style="background:#e8f5e9;border-radius:8px;padding:14px 20px;text-align:center;min-width:100px;">
    <div style="font-size:28px;font-weight:800;color:#1e7e34;">${completed.length}</div>
    <div style="font-size:12px;color:#64748b;margin-top:2px;">Completed</div>
  </div>
</div>

${section('Pending', active)}
${section('Completed', completed)}
${section('Deleted', deleted, { strikethrough: true, showNote: true })}
</body>
</html>`;

  const blob = new Blob([html], { type: 'text/html' });
  const url  = URL.createObjectURL(blob);
  const a    = document.createElement('a');
  a.href     = url;
  a.download = `action_plan_${filename}.html`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function openDeleteModal(itemIdx) {
  pendingDeleteIdx = itemIdx;
  const item = state.actionPlanItems.find(i => i.idx === itemIdx);
  $('delete-modal-clause-info').textContent = `Clause ${item.clause} — ${item.clause_title}`;
  $('delete-modal-note').value = '';
  $('delete-modal').classList.remove('hidden');
}

function closeDeleteModal() {
  $('delete-modal').classList.add('hidden');
  $('delete-modal-note').value = '';
  pendingDeleteIdx = null;
}

function initDeleteModal() {
  $('delete-modal-cancel').addEventListener('click', closeDeleteModal);
  $('delete-modal-confirm').addEventListener('click', () => {
    if (pendingDeleteIdx === null) return;
    const item = state.actionPlanItems.find(i => i.idx === pendingDeleteIdx);
    if (item) {
      item.note = $('delete-modal-note').value.trim();
      item.itemState = 'deleted';
    }
    closeDeleteModal();
    renderActionPlanList();
  });
  $('delete-modal').addEventListener('click', e => {
    if (e.target === $('delete-modal')) closeDeleteModal();
  });
}

// ── Utilities ──────────────────────────────────────────────────────────────
function esc(str) {
  if (!str) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatBytes(bytes) {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

function showError(id, msg) {
  const el = $(id);
  if (!el) return;
  el.textContent = msg;
  el.classList.remove('hidden');
}

function clearError(id) {
  const el = $(id);
  if (!el) return;
  el.textContent = '';
  el.classList.add('hidden');
}

function statusLabel(s) {
  return { ADDRESSED: 'Addressed', PARTIAL: 'Partial', ABSENT: 'Absent', ERROR: 'Review Required' }[s] || s;
}

// ── Init ───────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  initUpload();
  initConfirm();
  initReport();
  initDeleteModal();
  goToStep(1);
});
