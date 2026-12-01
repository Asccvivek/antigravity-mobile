/**
 * Antigravity Mobile Controller
 * Copyright (c) 2026 Vivek Debnath. All rights reserved.
 */
let currentCid = '';
let currentEtag = '';
let currentModel = 'MODEL_PLACEHOLDER_M525';
let availableModels = [];
let pendingInteraction = null;
let isSessionWorking = false;
let selectedFile = null;
let pollTimer = null;
let sidebarData = window.__INITIAL_SIDEBAR_DATA__ || { projects: {}, conversations: [], running_sessions: [] };

// -----------------------------------------------------------------------------
// Visual Viewport Lock (Prevents iOS Safari / PWA "floating" & header clipping)
// -----------------------------------------------------------------------------
function syncVisualViewport() {
  const vv = window.visualViewport;
  const h = vv ? vv.height : window.innerHeight;
  document.documentElement.style.setProperty('--vvh', `${Math.round(h)}px`);
  if (window.scrollY !== 0 || window.scrollX !== 0) {
    window.scrollTo(0, 0);
  }
}

// -----------------------------------------------------------------------------
// Initialization
// -----------------------------------------------------------------------------
document.addEventListener('DOMContentLoaded', async () => {
  syncVisualViewport();
  if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', syncVisualViewport);
    window.visualViewport.addEventListener('scroll', syncVisualViewport);
  }
  window.addEventListener('resize', syncVisualViewport);
  const promptEl = document.getElementById('promptInput');
  if (promptEl) {
    promptEl.addEventListener('focus', () => setTimeout(syncVisualViewport, 80));
    promptEl.addEventListener('blur', () => setTimeout(syncVisualViewport, 80));
  }

  initUrlParams();
  renderSidebar(sidebarData);
  fetchSidebar();
  await loadAvailableModels();
  await loadPermissionPreset();
  registerServiceWorker();
  startSyncLoop();

  // Refresh sidebar & messages whenever iOS Home Screen PWA resumes from background
  const refreshOnResume = () => {
    if (!document.hidden) {
      fetchSidebar();
      if (currentCid) fetchMessages(false);
    }
  };
  document.addEventListener('visibilitychange', refreshOnResume);
  window.addEventListener('focus', refreshOnResume);
  window.addEventListener('pageshow', refreshOnResume);
});

function initUrlParams() {
  const params = new URLSearchParams(window.location.search);
  const paramCid = params.get('cid');
  const storedCid = localStorage.getItem('agy_active_cid');

  if (paramCid) {
    currentCid = paramCid;
  } else if (storedCid && isSessionInSidebar(storedCid)) {
    currentCid = storedCid;
  } else if (sidebarData.running_sessions && sidebarData.running_sessions.length > 0) {
    currentCid = sidebarData.running_sessions[0].id;
  } else if (sidebarData.projects && sidebarData.projects['Direct Conversations'] && sidebarData.projects['Direct Conversations'].length > 0) {
    currentCid = sidebarData.projects['Direct Conversations'][0].id;
  } else if (sidebarData.projects && sidebarData.projects['Crack'] && sidebarData.projects['Crack'].length > 0) {
    currentCid = sidebarData.projects['Crack'][0].id;
  } else if (sidebarData.conversations && sidebarData.conversations.length > 0) {
    currentCid = sidebarData.conversations[0].id;
  }
}

function isSessionInSidebar(cid) {
  if (!sidebarData) return false;
  if (sidebarData.projects) {
    for (const convs of Object.values(sidebarData.projects)) {
      if (convs.some(c => c.id === cid)) return true;
    }
  }
  if (sidebarData.conversations && sidebarData.conversations.some(c => c.id === cid)) return true;
  return false;
}

// -----------------------------------------------------------------------------
// Sidebar & Navigation
// -----------------------------------------------------------------------------
function toggleSidebar(open) {
  const sidebar = document.getElementById('sidebar');
  const backdrop = document.getElementById('sidebarBackdrop');
  if (open) {
    sidebar.classList.remove('-translate-x-full');
    backdrop.classList.remove('hidden');
    fetchSidebar();
  } else {
    sidebar.classList.add('-translate-x-full');
    backdrop.classList.add('hidden');
  }
}

function renderSidebar(data) {
  sidebarData = data;
  const listContainer = document.getElementById('sidebarProjectList');
  listContainer.innerHTML = '';

  let currentTitle = 'Antigravity';
  let currentProject = '';

  // 1. Render Projects (including Direct Conversations)
  const projects = data.projects || {};
  for (const [pname, convs] of Object.entries(projects)) {
    const pGroup = document.createElement('div');
    pGroup.className = 'rounded-xl bg-slate-950/60 border border-slate-800/80 overflow-hidden';

    const header = document.createElement('div');
    header.className = 'px-3 py-2 bg-slate-900/80 flex items-center justify-between text-xs font-semibold text-slate-300';
    
    const isDirect = (pname === 'Direct Conversations');
    const folderIcon = isDirect
      ? `<svg class="w-3.5 h-3.5 text-sky-400 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" /></svg>`
      : `<svg class="w-3.5 h-3.5 text-amber-400/80 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z" /></svg>`;

    header.innerHTML = `
      <div class="flex items-center space-x-2 min-w-0">
        ${folderIcon}
        <span class="truncate ${isDirect ? 'text-sky-300' : 'text-slate-200'}">${escapeHtml(pname)}</span>
      </div>
      <div class="flex items-center space-x-1.5 flex-shrink-0">
        <button type="button" data-pname="${escapeHtml(pname)}" onclick="event.stopPropagation(); toggleSidebar(false); openNewSessionModal(this.dataset.pname);" class="w-5 h-5 rounded-md bg-slate-800 hover:bg-sky-600 text-slate-300 hover:text-white flex items-center justify-center text-xs font-bold transition" title="New chat in this folder">+</button>
        <span class="text-[10px] px-1.5 py-0.5 rounded-full ${isDirect ? 'bg-sky-950 text-sky-400 border border-sky-800/60' : 'bg-slate-800 text-slate-400'} font-mono">${convs.length}</span>
      </div>
    `;
    pGroup.appendChild(header);

    const itemsBox = document.createElement('div');
    itemsBox.className = 'divide-y divide-slate-800/50';

    if (convs.length === 0 && !isDirect) {
      const emptyRow = document.createElement('div');
      emptyRow.className = 'p-2.5 text-[11px] text-slate-500 hover:text-sky-300 hover:bg-slate-800/40 cursor-pointer transition flex items-center justify-between';
      emptyRow.onclick = () => { toggleSidebar(false); openNewSessionModal(pname); };
      emptyRow.innerHTML = `<span>No chats yet &mdash; start one</span><span class="text-sky-400">+</span>`;
      itemsBox.appendChild(emptyRow);
    }

    convs.forEach(c => {
      if (c.id === currentCid) {
        currentTitle = c.title;
        currentProject = pname;
      }
      const isSelected = (c.id === currentCid);
      const row = document.createElement('div');
      row.className = `p-2.5 flex items-center justify-between cursor-pointer transition text-xs ${isSelected ? 'bg-sky-950/60 text-sky-200 font-medium' : 'hover:bg-slate-800/60 text-slate-300'}`;
      row.onclick = () => selectSession(c.id);

      const statusDot = c.is_working 
        ? `<span class="w-2 h-2 rounded-full bg-amber-400 animate-pulse flex-shrink-0" title="Running"></span>`
        : `<span class="w-1.5 h-1.5 rounded-full ${isSelected ? 'bg-sky-400' : 'bg-slate-600'} flex-shrink-0"></span>`;

      row.innerHTML = `
        <div class="flex items-center space-x-2 min-w-0 pr-2">
          ${statusDot}
          <span class="truncate">${escapeHtml(c.title || 'Untitled Session')}</span>
        </div>
        <span class="text-[10px] text-slate-500 font-mono flex-shrink-0">${c.rel_time || ''}</span>
      `;
      itemsBox.appendChild(row);
    });

    pGroup.appendChild(itemsBox);
    listContainer.appendChild(pGroup);
  }

  // Update Top Header
  document.getElementById('headerTitle').textContent = currentTitle;
  document.getElementById('headerSubtitle').textContent = currentProject || 'Antigravity Session';

  // Background running banner check
  updateBackgroundRunningBanner(data.running_sessions || []);
}

function updateBackgroundRunningBanner(runningSessions) {
  const bar = document.getElementById('backgroundRunningBar');
  const text = document.getElementById('bgRunningText');
  const otherRunning = runningSessions.filter(s => s.id !== currentCid);

  if (otherRunning.length > 0) {
    const target = otherRunning[0];
    bar.setAttribute('data-target-cid', target.id);
    text.textContent = `Running: ${target.title} (${target.project_name})`;
    bar.classList.remove('hidden');
  } else {
    bar.classList.add('hidden');
  }
}

