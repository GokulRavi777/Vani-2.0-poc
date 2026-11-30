"""
Standalone Monaco Editor Workspace HTML UI served by the Coding Platform Service.
Can be opened directly in a browser or embedded inside VANI via an <iframe>.
"""


def render_workspace_html(challenge_token: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>VANI Coding Platform — Secure Workspace</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/monaco-editor/0.52.2/min/vs/loader.min.js"></script>
</head>
<body class="bg-slate-950 text-slate-100 h-screen flex flex-col overflow-hidden select-none">
  <!-- Top Bar -->
  <header class="px-4 py-2.5 bg-slate-900 border-b border-slate-800 flex items-center justify-between gap-3 flex-shrink-0">
    <div class="flex items-center gap-2.5 min-w-0">
      <select id="langSelect" class="px-2.5 py-1 rounded bg-indigo-600/20 border border-indigo-500/40 text-indigo-200 text-xs font-semibold uppercase focus:outline-none cursor-pointer flex-shrink-0">
        <option value="python" class="bg-slate-900 text-slate-100">Python</option>
        <option value="javascript" class="bg-slate-900 text-slate-100">JavaScript</option>
        <option value="java" class="bg-slate-900 text-slate-100">Java</option>
        <option value="cpp" class="bg-slate-900 text-slate-100">C++</option>
        <option value="c" class="bg-slate-900 text-slate-100">C</option>
      </select>
      <h1 class="text-sm font-bold text-white truncate" id="problemTitle">Loading challenge...</h1>
      <span class="px-2 py-0.5 rounded bg-slate-800 text-slate-300 text-[11px] flex-shrink-0" id="limitsBadge">5s | 128MB</span>
    </div>
    <div class="flex items-center gap-2 flex-shrink-0">
      <span id="timerBadge" class="px-2.5 py-1 rounded-lg bg-slate-800 border border-slate-700 font-mono text-xs font-semibold text-slate-200">05:00</span>
      <span class="px-2.5 py-1 rounded-lg bg-emerald-950 border border-emerald-700/60 text-emerald-300 text-xs font-medium">Secured Sandbox</span>
    </div>
  </header>

  <!-- Security Banner -->
  <div id="securityBanner" class="hidden px-4 py-1.5 bg-amber-950/80 border-b border-amber-700/60 text-amber-200 text-xs flex-shrink-0"></div>

  <!-- Main Workspace (Problem Statement + Full-Width Monaco + Pinned Action Bar) -->
  <div class="flex-1 min-h-0 flex flex-col overflow-hidden">
    <!-- Top: Scrollable Problem & Sample Cases -->
    <aside class="max-h-[34%] min-h-[110px] border-b border-slate-800 bg-slate-900/50 p-4 overflow-y-auto space-y-3 flex-shrink-0">
      <div>
        <h2 class="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1">Problem Statement</h2>
        <p id="problemStatement" class="text-xs text-slate-200 leading-relaxed whitespace-pre-wrap"></p>
      </div>
      <div>
        <h2 class="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">Sample Test Cases</h2>
        <div id="sampleCases" class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs"></div>
      </div>
    </aside>

    <!-- Bottom: Monaco Editor + Output + Pinned Run/Submit -->
    <main class="flex-1 min-h-0 flex flex-col overflow-hidden">
      <div id="editorContainer" class="flex-1 min-h-[160px]"></div>

      <!-- Output Console -->
      <div id="outputPanel" class="hidden border-t border-slate-800 bg-slate-900 p-3 max-h-36 overflow-y-auto text-xs space-y-2 flex-shrink-0">
        <div class="flex items-center justify-between">
          <span class="font-semibold text-slate-200" id="outputHeader">Sandbox Output</span>
          <span class="font-mono font-semibold" id="outputSummary"></span>
        </div>
        <div id="outputDetails" class="space-y-1.5"></div>
      </div>

      <!-- Pinned Action Footer -->
      <footer class="px-4 py-2.5 bg-slate-900 border-t border-slate-800 flex items-center justify-between flex-shrink-0">
        <span class="text-[11px] text-slate-400">Proctoring events: <span id="proctorCount">0</span></span>
        <div class="flex items-center gap-2.5">
          <button id="runBtn" class="px-4 py-2 rounded-lg border border-slate-700 hover:bg-slate-800 text-slate-200 text-xs font-semibold cursor-pointer">
            Run Sample Tests
          </button>
          <button id="submitBtn" class="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold cursor-pointer">
            Submit Solution
          </button>
        </div>
      </footer>
    </main>
  </div>

  <script>
    const TOKEN = {repr(challenge_token)};
    let editorInstance = null;
    let monacoRef = null;
    let proctoringEvents = [];
    let secondsRemaining = 300;
    let currentLanguage = 'python';
    let starterCodes = {{}};
    let codeByLang = {{}};

    function logProctor(type, msg) {{
      proctoringEvents.push({{ type, timestamp: new Date().toISOString() }});
      document.getElementById('proctorCount').textContent = String(proctoringEvents.length);
      if (msg) {{
        const banner = document.getElementById('securityBanner');
        banner.textContent = msg;
        banner.classList.remove('hidden');
      }}
    }}

    document.addEventListener('contextmenu', (e) => {{
      e.preventDefault();
      logProctor('blocked_right_click', 'Right-click is disabled in the secure coding workspace.');
    }});
    document.addEventListener('visibilitychange', () => {{
      if (document.hidden) logProctor('tab_hidden', 'Tab switch detected and logged for proctoring.');
    }});
    window.addEventListener('blur', () => logProctor('window_blur', 'Window focus loss detected and logged for proctoring.'));

    function updateTimerUI() {{
      const m = Math.floor(secondsRemaining / 60);
      const s = secondsRemaining % 60;
      const badge = document.getElementById('timerBadge');
      badge.textContent = `${{String(m).padStart(2, '0')}}:${{String(s).padStart(2, '0')}}`;
      if (secondsRemaining <= 60) {{
        badge.className = 'px-3 py-1 rounded-lg bg-red-950 border border-red-700 font-mono text-xs font-semibold text-red-300';
      }}
    }}

    setInterval(() => {{
      if (secondsRemaining > 0) {{
        secondsRemaining -= 1;
        updateTimerUI();
      }}
    }}, 1000);

    function renderOutput(data) {{
      const panel = document.getElementById('outputPanel');
      const header = document.getElementById('outputHeader');
      const summary = document.getElementById('outputSummary');
      const details = document.getElementById('outputDetails');
      panel.classList.remove('hidden');
      header.textContent = `Sandbox Output (${{data.sandbox_mode || 'sandbox'}})`;
      details.innerHTML = '';

      if (typeof data.passed === 'number') {{
        summary.textContent = `${{data.passed}}/${{data.total}} Passed (${{data.runtime_ms}}ms)`;
        summary.className = data.all_passed ? 'font-mono font-semibold text-emerald-400' : 'font-mono font-semibold text-amber-400';
      }} else {{
        summary.textContent = '';
      }}

      if (data.error) {{
        const err = document.createElement('div');
        err.className = 'p-2 rounded bg-red-950/70 border border-red-800 text-red-300 font-mono';
        err.textContent = data.error;
        details.appendChild(err);
      }}

      (data.results || []).forEach((r) => {{
        const row = document.createElement('div');
        row.className = r.passed
          ? 'p-2 rounded bg-emerald-950/60 border border-emerald-800 text-emerald-300'
          : 'p-2 rounded bg-red-950/60 border border-red-800 text-red-300';
        row.textContent = `Test ${{r.case}}: ${{r.passed ? 'Passed' : (r.error || `Got ${{r.output}}, expected ${{r.expected}}`)}}`;
        details.appendChild(row);
      }});
    }}

    async function initWorkspace() {{
      const res = await fetch(`/api/workspace/${{TOKEN}}`);
      if (!res.ok) {{
        document.getElementById('problemTitle').textContent = 'Challenge unavailable or expired';
        return;
      }}
      const data = await res.json();
      document.getElementById('problemTitle').textContent = data.title;
      currentLanguage = (data.language || 'python').toLowerCase();
      starterCodes = data.starter_codes || {{ [currentLanguage]: data.starter_code || '' }};
      codeByLang[currentLanguage] = starterCodes[currentLanguage] || data.starter_code || '';
      const langSelect = document.getElementById('langSelect');
      if (langSelect) {{
        langSelect.value = currentLanguage;
      }}
      document.getElementById('limitsBadge').textContent = `${{data.time_limit_seconds}}s | ${{data.memory_limit_mb}}MB`;
      document.getElementById('problemStatement').textContent = data.problem_statement;
      secondsRemaining = Math.max(0, Math.floor(data.seconds_remaining || 300));
      updateTimerUI();

      const casesEl = document.getElementById('sampleCases');
      (data.sample_tests || []).forEach((tc, i) => {{
        const card = document.createElement('div');
        card.className = 'p-3 rounded-lg bg-slate-950 border border-slate-800 font-mono space-y-1';
        card.innerHTML = `<div class="text-slate-400">Sample #${{i + 1}}${{tc.description ? ' — ' + tc.description : ''}}</div>
          <div class="text-slate-200">Input: ${{JSON.stringify(tc.args)}}</div>
          <div class="text-emerald-300">Expected: ${{JSON.stringify(tc.expected)}}</div>`;
        casesEl.appendChild(card);
      }});

      require.config({{ paths: {{ vs: 'https://cdnjs.cloudflare.com/ajax/libs/monaco-editor/0.52.2/min/vs' }} }});
      require(['vs/editor/editor.main'], () => {{
        monacoRef = monaco;
        editorInstance = monaco.editor.create(document.getElementById('editorContainer'), {{
          value: codeByLang[currentLanguage] || '',
          language: currentLanguage,
          theme: 'vs-dark',
          fontSize: 13,
          tabSize: 4,
          insertSpaces: true,
          automaticLayout: true,
          minimap: {{ enabled: false }},
          contextmenu: false,
          scrollBeyondLastLine: false,
        }});
        editorInstance.onKeyDown((e) => {{
          const isMod = e.ctrlKey || e.metaKey;
          if (isMod && [monaco.KeyCode.KeyV, monaco.KeyCode.KeyC, monaco.KeyCode.KeyX].includes(e.keyCode)) {{
            e.preventDefault();
            e.stopPropagation();
            logProctor('blocked_clipboard', 'Copy/Paste/Cut is disabled in the secure coding workspace.');
          }}
        }});
        let codeSyncTimer = null;
        editorInstance.onDidChangeModelContent(() => {{
          if (codeSyncTimer) clearTimeout(codeSyncTimer);
          codeSyncTimer = setTimeout(() => {{
            if (window.parent && window.parent !== window) {{
              window.parent.postMessage({{
                type: 'coding_run_update',
                challenge_token: TOKEN,
                code: editorInstance.getValue(),
                language: currentLanguage,
                run_result: {{}},
              }}, '*');
            }}
          }}, 1000);
        }});
      }});
    }}

    document.getElementById('langSelect').addEventListener('change', (e) => {{
      const nextLang = e.target.value;
      if (!editorInstance || !monacoRef) return;
      codeByLang[currentLanguage] = editorInstance.getValue();
      currentLanguage = nextLang;
      const model = editorInstance.getModel();
      if (model) {{
        monacoRef.editor.setModelLanguage(model, nextLang);
      }}
      editorInstance.setValue(codeByLang[nextLang] ?? starterCodes[nextLang] ?? '');
    }});

    document.getElementById('runBtn').addEventListener('click', async () => {{
      if (!editorInstance) return;
      const btn = document.getElementById('runBtn');
      btn.disabled = true;
      btn.textContent = 'Running...';
      try {{
        const codeVal = editorInstance.getValue();
        const res = await fetch(`/api/workspace/${{TOKEN}}/run`, {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ code: codeVal, language: currentLanguage }}),
        }});
        const runData = await res.json();
        renderOutput(runData);
        if (window.parent && window.parent !== window) {{
          window.parent.postMessage({{
            type: 'coding_run_update',
            challenge_token: TOKEN,
            code: codeVal,
            language: currentLanguage,
            run_result: runData,
          }}, '*');
        }}
      }} finally {{
        btn.disabled = false;
        btn.textContent = 'Run Sample Tests';
      }}
    }});

    document.getElementById('submitBtn').addEventListener('click', async () => {{
      if (!editorInstance) return;
      const btn = document.getElementById('submitBtn');
      btn.disabled = true;
      btn.textContent = 'Submitting...';
      try {{
        const res = await fetch(`/api/workspace/${{TOKEN}}/submit`, {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ code: editorInstance.getValue(), language: currentLanguage, proctoring_events: proctoringEvents }}),
        }});
        const result = await res.json();
        renderOutput(result.sandbox_result || result);
        const msgPayload = {{ type: 'coding_submitted', challenge_token: TOKEN, result }};
        if (window.parent && window.parent !== window) {{
          window.parent.postMessage(msgPayload, '*');
        }} else if (window.opener) {{
          window.opener.postMessage(msgPayload, '*');
        }}
        const banner = document.getElementById('securityBanner');
        banner.textContent = 'Solution submitted! Returning to VANI conversation...';
        banner.className = 'px-5 py-2 bg-emerald-950/90 border-b border-emerald-700/60 text-emerald-200 text-xs font-medium';
        const returnUrl = new URLSearchParams(window.location.search).get('return_url');
        if (returnUrl && (!window.parent || window.parent === window)) {{
          setTimeout(() => {{ window.location.href = returnUrl; }}, 800);
        }}
      }} finally {{
        btn.disabled = false;
        btn.textContent = 'Submit Solution';
      }}
    }});

    initWorkspace();
  </script>
</body>
</html>
"""