function jumpToRunningSession() {
  const bar = document.getElementById('backgroundRunningBar');
  const targetCid = bar.getAttribute('data-target-cid');
  if (targetCid) {
    selectSession(targetCid);
  }
}

function selectSession(cid) {
  if (currentCid === cid) {
    toggleSidebar(false);
    return;
  }
  currentCid = cid;
  localStorage.setItem('agy_active_cid', cid);
  currentEtag = '';
  pendingInteraction = null;
  history.replaceState(null, '', `/?cid=${cid}`);
  toggleSidebar(false);
  document.getElementById('chatMessages').innerHTML = '<div class="text-center py-8 text-xs text-slate-500">Loading conversation...</div>';
  fetchSidebar();
  fetchMessages(true);
}

// -----------------------------------------------------------------------------
// Live Messages & Polling Loop
// -----------------------------------------------------------------------------
let sidebarPollTick = 0;

function startSyncLoop() {
  if (pollTimer) clearTimeout(pollTimer);

  const poll = async () => {
    if (!document.hidden) {
      if (currentCid) await fetchMessages(false);
      sidebarPollTick += 1;
      if (sidebarPollTick % 4 === 0) {
        await fetchSidebar();
      }
    }
    const delay = isSessionWorking || pendingInteraction ? 1200 : (document.hidden ? 10000 : 4000);
    pollTimer = setTimeout(poll, delay);
  };

  poll();
}

async function fetchSidebar() {
  try {
    const res = await fetch('/api/sidebar');
    if (res.ok) {
      const data = await res.json();
      renderSidebar(data);
    }
  } catch (e) {}
}

async function fetchMessages(forceScroll = false) {
  if (!currentCid) return;
  try {
    const headers = {};
    if (currentEtag) headers['If-None-Match'] = currentEtag;

    const res = await fetch(`/api/messages?cid=${encodeURIComponent(currentCid)}`, { headers });
    if (res.status === 304) {
      // Unchanged
      return;
    }
    if (res.status === 401) {
      window.location.href = '/login';
      return;
    }
    if (!res.ok) return;

    currentEtag = res.headers.get('ETag') || '';
    const data = await res.json();
    renderConversation(data, forceScroll);
  } catch (err) {
    console.error('fetchMessages error:', err);
  }
}

// -----------------------------------------------------------------------------
// Rendering Conversation & Approval Cards
// -----------------------------------------------------------------------------
function renderConversation(data, forceScroll = false) {
  isSessionWorking = Boolean(data.is_working);
  pendingInteraction = data.pending_interaction || null;

  // Header Status Dot
  const statusDot = document.getElementById('statusDot');
  if (statusDot) {
    if (pendingInteraction) {
      statusDot.className = 'w-2.5 h-2.5 rounded-full bg-amber-400 animate-ping flex-shrink-0';
    } else if (isSessionWorking) {
      statusDot.className = 'w-2.5 h-2.5 rounded-full bg-amber-500 animate-pulse flex-shrink-0';
    } else {
      statusDot.className = 'w-2.5 h-2.5 rounded-full bg-emerald-500 flex-shrink-0';
    }
  }

  // 1. Render Message Turns
  const container = document.getElementById('chatMessages');
  container.innerHTML = '';

  const turns = data.turns || [];
  turns.forEach((turn, idx) => {
    if (turn.role === 'in_progress') return; // Handled separately below

    const msgBox = document.createElement('div');
    if (turn.role === 'user') {
      msgBox.className = 'flex justify-end min-w-0 max-w-full';
      const bubble = document.createElement('div');
      bubble.className = 'max-w-[85%] min-w-0 break-words bg-sky-600 text-white rounded-2xl rounded-tr-xs px-4 py-2.5 text-sm shadow-md';
      
      let html = `<div class="whitespace-pre-wrap">${escapeHtml(turn.text)}</div>`;
      if (turn.attachments && turn.attachments.length > 0) {
        html += '<div class="mt-2 flex flex-wrap gap-2">';
        turn.attachments.forEach(att => {
          html += `<img src="/api/image_preview?path=${encodeURIComponent(att)}" onclick="openLightbox(this.src)" class="w-20 h-20 object-cover rounded-lg border border-sky-400/40 cursor-pointer shadow-xs">`;
        });
        html += '</div>';
      }
      bubble.innerHTML = html;
      msgBox.appendChild(bubble);
    } else {
      // Model Assistant Response
      msgBox.className = 'flex justify-start min-w-0 max-w-full';
      const bubble = document.createElement('div');
      bubble.className = 'w-full min-w-0 max-w-full overflow-hidden bg-slate-900 border border-slate-800 rounded-2xl rounded-tl-xs p-4 text-sm shadow-md space-y-3';

      // Tool calls collapsible summary
      if (turn.tools && turn.tools.length > 0) {
        const toolsBox = document.createElement('details');
        toolsBox.className = 'text-xs bg-slate-950/70 border border-slate-800/80 rounded-xl p-2.5 text-slate-400 min-w-0 overflow-hidden';
        toolsBox.innerHTML = `
          <summary class="cursor-pointer font-medium text-slate-300 flex items-center justify-between gap-2">
            <span class="truncate">Tool Executions (${turn.tools.length})</span>
            <span class="text-[10px] text-slate-500 flex-shrink-0 truncate max-w-[120px]">${escapeHtml(turn.tools[turn.tools.length - 1].tool)}</span>
          </summary>
          <div class="mt-2 space-y-1.5 pt-2 border-t border-slate-800">
            ${turn.tools.map(t => `<div class="font-mono text-[11px] text-slate-400 break-words"><span class="text-sky-400">${escapeHtml(t.tool)}:</span> ${escapeHtml(t.summary)}</div>`).join('')}
          </div>
        `;
        bubble.appendChild(toolsBox);
      }

      // Render Markdown safely with table wrapper
      const prose = document.createElement('div');
      prose.className = 'prose text-slate-200 text-sm max-w-none min-w-0 break-words';
      prose.innerHTML = renderMarkdown(turn.text);
      bubble.appendChild(prose);

      msgBox.appendChild(bubble);
    }

    container.appendChild(msgBox);
  });

  // 2. Render Approval Card if Waiting
  renderApprovalCard(pendingInteraction);

  // 3. Render Live Running Task Card
  renderRunningCard(data);

  // 4. Render Queued Tasks
  renderQueue(data.queued_tasks || []);

  if (forceScroll) {
    scrollToBottom();
  }
}

function renderMarkdown(rawText) {
  if (!rawText) return '';
  try {
    let html = marked.parse(rawText);
    // Wrap tables with table-scroll-wrap for responsive horizontal scrolling
    html = html.replace(/<table([\s\S]*?)<\/table>/gi, '<div class="table-scroll-wrap"><table$1</table></div>');
    // Sanitize with DOMPurify
    if (window.DOMPurify) {
      html = DOMPurify.sanitize(html);
    }
    return html;
  } catch (e) {
    return `<p>${escapeHtml(rawText)}</p>`;
  }
}

// -----------------------------------------------------------------------------
// Approval Card (Remote Permission Approval)
// -----------------------------------------------------------------------------
function renderApprovalCard(interaction) {
  const container = document.getElementById('approvalCardContainer');
  if (!interaction) {
    container.innerHTML = '';
    return;
  }

  const isQuestion = (interaction.type === 'ask_question');
  const isCommand = (interaction.type === 'run_command');
  const isFile = (interaction.type === 'file_permission');

  if (isQuestion) {
    const options = interaction.options || [];
    let optionsHtml = '';
    if (options.length > 0) {
      optionsHtml = `
        <div class="space-y-2 my-3">
          <label class="block text-xs font-semibold text-sky-300">Choose an option:</label>
          ${options.map((opt, i) => `
            <div 
              onclick="selectQuestionOption(${i})" 
              id="opt_pill_${i}" 
              data-opt-val="${escapeHtml(opt)}"
              class="question-opt-pill p-2.5 rounded-xl bg-slate-900 border border-slate-700/80 hover:border-sky-500 cursor-pointer text-xs text-slate-200 transition flex items-center space-x-2"
            >
              <span class="w-4 h-4 rounded-full border border-slate-500 flex items-center justify-center flex-shrink-0 text-[10px] text-sky-400 font-mono">${i + 1}</span>
              <span class="flex-1 leading-snug">${escapeHtml(opt)}</span>
            </div>
          `).join('')}
        </div>
      `;
    }

    container.innerHTML = `
      <div class="approval-card-glow my-3 bg-slate-900/90 border-2 border-sky-500/80 rounded-2xl p-4 shadow-xl">
        <div class="flex items-center space-x-2 mb-2">
          <span class="p-1.5 rounded-lg bg-sky-500/20 text-sky-400">
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8.228 9c.549-1.165 2.03-2 3.772-2 2.21 0 4 1.343 4 3 0 1.4-1.278 2.575-3.006 2.907-.542.104-.994.54-.994 1.093m0 3h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"/>
            </svg>
          </span>
          <div>
            <h4 class="text-sm font-bold text-white">Antigravity Question</h4>
            <p class="text-xs text-sky-200/80">Select an answer or enter a custom response</p>
          </div>
        </div>

        <div class="text-xs text-slate-300 bg-slate-950/70 p-3 rounded-xl border border-slate-800 my-2 leading-relaxed">
          ${escapeHtml(interaction.description || interaction.question || 'Please select an option to proceed:')}
        </div>

        ${optionsHtml}

        <div class="my-2.5">
          <input 
            type="text" 
            id="customAnswerInput" 
            placeholder="Or type custom answer here..." 
            class="w-full px-3 py-2 bg-slate-950 border border-slate-700 rounded-xl text-xs text-white focus:outline-none focus:border-sky-500"
            style="font-size: 16px;"
          >
        </div>

        <div class="flex items-center space-x-2 pt-2">
          <button 
            type="button" 
            onclick="submitQuestionAnswer()"
            class="flex-1 py-2.5 px-4 bg-sky-600 hover:bg-sky-500 active:bg-sky-700 text-white font-semibold rounded-xl text-xs flex items-center justify-center space-x-1.5 shadow-lg transition"
          >
            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M5 13l4 4L19 7"/></svg>
            <span>Submit Answer</span>
          </button>
          <button 
            type="button" 
            onclick="submitInteraction(false)"
            class="py-2.5 px-4 bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 rounded-xl text-xs font-semibold flex items-center justify-center transition"
          >
            <span>Dismiss</span>
          </button>
        </div>
      </div>
    `;
    return;
  }

  const title = isCommand ? 'Shell Command Approval' : (isFile ? 'File Access Permission' : 'Permission Required');
  const subtitle = isCommand ? 'Antigravity is waiting to execute a local shell command' : 'Permission required to proceed with task';

  container.innerHTML = `
    <div class="approval-card-glow my-3 bg-amber-950/40 border-2 border-amber-500/80 rounded-2xl p-4 shadow-xl">
      <div class="flex items-center space-x-2 mb-2.5">
        <span class="p-1 rounded-md bg-amber-500/20 text-amber-400">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"/>
          </svg>
        </span>
        <div>
          <h4 class="text-sm font-bold text-amber-300">${escapeHtml(title)}</h4>
          <p class="text-xs text-amber-200/80">${escapeHtml(subtitle)}</p>
        </div>
      </div>

      <div class="bg-black/70 border border-amber-500/30 rounded-xl p-3 my-3 overflow-x-auto">
        <code class="text-xs font-mono text-emerald-400 break-all select-all">${escapeHtml(interaction.command || interaction.description)}</code>
      </div>

      <div class="flex items-center space-x-2 pt-1">
        <button 
          type="button" 
          onclick="submitInteraction(true)"
          class="flex-1 py-2.5 px-4 bg-emerald-600 hover:bg-emerald-500 active:bg-emerald-700 text-white font-semibold rounded-xl text-xs flex items-center justify-center space-x-1.5 shadow-lg transition"
        >
          <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M5 13l4 4L19 7"/></svg>
          <span>Approve & Continue</span>
        </button>
        <button 
          type="button" 
          onclick="submitInteraction(false)"
          class="py-2.5 px-4 bg-slate-800 hover:bg-red-950/80 text-slate-300 hover:text-red-300 border border-slate-700 rounded-xl text-xs font-semibold flex items-center justify-center transition"
        >
          <span>Deny</span>
        </button>
      </div>
    </div>
  `;
}

let selectedQuestionAnswer = '';

function selectQuestionOption(index) {
  document.querySelectorAll('.question-opt-pill').forEach((el, i) => {
    if (i === index) {
      el.classList.add('border-sky-400', 'bg-sky-950/60', 'text-sky-200');
      el.classList.remove('border-slate-700/80', 'bg-slate-900', 'text-slate-200');
      selectedQuestionAnswer = el.getAttribute('data-opt-val') || '';
    } else {
      el.classList.remove('border-sky-400', 'bg-sky-950/60', 'text-sky-200');
      el.classList.add('border-slate-700/80', 'bg-slate-900', 'text-slate-200');
    }
  });
  const custom = document.getElementById('customAnswerInput');
  if (custom) custom.value = '';
}

function submitQuestionAnswer() {
  const custom = document.getElementById('customAnswerInput');
  const answer = (custom && custom.value.trim()) ? custom.value.trim() : selectedQuestionAnswer;
  if (!answer) {
    showToast('Please select or type an answer.', 'warning');
    return;
  }
  submitInteraction(true, answer);
}

async function submitInteraction(confirm, answer = '', selectedOption = null) {
  if (!pendingInteraction || !currentCid) return;
  const interaction = pendingInteraction;
  pendingInteraction = null;
  renderApprovalCard(null);
  showToast(confirm ? (answer ? `Answer submitted: ${answer.substring(0, 30)}...` : 'Action approved. Continuing...') : 'Action denied.', confirm ? 'info' : 'warning');

  try {
    const res = await fetch('/api/interaction', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        cid: currentCid,
        trajectory_id: interaction.trajectory_id,
        step_index: interaction.step_index,
        confirm: confirm,
        command: interaction.command || '',
        answer: answer || '',
        selected_option: selectedOption,
        type: interaction.type === 'ask_question' ? 'askQuestion' : (interaction.type === 'file_permission' ? 'filePermission' : 'runCommand')
      })
    });
    if (res.ok) {
      setTimeout(() => fetchMessages(false), 400);
    }
  } catch (e) {
    showToast('Failed to deliver approval interaction.', 'error');
  }
}

// -----------------------------------------------------------------------------
// Permission Preset & Lightbox Handlers
// -----------------------------------------------------------------------------
let currentPermissionPreset = 'AGENT_PERMISSION_PRESET_TURBO';

async function loadPermissionPreset() {
  try {
    const res = await fetch('/api/permission_mode');
    if (res.ok) {
      const data = await res.json();
      currentPermissionPreset = data.preset;
      updatePermissionPill(data.label || 'Turbo', data.preset);
    }
  } catch (e) {}
}

function updatePermissionPill(label, preset) {
  const lbl = document.getElementById('permissionPillLabel');
  const icon = document.getElementById('permissionPillIcon');
  if (lbl) lbl.textContent = label;
  if (icon) {
    if (preset === 'AGENT_PERMISSION_PRESET_TURBO') {
      icon.textContent = '⚡';
    } else if (preset === 'AGENT_PERMISSION_PRESET_REQUEST_REVIEW') {
      icon.textContent = '🛡️';
    } else {
      icon.textContent = '⚙️';
    }
  }
}

async function cyclePermissionPreset() {
  const cycleMap = {
    'AGENT_PERMISSION_PRESET_TURBO': { next: 'AGENT_PERMISSION_PRESET_REQUEST_REVIEW', name: 'Review', note: 'Commands will pause for phone approval' },
    'AGENT_PERMISSION_PRESET_REQUEST_REVIEW': { next: 'AGENT_PERMISSION_PRESET_AUTO', name: 'Auto', note: 'Semi-autonomous execution' },
    'AGENT_PERMISSION_PRESET_AUTO': { next: 'AGENT_PERMISSION_PRESET_TURBO', name: 'Turbo', note: 'Full autonomous execution' }
  };
  const target = cycleMap[currentPermissionPreset] || cycleMap['AGENT_PERMISSION_PRESET_TURBO'];
  showToast(`Switching to: ${target.name}...`, 'info');

  try {
    const res = await fetch('/api/permission_mode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preset: target.next })
    });
    if (res.ok) {
      const data = await res.json();
      currentPermissionPreset = data.preset;
      updatePermissionPill(data.label || target.name, data.preset);
      showToast(`Permission Mode: ${target.name} (${target.note})`, 'success');
    }
  } catch (e) {
    showToast('Failed to change permission mode', 'error');
  }
}

// -----------------------------------------------------------------------------
// Live Running Card
// -----------------------------------------------------------------------------
function renderRunningCard(data) {
  const container = document.getElementById('runningCardContainer');
  if (!data.is_working && (!data.subagents || data.subagents.length === 0)) {
    container.innerHTML = '';
    return;
  }

  const subagents = data.subagents || [];
  const statusText = data.last_action || 'Executing tasks...';

  container.innerHTML = `
    <div class="my-3 bg-slate-900/90 border border-sky-500/40 rounded-2xl p-3.5 shadow-lg space-y-2">
      <div class="flex items-center justify-between">
        <div class="flex items-center space-x-2">
          <span class="relative flex h-2.5 w-2.5">
            <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-sky-400 opacity-75"></span>
            <span class="relative inline-flex rounded-full h-2.5 w-2.5 bg-sky-500"></span>
          </span>
          <span class="text-xs font-semibold text-sky-300">Antigravity Active</span>
        </div>
        <button 
          type="button" 
          onclick="cancelCurrentTask()"
          class="px-2 py-1 bg-red-600/80 hover:bg-red-500 active:bg-red-700 text-white text-[11px] font-semibold rounded-lg shadow-xs flex items-center space-x-1 transition"
        >
          <svg class="w-3 h-3 fill-current" viewBox="0 0 24 24"><path d="M6 6h12v12H6z"/></svg>
          <span>Stop Task</span>
        </button>
      </div>

      <div class="text-xs font-mono text-slate-300 bg-slate-950/70 rounded-lg p-2.5 border border-slate-800 truncate">
        ${escapeHtml(statusText)}
      </div>

      ${subagents.length > 0 ? `
        <div class="pt-1.5 border-t border-slate-800/60 space-y-1">
          <div class="text-[10px] text-slate-500 uppercase tracking-wider font-semibold">Subagents (${subagents.length})</div>
          ${subagents.map(s => `
            <div class="flex items-center justify-between text-xs text-slate-400">
              <span class="truncate font-medium text-slate-300">${escapeHtml(s.agent_name || s.title)}</span>
              <span class="text-[10px] text-sky-400 font-mono">${s.status}</span>
            </div>
          `).join('')}
        </div>
      ` : ''}
    </div>
  `;
}

async function cancelCurrentTask() {
  if (!currentCid) return;
  showToast('Cancelling current task...', 'warning');
  try {
    const res = await fetch('/api/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cid: currentCid })
    });
    if (res.ok) {
      showToast('Task cancelled successfully.', 'info');
      setTimeout(() => fetchMessages(false), 500);
    }
  } catch (e) {
    showToast('Failed to cancel task.', 'error');
  }
}

// -----------------------------------------------------------------------------
// Queue Visualization
// -----------------------------------------------------------------------------
function renderQueue(queue) {
  const container = document.getElementById('queueContainer');
  if (!queue || queue.length === 0) {
    container.innerHTML = '';
    return;
  }

  container.innerHTML = `
    <div class="my-2 bg-slate-950/60 border border-slate-800/80 rounded-xl p-3">
      <div class="text-[11px] font-semibold text-slate-400 mb-2 flex items-center space-x-1.5">
        <svg class="w-3.5 h-3.5 text-sky-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z"/></svg>
        <span>Queued Tasks (${queue.length})</span>
      </div>
      <div class="space-y-1">
        ${queue.map(q => `
          <div class="text-xs text-slate-400 p-2 bg-slate-900/60 rounded-lg border border-slate-800/40 flex items-center justify-between">
            <span class="truncate pr-2">${escapeHtml(q.text)}</span>
            <span class="text-[10px] text-slate-500 font-mono">${q.queued_at || ''}</span>
          </div>
        `).join('')}
      </div>
    </div>
  `;
}

// -----------------------------------------------------------------------------
// Message Sending & Input
// -----------------------------------------------------------------------------
function handleInputKey(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
}

function autoExpandTextarea(el) {
  el.style.height = 'auto';
  el.style.height = Math.min(el.scrollHeight, 128) + 'px';
}

function handleFileSelected(e) {
  const file = e.target.files[0];
  if (!file) return;
  selectedFile = file;

  const preview = document.getElementById('attachmentPreview');
  const previewImg = document.getElementById('attachmentPreviewImg');
  const name = document.getElementById('attachmentName');

  previewImg.src = URL.createObjectURL(file);
  name.textContent = file.name;
  preview.classList.remove('hidden');
}

function clearAttachment() {
  selectedFile = null;
  document.getElementById('fileInput').value = '';
  document.getElementById('attachmentPreview').classList.add('hidden');
}

async function sendMessage() {
  const input = document.getElementById('promptInput');
  const text = input.value.trim();
  if (!text && !selectedFile) return;
  if (!currentCid) return;

  abortSpeechBeforeSend();

  const btnSend = document.getElementById('btnSend');
  btnSend.disabled = true;

  try {
    let res;
    if (selectedFile) {
      const formData = new FormData();
      formData.append('cid', currentCid);
      formData.append('text', text || 'Please inspect attached image.');
      if (currentModel) formData.append('model', currentModel);
      formData.append('file', selectedFile);

      res = await fetch('/api/send_message', {
        method: 'POST',
        body: formData
      });
    } else {
      res = await fetch('/api/send_message', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          cid: currentCid,
          text: text,
          model: currentModel
        })
      });
    }

    if (res.ok) {
      input.value = '';
      input.style.height = 'auto';
      clearAttachment();
      isSessionWorking = true;
      setTimeout(() => fetchMessages(true), 300);
    } else {
      showToast('Failed to send message.', 'error');
    }
  } catch (err) {
    showToast('Network error sending message.', 'error');
  } finally {
    btnSend.disabled = false;
  }
}

// -----------------------------------------------------------------------------
// New Folder & New Conversation Modals
// -----------------------------------------------------------------------------
function openNewFolderModal() {
  const modal = document.getElementById('newFolderModal');
  const nameIn = document.getElementById('newFolderNameInput');
  const pathIn = document.getElementById('newFolderPathInput');
  if (nameIn) nameIn.value = '';
  if (pathIn) pathIn.value = '';
  if (modal) modal.classList.remove('hidden');
  if (nameIn) setTimeout(() => nameIn.focus(), 50);
}

function closeNewFolderModal() {
  const modal = document.getElementById('newFolderModal');
  if (modal) modal.classList.add('hidden');
}

async function submitNewFolder() {
  const nameIn = document.getElementById('newFolderNameInput');
  const pathIn = document.getElementById('newFolderPathInput');
  const btn = document.getElementById('btnCreateFolder');
  const name = (nameIn ? nameIn.value : '').trim();
  const folder_path = (pathIn ? pathIn.value : '').trim();
  if (!name) {
    showToast('Please enter a folder name.', 'warning');
    return;
  }
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Creating...';
  }
  try {
    const res = await fetch('/api/new_project', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, folder_path })
    });
    const data = await res.json();
    if (!res.ok) {
      showToast(data.error || 'Failed to create folder.', 'error');
      return;
    }
    if (data.sidebar) renderSidebar(data.sidebar);
    else await fetchSidebar();
    closeNewFolderModal();
    showToast(`Folder "${name}" added!`, 'info');
    openNewSessionModal(name);
  } catch (e) {
    showToast('Network error creating folder.', 'error');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Create Folder';
    }
  }
}

function openNewSessionModal(preselectFolder = '') {
  const modal = document.getElementById('newChatModal');
  const sel = document.getElementById('newChatProjectSelect');
  const promptIn = document.getElementById('newChatPromptInput');
  if (sel) {
    const projIds = (sidebarData && sidebarData.project_ids) || {};
    const projNames = Object.keys((sidebarData && sidebarData.projects) || {});
    let opts = `<option value="direct">Direct Conversations</option>`;
    for (const pname of projNames) {
      if (pname === 'Direct Conversations') continue;
      const pid = projIds[pname] || '';
      if (pid) {
        opts += `<option value="${escapeHtml(pid)}" data-pname="${escapeHtml(pname)}">${escapeHtml(pname)}</option>`;
      }
    }
    sel.innerHTML = opts;
    if (preselectFolder && preselectFolder !== 'Direct Conversations' && projIds[preselectFolder]) {
      sel.value = projIds[preselectFolder];
    }
  }
  if (promptIn) promptIn.value = '';
  if (modal) modal.classList.remove('hidden');
  if (promptIn) setTimeout(() => promptIn.focus(), 50);
}

function closeNewSessionModal() {
  const modal = document.getElementById('newChatModal');
  if (modal) modal.classList.add('hidden');
}

async function submitNewSession() {
  const sel = document.getElementById('newChatProjectSelect');
  const promptIn = document.getElementById('newChatPromptInput');
  const btn = document.getElementById('btnCreateChat');
  const project_id = sel ? sel.value : 'direct';
  const promptText = (promptIn ? promptIn.value : '').trim();
  if (!promptText) {
    showToast('Please enter an initial prompt or title.', 'warning');
    return;
  }
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Starting...';
  }
  try {
    const title = promptText.slice(0, 60);
    const res = await fetch('/api/new_session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, prompt: promptText, project_id })
    });
    const data = await res.json();
    if (res.ok && data.cid) {
      closeNewSessionModal();
      if (data.sidebar) renderSidebar(data.sidebar);
      else await fetchSidebar();
      selectSession(data.cid);
      showToast('Conversation started!', 'info');
    } else {
      showToast('Failed to start conversation.', 'error');
    }
  } catch (e) {
    showToast('Network error starting conversation.', 'error');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Start Chat';
    }
  }
}

async function createNewSessionPrompt() {
  openNewSessionModal();
}

// -----------------------------------------------------------------------------
// Model Selection Modal
// -----------------------------------------------------------------------------
async function loadAvailableModels(force = false) {
  try {
    const res = await fetch(force ? '/api/models?force=1' : '/api/models');
    if (res.ok) {
      const data = await res.json();
      availableModels = data.models || [];
      if (data.default_model) {
        currentModel = data.default_model;
      }
      updateModelPillLabel();
    }
  } catch (e) {}
}

function updateModelPillLabel() {
  const found = availableModels.find(m => m.model === currentModel);
  const label = found ? found.label.replace('Gemini ', '').replace(/\s*\([^)]*\)/, '') : 'Model';
  document.getElementById('modelPillLabel').textContent = label;
}

function openModelSelector() {
  const modal = document.getElementById('modelModal');
  const list = document.getElementById('modelListOptions');
  list.innerHTML = '';

  availableModels.forEach(m => {
    const isSelected = (m.model === currentModel);
    const isDisabled = !!m.disabled || m.available === false;
    const item = document.createElement('div');
    item.className = `p-2.5 rounded-xl border flex items-center justify-between transition text-xs ${
      isDisabled
        ? 'bg-slate-950/40 border-slate-800/50 text-slate-500 cursor-not-allowed opacity-70'
        : isSelected
          ? 'bg-sky-950/80 border-sky-500 text-sky-200 cursor-pointer'
          : 'bg-slate-950/60 border-slate-800 text-slate-300 hover:bg-slate-800 cursor-pointer'
    }`;
    if (!isDisabled) {
      item.onclick = () => {
        currentModel = m.model;
        updateModelPillLabel();
        closeModelSelector();
        showToast(`Selected model: ${m.label}`, 'info');
      };
    }

    let quotaBadge = '';
    if (typeof m.remainingFraction === 'number') {
      const pct = Math.round(m.remainingFraction * 100);
      const badgeColor = pct >= 50 ? 'text-emerald-400 bg-emerald-950/70 border-emerald-800/60'
        : pct >= 20 ? 'text-amber-300 bg-amber-950/70 border-amber-800/60'
        : 'text-rose-300 bg-rose-950/70 border-rose-800/60';
      quotaBadge = `<span class="text-[10px] px-1.5 py-0.5 rounded border font-mono ${badgeColor}">${pct}%</span>`;
    } else if (m.tagTitle) {
      quotaBadge = `<span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">${escapeHtml(m.tagTitle)}</span>`;
    }

    item.innerHTML = `
      <div class="min-w-0 pr-2 flex-1">
        <div class="font-semibold truncate">${escapeHtml(m.label)}</div>
        <div class="text-[10px] text-slate-400 truncate">${escapeHtml(m.tagDescription || m.tagTitle || '')}</div>
      </div>
      <div class="flex items-center space-x-2 flex-shrink-0">
        ${quotaBadge}
        ${isSelected ? '<span class="text-sky-400 font-bold">&check;</span>' : ''}
      </div>
    `;
    list.appendChild(item);
  });

  modal.classList.remove('hidden');
}

function closeModelSelector(e) {
  document.getElementById('modelModal').classList.add('hidden');
}

// -----------------------------------------------------------------------------
// Antigravity Settings & Model Usage Modal
// -----------------------------------------------------------------------------
let currentSettingsData = null;
let currentSettingsTab = 'all';
let showAllGrants = false;

function openSettingsModal(initialTab = null) {
  if (initialTab) currentSettingsTab = initialTab;
  const modal = document.getElementById('settingsModal');
  modal.classList.remove('hidden');
  updateSettingsTabButtons();
  fetchSettings(false);
}

function closeSettingsModal(e) {
  document.getElementById('settingsModal').classList.add('hidden');
}

function setSettingsTab(tab) {
  currentSettingsTab = tab;
  updateSettingsTabButtons();
  if (currentSettingsData) renderSettingsModal(currentSettingsData);
}

function updateSettingsTabButtons() {
  document.querySelectorAll('.settings-tab-btn').forEach(btn => {
    const active = btn.getAttribute('data-stab') === currentSettingsTab;
    btn.className = active
      ? 'settings-tab-btn px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-sky-600 text-white whitespace-nowrap transition'
      : 'settings-tab-btn px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-slate-800 text-slate-300 hover:bg-slate-700 whitespace-nowrap transition';
  });
}

async function fetchSettings(force = false) {
  const btn = document.getElementById('btnRefreshSettings');
  if (btn) btn.textContent = '...';
  try {
    const res = await fetch(force ? '/api/settings?force=1' : '/api/settings');
    if (!res.ok) throw new Error('HTTP ' + res.status);
    currentSettingsData = await res.json();
    if (Array.isArray(currentSettingsData.models) && currentSettingsData.models.length > 0) {
      availableModels = currentSettingsData.models;
    }
    renderSettingsModal(currentSettingsData);
  } catch (e) {
    const body = document.getElementById('settingsBody');
    if (body) {
      body.innerHTML = `<div class="p-4 rounded-xl bg-rose-950/50 border border-rose-800 text-rose-200 text-xs">Failed to load live settings. Tap Refresh to retry.</div>`;
    }
  } finally {
    if (btn) btn.textContent = 'Refresh';
  }
}

function formatResetRelative(isoStr) {
  if (!isoStr) return '';
  const target = Date.parse(isoStr);
  if (Number.isNaN(target)) return '';
  const diffMs = target - Date.now();
  if (diffMs <= 0) return 'Refreshing soon';
  const totalMins = Math.floor(diffMs / 60000);
  const days = Math.floor(totalMins / 1440);
  const hours = Math.floor((totalMins % 1440) / 60);
  const mins = totalMins % 60;
  if (days > 0) return `Resets in ${days}d ${hours}h`;
  if (hours > 0) return `Resets in ${hours}h ${mins}m`;
  return `Resets in ${mins}m`;
}

function getQuotaBarColor(pct) {
  if (pct >= 50) return 'bg-emerald-500';
  if (pct >= 20) return 'bg-amber-400';
  return 'bg-rose-500';
}

function renderSegmentedButtons(options, currentVal, keyName) {
  return `<div class="grid gap-1.5" style="grid-template-columns: repeat(${options.length}, minmax(0, 1fr));">
    ${options.map(opt => {
      const active = (opt.value === currentVal);
      return `<button type="button" onclick="updateAntigravitySetting('${keyName}', '${opt.value}')" class="py-1.5 px-2 rounded-lg border text-[11px] font-medium transition text-center ${
        active
          ? 'bg-sky-600/20 border-sky-500 text-sky-200 font-semibold'
          : 'bg-slate-950/70 border-slate-800 text-slate-400 hover:bg-slate-800 hover:text-slate-200'
      }">${escapeHtml(opt.label)}</button>`;
    }).join('')}
  </div>`;
}

function renderSettingsModal(data) {
  const body = document.getElementById('settingsBody');
  if (!body || !data) return;

  const acct = data.account || {};
  const quota = data.quota || {};
  const groups = quota.groups || [];
  const models = data.models || [];
  const us = data.userSettings || {};
  const mcpServers = data.mcpServers || [];
  const plugins = data.plugins || [];
  const skills = data.skills || [];
  const rules = data.rules || [];
  const mobile = data.mobile || {};

  const sub = document.getElementById('settingsSubtitle');
  if (sub && (acct.tierName || acct.email)) {
    sub.textContent = [acct.tierName || acct.planName, acct.email].filter(Boolean).join(' • ');
  }

  const showUsage = currentSettingsTab === 'all' || currentSettingsTab === 'usage';
  const showPerms = currentSettingsTab === 'all' || currentSettingsTab === 'permissions';
  const showTools = currentSettingsTab === 'all' || currentSettingsTab === 'tools';
  const showSys = currentSettingsTab === 'all' || currentSettingsTab === 'system';

  let html = '';

  // 1. MODEL USAGE & QUOTA
  if (showUsage) {
    html += `<section class="space-y-2.5">
      <div class="flex items-center justify-between">
        <h4 class="text-[11px] font-bold uppercase tracking-wider text-sky-400">Model Usage &amp; Quotas</h4>
        ${acct.tierName ? `<span class="text-[10px] px-2 py-0.5 rounded-full bg-sky-950/80 border border-sky-700/60 text-sky-300 font-semibold">${escapeHtml(acct.tierName)}</span>` : ''}
      </div>`;

    // Plan Credits Summary
    if (acct.monthlyPromptCredits || acct.monthlyFlowCredits) {
      html += `<div class="grid grid-cols-2 gap-2">
        <div class="p-2.5 rounded-xl bg-slate-950/80 border border-slate-800">
          <div class="text-[10px] text-slate-400">Prompt Credits</div>
          <div class="text-sm font-bold text-white mt-0.5 font-mono">${Number(acct.availablePromptCredits || 0).toLocaleString()} <span class="text-[10px] text-slate-500 font-normal">/ ${Number(acct.monthlyPromptCredits || 0).toLocaleString()}</span></div>
        </div>
        <div class="p-2.5 rounded-xl bg-slate-950/80 border border-slate-800">
          <div class="text-[10px] text-slate-400">Flow Credits</div>
          <div class="text-sm font-bold text-white mt-0.5 font-mono">${Number(acct.availableFlowCredits || 0).toLocaleString()} <span class="text-[10px] text-slate-500 font-normal">/ ${Number(acct.monthlyFlowCredits || 0).toLocaleString()}</span></div>
        </div>
      </div>`;
    }

    // Quota Groups (5-hour & Weekly limits from RetrieveUserQuotaSummary)
    if (groups.length > 0) {
      groups.forEach(grp => {
        const buckets = grp.buckets || [];
        html += `<div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800 space-y-2.5">
          <div>
            <div class="font-semibold text-white text-xs">${escapeHtml(grp.displayName || 'Model Group')}</div>
            ${grp.description ? `<div class="text-[10px] text-slate-400 mt-0.5">${escapeHtml(grp.description)}</div>` : ''}
          </div>
          <div class="space-y-2">
            ${buckets.map(b => {
              const pct = Math.max(0, Math.min(100, Math.round((b.remainingFraction ?? 1) * 100)));
              const resetTxt = b.description || formatResetRelative(b.resetTime);
              return `<div>
                <div class="flex items-center justify-between text-[11px] mb-1">
                  <span class="text-slate-300 font-medium">${escapeHtml(b.displayName || b.window || 'Quota')}</span>
                  <span class="font-mono font-bold text-white">${pct}%</span>
                </div>
                <div class="w-full h-1.5 rounded-full bg-slate-800 overflow-hidden">
                  <div class="h-full rounded-full ${getQuotaBarColor(pct)} transition-all" style="width: ${pct}%"></div>
                </div>
                ${resetTxt ? `<div class="text-[10px] text-slate-500 mt-1">${escapeHtml(resetTxt)}</div>` : ''}
              </div>`;
            }).join('')}
          </div>
        </div>`;
      });
    }

    // Per-Model Breakdown
    if (models.length > 0) {
      html += `<div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800 space-y-2">
        <div class="text-[11px] font-semibold text-slate-300">Individual Model Limits</div>
        <div class="divide-y divide-slate-800/70">
          ${models.map(m => {
            const hasFrac = typeof m.remainingFraction === 'number';
            const pct = hasFrac ? Math.round(m.remainingFraction * 100) : null;
            const resetRel = formatResetRelative(m.resetTime);
            const statusText = m.disabled ? 'Locked' : (pct !== null ? `${pct}% left` : (m.tagTitle || 'Ready'));
            const statusCls = m.disabled ? 'text-slate-500' : (pct !== null ? (pct >= 50 ? 'text-emerald-400' : pct >= 20 ? 'text-amber-300' : 'text-rose-400') : 'text-slate-400');
            return `<div class="py-1.5 flex items-center justify-between gap-2">
              <div class="min-w-0">
                <div class="text-[11px] font-medium text-slate-200 truncate">${escapeHtml(m.label)}</div>
                ${resetRel && !m.disabled ? `<div class="text-[10px] text-slate-500">${escapeHtml(resetRel)}</div>` : ''}
              </div>
              <span class="text-[11px] font-mono font-semibold flex-shrink-0 ${statusCls}">${escapeHtml(statusText)}</span>
            </div>`;
          }).join('')}
        </div>
      </div>`;
    }

    if (quota.description) {
      html += `<p class="text-[10px] leading-relaxed text-slate-500 px-1">${escapeHtml(quota.description)}</p>`;
    }
    html += `</section>`;
  }

  // 2. AGENT PERMISSIONS & POLICIES
  if (showPerms) {
    const grants = us.globalAllowGrants || [];
    const shownGrants = showAllGrants ? grants : grants.slice(0, 6);
    html += `<section class="space-y-2.5">
      <h4 class="text-[11px] font-bold uppercase tracking-wider text-amber-400">Agent Permissions &amp; Security</h4>
      <div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800 space-y-3">
        <div>
          <div class="text-[11px] font-semibold text-slate-200 mb-1.5">Permission Preset</div>
          ${renderSegmentedButtons([
            { value: 'AGENT_PERMISSION_PRESET_TURBO', label: '⚡ Turbo' },
            { value: 'AGENT_PERMISSION_PRESET_AUTO', label: '⚙️ Auto' },
            { value: 'AGENT_PERMISSION_PRESET_REQUEST_REVIEW', label: '🛡️ Review' }
          ], us.permissionPreset, 'permissionPreset')}
        </div>

        <div>
          <div class="text-[11px] font-semibold text-slate-200 mb-1.5">Terminal Auto-Execution</div>
          ${renderSegmentedButtons([
            { value: 'CASCADE_COMMANDS_AUTO_EXECUTION_EAGER', label: 'Eager' },
            { value: 'CASCADE_COMMANDS_AUTO_EXECUTION_AUTO', label: 'Auto' },
            { value: 'CASCADE_COMMANDS_AUTO_EXECUTION_OFF', label: 'Ask Always' }
          ], us.autoExecutionPolicy, 'autoExecutionPolicy')}
        </div>

        <div>
          <div class="text-[11px] font-semibold text-slate-200 mb-1.5">Non-Workspace File Access</div>
          ${renderSegmentedButtons([
            { value: 'AGENT_SETTING_POLICY_ALLOW', label: 'Allow' },
            { value: 'AGENT_SETTING_POLICY_ASK', label: 'Ask' },
            { value: 'AGENT_SETTING_POLICY_DENY', label: 'Deny' }
          ], us.nonWorkspaceFileAccessPolicy, 'nonWorkspaceFileAccessPolicy')}
        </div>

        <div class="pt-1 border-t border-slate-800/80 flex items-center justify-between">
          <div>
            <div class="text-[11px] font-semibold text-slate-200">Terminal Sandbox</div>
            <div class="text-[10px] text-slate-400">Isolate shell commands in sandbox</div>
          </div>
          <button type="button" onclick="updateAntigravitySetting('enableTerminalSandbox', ${!us.enableTerminalSandbox})" class="px-3 py-1 rounded-full text-[11px] font-semibold border transition ${us.enableTerminalSandbox ? 'bg-emerald-600/20 border-emerald-500 text-emerald-300' : 'bg-slate-800 border-slate-700 text-slate-400'}">
            ${us.enableTerminalSandbox ? 'ON' : 'OFF'}
          </button>
        </div>

        <div class="pt-1 border-t border-slate-800/80 flex items-center justify-between">
          <div>
            <div class="text-[11px] font-semibold text-slate-200">Use AI Credits</div>
            <div class="text-[10px] text-slate-400">Allow flex credit fallback above plan limits</div>
          </div>
          <button type="button" onclick="updateAntigravitySetting('useAiCredits', ${!us.useAiCredits})" class="px-3 py-1 rounded-full text-[11px] font-semibold border transition ${us.useAiCredits ? 'bg-emerald-600/20 border-emerald-500 text-emerald-300' : 'bg-slate-800 border-slate-700 text-slate-400'}">
            ${us.useAiCredits ? 'ON' : 'OFF'}
          </button>
        </div>

        <div class="pt-2 border-t border-slate-800/80 space-y-1.5">
          <div class="flex items-center justify-between">
            <span class="text-[11px] font-semibold text-slate-200">Global Permission Grants (${grants.length})</span>
            ${grants.length > 6 ? `<button type="button" onclick="toggleGlobalGrantsList()" class="text-[10px] text-sky-400 hover:text-sky-300">${showAllGrants ? 'Show Less' : 'Show All'}</button>` : ''}
          </div>
          ${grants.length === 0 ? `<div class="text-[10px] text-slate-500">No saved global rules.</div>` : `
          <div class="flex flex-wrap gap-1">
            ${shownGrants.map(g => `<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-900 border border-slate-800 text-[10px] font-mono text-slate-300 max-w-full">
              <span class="truncate max-w-[210px]">${escapeHtml(g)}</span>
              <button type="button" data-grant="${escapeHtml(g)}" onclick="removeGlobalGrant(this.dataset.grant)" class="text-slate-500 hover:text-rose-400 ml-0.5" title="Revoke rule">&times;</button>
            </span>`).join('')}
          </div>`}
        </div>
      </div>
    </section>`;
  }

  // 3. MCP SERVERS, PLUGINS, SKILLS & RULES
  if (showTools) {
    html += `<section class="space-y-2.5">
      <h4 class="text-[11px] font-bold uppercase tracking-wider text-emerald-400">MCP, Plugins, Skills &amp; Rules</h4>

      <div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800 space-y-2">
        <div class="text-[11px] font-semibold text-slate-200">MCP Servers (${mcpServers.length})</div>
        ${mcpServers.length === 0 ? `<div class="text-[10px] text-slate-500">No MCP servers configured.</div>` : mcpServers.map(s => {
          const isOk = String(s.status).includes('CONNECTED') || String(s.status).includes('READY') || s.status === 'CONFIGURED';
          const badge = isOk ? 'bg-emerald-950 text-emerald-300 border-emerald-800' : 'bg-amber-950 text-amber-300 border-amber-800';
          return `<div class="p-2 rounded-lg bg-slate-900/70 border border-slate-800/80 space-y-0.5">
            <div class="flex items-center justify-between gap-2">
              <span class="font-semibold text-slate-200 truncate">${escapeHtml(s.name)}</span>
              <span class="text-[9px] px-1.5 py-0.5 rounded border font-mono ${badge}">${escapeHtml(String(s.status).replace('MCP_SERVER_STATUS_', ''))}</span>
            </div>
            ${s.url ? `<div class="text-[10px] text-slate-400 truncate font-mono">${escapeHtml(s.url)}</div>` : ''}
            ${s.error ? `<div class="text-[10px] text-rose-400 truncate">${escapeHtml(s.error)}</div>` : ''}
          </div>`;
        }).join('')}
      </div>

      <div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800 space-y-2">
        <div class="text-[11px] font-semibold text-slate-200">Plugins (${plugins.length})</div>
        ${plugins.length === 0 ? `<div class="text-[10px] text-slate-500">No plugins installed.</div>` : plugins.map(p => `
          <div class="flex items-center justify-between gap-2 py-1">
            <div class="min-w-0">
              <div class="font-semibold text-slate-200 truncate">${escapeHtml(p.name)}</div>
              ${p.description ? `<div class="text-[10px] text-slate-400 truncate">${escapeHtml(p.description)}</div>` : ''}
            </div>
            <button type="button" data-plugin="${escapeHtml(p.name)}" data-next="${!p.enabled}" onclick="togglePluginSetting(this.dataset.plugin, this.dataset.next === 'true')" class="px-2.5 py-0.5 rounded-full text-[10px] font-semibold border flex-shrink-0 ${p.enabled ? 'bg-emerald-600/20 border-emerald-500 text-emerald-300' : 'bg-slate-800 border-slate-700 text-slate-400'}">
              ${p.enabled ? 'Enabled' : 'Disabled'}
            </button>
          </div>
        `).join('')}
      </div>

      <div class="grid grid-cols-2 gap-2">
        <div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800">
          <div class="text-[11px] font-semibold text-slate-200 mb-1">Skills (${skills.length})</div>
          <div class="text-[10px] text-slate-400 max-h-24 overflow-y-auto space-y-0.5">
            ${skills.slice(0, 15).map(sk => `<div class="truncate">&bull; ${escapeHtml(sk.name)}</div>`).join('')}
            ${skills.length > 15 ? `<div class="text-slate-500">+${skills.length - 15} more</div>` : ''}
          </div>
        </div>
        <div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800">
          <div class="text-[11px] font-semibold text-slate-200 mb-1">Rules (${rules.length})</div>
          <div class="text-[10px] text-slate-400 max-h-24 overflow-y-auto space-y-0.5">
            ${rules.length === 0 ? `<div class="text-slate-500">None</div>` : rules.map(rl => `<div class="truncate">&bull; ${escapeHtml(rl.title || rl.id)}</div>`).join('')}
          </div>
        </div>
      </div>
    </section>`;
  }

  // 4. MOBILE COMPANION & SYSTEM
  if (showSys) {
    const pushSupported = ('Notification' in window);
    const pushPerm = pushSupported ? Notification.permission : 'unsupported';
    html += `<section class="space-y-2.5">
      <h4 class="text-[11px] font-bold uppercase tracking-wider text-purple-400">Mobile Companion &amp; System</h4>
      <div class="p-3 rounded-xl bg-slate-950/80 border border-slate-800 space-y-2 text-[11px]">
        <div class="flex justify-between gap-2"><span class="text-slate-400">Antigravity Core</span><span class="font-mono text-slate-200">v${escapeHtml(mobile.lsVersion || '2.35.1')}</span></div>
        ${us.remoteControlHostname ? `<div class="flex justify-between gap-2"><span class="text-slate-400">Host Device</span><span class="font-mono text-slate-200 truncate max-w-[200px]">${escapeHtml(us.remoteControlHostname)}</span></div>` : ''}
        ${mobile.publicUrl ? `<div class="flex justify-between gap-2"><span class="text-slate-400">Permanent URL</span><span class="font-mono text-sky-300 truncate max-w-[200px]">${escapeHtml(mobile.publicUrl)}</span></div>` : ''}
        <div class="flex justify-between gap-2"><span class="text-slate-400">Features</span><span class="text-slate-200">${[acct.browserEnabled ? 'Browser' : '', acct.webSearchEnabled ? 'Web Search' : '', acct.knowledgeBaseEnabled ? 'Knowledge' : ''].filter(Boolean).join(', ') || 'Standard'}</span></div>
        <div class="pt-2 border-t border-slate-800/80 flex items-center justify-between">
          <div>
            <div class="font-semibold text-slate-200">Push Notifications</div>
            <div class="text-[10px] text-slate-400">Status: ${escapeHtml(pushPerm)} (${mobile.pushSubscriptionsCount || 0} device(s))</div>
          </div>
          <button type="button" onclick="enableMobilePushFromSettings()" class="px-2.5 py-1 bg-sky-600/20 hover:bg-sky-600/30 border border-sky-500/50 rounded-lg text-[10px] font-semibold text-sky-300 transition">
            ${pushPerm === 'granted' ? 'Re-Sync Push' : 'Enable Push'}
          </button>
        </div>
        <div class="pt-2 border-t border-slate-800/80">
          <button type="button" onclick="handleLogout()" class="w-full py-2 bg-rose-950/60 hover:bg-rose-900/60 border border-rose-800/70 rounded-lg text-rose-200 font-semibold transition">
            Lock Mobile Session
          </button>
        </div>
      </div>
    </section>`;
  }

  body.innerHTML = html;
}

async function updateAntigravitySetting(key, value) {
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ [key]: value })
    });
    const data = await res.json();
    if (!res.ok) {
      showToast(data.error || 'Failed to update setting', 'error');
      return;
    }
    currentSettingsData = data.settings;
    renderSettingsModal(currentSettingsData);
    if (key === 'permissionPreset') {
      await loadPermissionPreset();
    }
    showToast('Setting updated', 'info');
  } catch (e) {
    showToast('Network error updating setting', 'error');
  }
}

async function togglePluginSetting(name, enabled) {
  await updateAntigravitySetting('pluginToggle', { name, enabled });
}

async function removeGlobalGrant(rule) {
  if (!confirm(`Revoke permission rule?\n${rule}`)) return;
  await updateAntigravitySetting('removeGlobalGrant', rule);
}

function toggleGlobalGrantsList() {
  showAllGrants = !showAllGrants;
  if (currentSettingsData) renderSettingsModal(currentSettingsData);
}

async function enableMobilePushFromSettings() {
  if (!('Notification' in window)) {
    showToast('Notifications not supported in this browser.', 'warning');
    return;
  }
  const perm = await Notification.requestPermission();
  if (perm === 'granted') {
    await registerServiceWorker();
    await fetchSettings(true);
    showToast('Push notifications synced!', 'info');
  } else {
    showToast('Notification permission denied.', 'warning');
  }
}

// -----------------------------------------------------------------------------
// Voice Dictation + Audio Note Fallback (Works in iOS Safari & Home Screen PWA)
// -----------------------------------------------------------------------------
let isMicActive = false;
let speechRecognition = null;
let speechBaselinePrefix = '';
let ignoreNextSpeechResults = false;
let speechBrokenInWebview = false;
let mediaRecorder = null;
let mediaStream = null;
let audioChunks = [];
let isRecordingAudio = false;

const IS_IOS_DEVICE = /iPad|iPhone|iPod/.test(navigator.userAgent) ||
  (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const IS_STANDALONE_PWA = Boolean(window.navigator.standalone) ||
  window.matchMedia('(display-mode: standalone)').matches;

function setMicRecordingUI(active) {
  const btn = document.getElementById('micBtn');
  const wave = document.getElementById('micWave');
  if (btn) {
    if (active) {
      btn.classList.remove('text-slate-400', 'hover:text-white');
      btn.classList.add('bg-rose-950/80', 'text-rose-400', 'border', 'border-rose-500/50');
    } else {
      btn.classList.remove('bg-rose-950/80', 'text-rose-400', 'border', 'border-rose-500/50');
      btn.classList.add('text-slate-400', 'hover:text-white');
    }
  }
  if (wave) {
    wave.classList.toggle('hidden', !active);
  }
}

function resetMicUI() {
  setMicRecordingUI(false);
}

function initSpeechRecognition() {
  // Apple blocks Web Speech inside standalone iOS Home Screen PWAs
  if (IS_IOS_DEVICE && IS_STANDALONE_PWA) {
    speechRecognition = null;
    return;
  }
  if (!('webkitSpeechRecognition' in window || 'SpeechRecognition' in window)) return;
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  speechRecognition = new SR();
  // iOS Safari drops / hangs when continuous = true
  speechRecognition.continuous = !IS_IOS_DEVICE;
  speechRecognition.interimResults = true;
  speechRecognition.lang = navigator.language || 'en-US';

  speechRecognition.onstart = () => {
    isMicActive = true;
    ignoreNextSpeechResults = false;
    const input = document.getElementById('promptInput');
    speechBaselinePrefix = (input && input.value) ? input.value.trim() : '';
    setMicRecordingUI(true);
  };

  speechRecognition.onresult = (e) => {
    if (ignoreNextSpeechResults) return;
    let interim = '';
    let finalChunk = '';
    for (let i = e.resultIndex; i < e.results.length; ++i) {
      if (e.results[i].isFinal) {
        finalChunk += e.results[i][0].transcript + ' ';
      } else {
        interim += e.results[i][0].transcript;
      }
    }
    if (finalChunk) {
      speechBaselinePrefix = (speechBaselinePrefix ? speechBaselinePrefix + ' ' : '') + finalChunk.trim();
    }
    const fullSpoken = (speechBaselinePrefix + (interim ? ' ' + interim : '')).trim();
    const input = document.getElementById('promptInput');
    if (input && !ignoreNextSpeechResults && fullSpoken) {
      input.value = fullSpoken;
      autoExpandTextarea(input);
    }
  };

  speechRecognition.onerror = (e) => {
    const err = e && e.error ? e.error : 'unknown';
    if (err === 'no-speech') return;
    isMicActive = false;
    resetMicUI();
    if (err === 'service-not-allowed' || err === 'language-not-supported' || err === 'audio-capture') {
      speechBrokenInWebview = true;
      showToast('Live dictation blocked by browser — switching to voice note recording...', 'info');
      startAudioNoteRecording();
    } else if (err === 'not-allowed') {
      showToast('Microphone permission denied. Allow Microphone access in Safari/iOS Settings.', 'warning');
    } else if (err !== 'aborted') {
      showToast(`Voice error (${err}). Use your keyboard mic or tap mic again for voice note.`, 'warning');
    }
  };

  speechRecognition.onend = () => {
    const input = document.getElementById('promptInput');
    if (input && input.value) {
      speechBaselinePrefix = input.value.trim();
    }
    if (isMicActive && !ignoreNextSpeechResults) {
      try {
        speechRecognition.start();
        return;
      } catch (e) {}
    }
    isMicActive = false;
    resetMicUI();
  };
}

async function startAudioNoteRecording() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === 'undefined') {
    showVoiceHelpToast();
    return;
  }
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mimeCandidates = ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm'];
    const chosenMime = mimeCandidates.find(m => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(m)) || '';
    mediaRecorder = chosenMime ? new MediaRecorder(mediaStream, { mimeType: chosenMime }) : new MediaRecorder(mediaStream);
    audioChunks = [];
    isRecordingAudio = true;
    setMicRecordingUI(true);
    showToast('🎙️ Recording voice message... tap mic again to send', 'info');

    mediaRecorder.ondataavailable = (ev) => {
      if (ev.data && ev.data.size > 0) audioChunks.push(ev.data);
    };

    mediaRecorder.onstop = async () => {
      const mimeType = (mediaRecorder && mediaRecorder.mimeType) || chosenMime || 'audio/mp4';
      const ext = mimeType.includes('webm') ? 'webm' : 'm4a';
      const blob = new Blob(audioChunks, { type: mimeType });
      audioChunks = [];
      isRecordingAudio = false;
      resetMicUI();
      if (mediaStream) {
        mediaStream.getTracks().forEach(t => t.stop());
        mediaStream = null;
      }
      if (!blob.size || !currentCid) return;

      const input = document.getElementById('promptInput');
      const typedText = input ? input.value.trim() : '';
      const fd = new FormData();
      fd.append('cid', currentCid);
      fd.append('text', typedText || 'Please listen to my attached voice message and respond.');
      if (currentModel) fd.append('model', currentModel);
      fd.append('file', blob, `voice_note.${ext}`);

      showToast('Sending voice message...', 'info');
      try {
        const res = await fetch('/api/send_message', { method: 'POST', body: fd });
        if (res.ok) {
          if (input) {
            input.value = '';
            input.style.height = 'auto';
          }
          isSessionWorking = true;
          setTimeout(() => fetchMessages(true), 300);
          showToast('Voice message sent!', 'info');
        } else {
          showToast('Failed to send voice message.', 'error');
        }
      } catch (err) {
        showToast('Network error sending voice message.', 'error');
      }
    };

    mediaRecorder.start();
  } catch (err) {
    isRecordingAudio = false;
    resetMicUI();
    showVoiceHelpToast();
  }
}

function stopAudioNoteRecording() {
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    try { mediaRecorder.stop(); } catch (e) {}
  } else {
    isRecordingAudio = false;
    resetMicUI();
  }
}

function showVoiceHelpToast() {
  const input = document.getElementById('promptInput');
  if (input) input.focus();
  showToast('Allow Microphone permission or use the mic key on your phone keyboard.', 'warning');
}

function toggleSpeech() {
  if (isRecordingAudio) {
    stopAudioNoteRecording();
    return;
  }
  if (!speechRecognition && !speechBrokenInWebview) {
    initSpeechRecognition();
  }
  if (!speechRecognition || speechBrokenInWebview) {
    startAudioNoteRecording();
    return;
  }
  if (isMicActive) {
    isMicActive = false;
    try { speechRecognition.stop(); } catch (e) {}
    resetMicUI();
  } else {
    try {
      ignoreNextSpeechResults = false;
      const input = document.getElementById('promptInput');
      speechBaselinePrefix = (input && input.value) ? input.value.trim() : '';
      speechRecognition.start();
    } catch (e) {
      speechBrokenInWebview = true;
      startAudioNoteRecording();
    }
  }
}

function abortSpeechBeforeSend() {
  ignoreNextSpeechResults = true;
  speechBaselinePrefix = '';
  if (isRecordingAudio) {
    if (mediaRecorder && mediaRecorder.state !== 'inactive') {
      mediaRecorder.onstop = null;
      try { mediaRecorder.stop(); } catch (e) {}
    }
    if (mediaStream) {
      mediaStream.getTracks().forEach(t => t.stop());
      mediaStream = null;
    }
    isRecordingAudio = false;
    resetMicUI();
  }
  if (speechRecognition) {
    isMicActive = false;
    try { speechRecognition.abort(); } catch (e) {}
    resetMicUI();
  }
}

// Initialize speech engine once DOM is ready
document.addEventListener('DOMContentLoaded', () => {
  initSpeechRecognition();
});

// -----------------------------------------------------------------------------
// Lightbox & Toasts
// -----------------------------------------------------------------------------
function openLightbox(src) {
  const modal = document.getElementById('lightboxModal');
  const img = document.getElementById('lightboxImg');
  if (modal && img) {
    img.src = src;
    modal.classList.remove('hidden');
    modal.classList.add('open');
  }
}

function closeLightbox() {
  const modal = document.getElementById('lightboxModal');
  if (modal) {
    modal.classList.remove('open');
    modal.classList.add('hidden');
  }
}

function showToast(message, type = 'info') {
  const box = document.getElementById('toastBox');
  if (!box) return;
  const toast = document.createElement('div');
  toast.className = 'toast-item';

  let borderStyle = 'border-slate-700';
  if (type === 'warning') borderStyle = 'border-amber-500/80 text-amber-200';
  if (type === 'error') borderStyle = 'border-red-500/80 text-red-200';
  toast.classList.add(...borderStyle.split(' '));

  toast.innerHTML = `
    <span class="pr-2">${escapeHtml(message)}</span>
    <button type="button" onclick="this.parentElement.remove()" class="text-slate-400 hover:text-white">&times;</button>
  `;
  box.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = '0';
    setTimeout(() => toast.remove(), 250);
  }, 3500);
}

async function handleLogout() {
  try {
    await fetch('/api/logout', { method: 'POST' });
    window.location.href = '/login';
  } catch (e) {
    window.location.href = '/login';
  }
}

// -----------------------------------------------------------------------------
// Service Worker & Web Push
// -----------------------------------------------------------------------------
async function registerServiceWorker() {
  if ('serviceWorker' in navigator && 'PushManager' in window) {
    try {
      const reg = await navigator.serviceWorker.register('/sw.js');
      // Request push subscription if vapid public key is available
      const vapidRes = await fetch('/api/vapid_public_key');
      if (vapidRes.ok) {
        const { publicKey } = await vapidRes.json();
        if (publicKey && Notification.permission === 'granted') {
          const sub = await reg.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: urlB64ToUint8Array(publicKey)
          });
          await fetch('/api/save_subscription', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(sub)
          });
        }
      }
    } catch (e) {
      console.warn('SW registration:', e);
    }
  }
}

function urlB64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - base64String.length % 4) % 4);
  const base64 = (base64String + padding).replace(/\-/g, '+').replace(/_/g, '/');
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

// -----------------------------------------------------------------------------
// Utilities
// -----------------------------------------------------------------------------
function scrollToBottom() {
  const el = document.getElementById('chatScrollArea');
  el.scrollTop = el.scrollHeight;
}

function escapeHtml(text) {
  if (!text) return '';
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
