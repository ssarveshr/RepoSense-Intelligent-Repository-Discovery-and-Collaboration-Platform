import React, { useEffect, useMemo, useRef, useState } from 'react';
import { fetchFromApi } from '../config/apiBase.js';

function buildFileTree(files) {
  const root = { name: '', path: '', type: 'dir', children: {} };
  for (const file of files) {
    const parts = file.path.split('/');
    let node = root;
    parts.forEach((part, idx) => {
      const isLast = idx === parts.length - 1;
      const curPath = parts.slice(0, idx + 1).join('/');
      if (!node.children[part]) {
        node.children[part] = isLast
          ? { name: part, path: file.path, type: 'file', language: file.language, size: file.size }
          : { name: part, path: curPath, type: 'dir', children: {} };
      }
      node = node.children[part];
    });
  }

  function toSortedArray(dirNode) {
    return Object.values(dirNode.children)
      .sort((a, b) => {
        if (a.type !== b.type) return a.type === 'dir' ? -1 : 1;
        return a.name.localeCompare(b.name);
      })
      .map((child) => (child.type === 'dir' ? { ...child, items: toSortedArray(child) } : child));
  }

  return toSortedArray(root);
}

function getLangDot(lang) {
  switch (lang) {
    case 'python': return 'bg-sky-400';
    case 'javascript': return 'bg-amber-400';
    case 'typescript': return 'bg-[#8a929d]';
    case 'json': return 'bg-lime-400';
    case 'html': return 'bg-orange-400';
    case 'css': return 'bg-pink-400';
    case 'markdown': return 'bg-slate-400';
    default: return 'bg-zinc-500';
  }
}

function FileTreeNode({ node, depth, expandedDirs, onToggleDir, activePath, onSelectFile, bugCountsByFile }) {
  if (node.type === 'dir') {
    const isExpanded = expandedDirs.has(node.path);
    return (
      <div>
        <button
          type="button"
          onClick={() => onToggleDir(node.path)}
          style={{ paddingLeft: `${depth * 12 + 8}px` }}
          className="w-full flex items-center gap-1.5 py-1 pr-2 text-left text-[13px] text-zinc-300 hover:bg-[#34373c]/80 rounded transition-colors"
        >
          <span className="text-[13px] text-zinc-500 w-3 shrink-0">{isExpanded ? '▾' : '▸'}</span>
          <svg className="w-3.5 h-3.5 text-zinc-400 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.8} d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z" />
          </svg>
          <span className="truncate font-medium">{node.name}</span>
        </button>
        {isExpanded && node.items.map((child) => (
          <FileTreeNode
            key={child.path}
            node={child}
            depth={depth + 1}
            expandedDirs={expandedDirs}
            onToggleDir={onToggleDir}
            activePath={activePath}
            onSelectFile={onSelectFile}
            bugCountsByFile={bugCountsByFile}
          />
        ))}
      </div>
    );
  }

  const bugCount = bugCountsByFile[node.path] || 0;
  const isActive = activePath === node.path;

  return (
    <button
      type="button"
      onClick={() => onSelectFile(node.path)}
      style={{ paddingLeft: `${depth * 12 + 22}px` }}
      className={`w-full flex items-center justify-between gap-2 py-1 pr-2 text-left text-[13px] rounded transition-colors ${
        isActive
          ? 'bg-[#454b53] text-[#ffffff] border-l-2 border-[#647f99]'
          : 'text-zinc-400 hover:bg-[#34373c]/70 hover:text-zinc-200'
      }`}
    >
      <span className="flex items-center gap-1.5 min-w-0">
        <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${getLangDot(node.language)}`} />
        <span className="truncate font-mono text-[13px]">{node.name}</span>
      </span>
      {bugCount > 0 && (
        <span className="px-1.5 py-0.2 rounded-full bg-[#493b3d] text-[#d1b4b6] text-[13px] font-bold shrink-0">
          {bugCount}
        </span>
      )}
    </button>
  );
}

const SCRATCH_ID = '__scratch__';

export default function AICodeAgent({ initialCode = '', initialLanguage = 'python', initialRepoUrl = '' }) {
  // Repo Explorer State
  const [repoUrl, setRepoUrl] = useState(initialRepoUrl);
  const [repoMeta, setRepoMeta] = useState(null);
  const [repoFiles, setRepoFiles] = useState([]);
  const [fileFilter, setFileFilter] = useState('');
  const [expandedDirs, setExpandedDirs] = useState(new Set(['src', 'backend', 'frontend', 'app', 'lib']));
  const [loadingTree, setLoadingTree] = useState(false);
  const [loadingFile, setLoadingFile] = useState('');
  const [explorerError, setExplorerError] = useState('');
  const [isCloningRepo, setIsCloningRepo] = useState(false);
  const [wsSearchQuery, setWsSearchQuery] = useState('');
  const [wsSearchMatches, setWsSearchMatches] = useState([]);
  const [isSearchingWs, setIsSearchingWs] = useState(false);

  // Open Editor Tabs
  const [tabs, setTabs] = useState([
    {
      id: SCRATCH_ID,
      name: initialLanguage === 'javascript' ? 'scratch.js' : 'scratch.py',
      path: SCRATCH_ID,
      language: initialLanguage,
      content: initialCode,
      fromRepo: false,
    },
  ]);
  const [activeTabId, setActiveTabId] = useState(SCRATCH_ID);
  const [highlightLine, setHighlightLine] = useState(null);

  // Bottom Panel State
  const [bottomTab, setBottomTab] = useState('problems'); // 'problems' | 'terminal'
  const [bottomOpen, setBottomOpen] = useState(true);
  const [explorerWidth, setExplorerWidth] = useState(260);
  const [agentWidth, setAgentWidth] = useState(350);
  const [bottomHeight, setBottomHeight] = useState(230);
  const resizeTargetRef = useRef(null);
  const [problemFilter, setProblemFilter] = useState('ALL');
  const [problemScope, setProblemScope] = useState('all'); // 'all' | 'file'

  // Audit & Execution State
  const [isScanningRepo, setIsScanningRepo] = useState(false);
  const [isAuditingFile, setIsAuditingFile] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [isModifying, setIsModifying] = useState(false);
  const [runResult, setRunResult] = useState(null);
  const [repoAuditResult, setRepoAuditResult] = useState(null);
  const [fileAuditResult, setFileAuditResult] = useState(null);
  const [aiResult, setAiResult] = useState(null);
  const [lastEngine, setLastEngine] = useState('');

  // Right Agent Panel State
  const [prompt, setPrompt] = useState('');
  const [agentMessages, setAgentMessages] = useState([]);

  // Interactive Terminal State
  const [sessionId, setSessionId] = useState('default');
  const [terminalCwd, setTerminalCwd] = useState('');
  const [terminalInput, setTerminalInput] = useState('');
  const [terminalHistory, setTerminalHistory] = useState([]); // { id, command, cwd, stdout, stderr, exit_code, duration_ms, kind }
  const [cmdHistory, setCmdHistory] = useState([]);
  const [cmdHistoryIdx, setCmdHistoryIdx] = useState(-1);
  const [isRunningCmd, setIsRunningCmd] = useState(false);
  const [syncStatus, setSyncStatus] = useState('');

  const textareaRef = useRef(null);
  const gutterRef = useRef(null);
  const terminalEndRef = useRef(null);
  const terminalInputRef = useRef(null);
  const scanInFlight = useRef(false);
  const runInFlight = useRef(false);

  // Resizable IDE panes. Dragging is constrained so the editor and AI panel
  // remain usable at common laptop and desktop viewport sizes.
  useEffect(() => {
    const onPointerMove = (event) => {
      const target = resizeTargetRef.current;
      if (!target) return;
      if (target === 'explorer') {
        setExplorerWidth(Math.max(190, Math.min(420, event.clientX - 52)));
      } else if (target === 'agent') {
        setAgentWidth(Math.max(280, Math.min(480, window.innerWidth - event.clientX)));
      } else if (target === 'bottom') {
        const shell = document.querySelector('[data-ide-main]');
        if (!shell) return;
        const bounds = shell.getBoundingClientRect();
        setBottomHeight(Math.max(120, Math.min(bounds.height - 230, bounds.bottom - event.clientY)));
      }
    };
    const onPointerUp = () => {
      resizeTargetRef.current = null;
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
    };
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerUp);
    return () => {
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
    };
  }, []);

  const beginPaneResize = (target) => (event) => {
    event.preventDefault();
    resizeTargetRef.current = target;
    document.body.style.cursor = target === 'bottom' ? 'row-resize' : 'col-resize';
    document.body.style.userSelect = 'none';
  };

  const activeTab = useMemo(
    () => tabs.find((t) => t.id === activeTabId) || tabs[0],
    [tabs, activeTabId],
  );
  const code = activeTab?.content ?? '';
  const language = activeTab?.language ?? 'python';
  const runnableLang = language === 'typescript' ? 'javascript' : language;

  const lineCount = useMemo(() => (code ? code.split('\n').length : 1), [code]);
  const linesArray = useMemo(() => Array.from({ length: Math.max(lineCount, 1) }, (_, i) => i + 1), [lineCount]);

  // Combined problems from repo audit + current file audit
  const allProblems = useMemo(() => {
    const map = new Map();
    for (const b of repoAuditResult?.bugs || []) {
      map.set(`${b.file}:${b.line_number}:${b.title}`, b);
    }
    for (const b of fileAuditResult?.bugs || []) {
      map.set(`${b.file}:${b.line_number}:${b.title}`, b);
    }
    return Array.from(map.values());
  }, [repoAuditResult, fileAuditResult]);

  const bugCountsByFile = useMemo(() => {
    const counts = {};
    for (const b of allProblems) {
      if (b.file) counts[b.file] = (counts[b.file] || 0) + 1;
    }
    return counts;
  }, [allProblems]);

  const filteredProblems = useMemo(() => {
    return allProblems.filter((b) => {
      if (problemScope === 'file' && activeTab?.fromRepo && b.file !== activeTab.path) return false;
      if (problemScope === 'file' && !activeTab?.fromRepo && b.file !== activeTab?.name) return false;
      if (problemFilter === 'ALL') return true;
      if (problemFilter === 'SYNTAX') return b.category === 'Syntax Error';
      if (problemFilter === 'LOGIC') return b.category === 'Logic Bug';
      if (problemFilter === 'SECURITY') return b.category === 'Security Vulnerability';
      if (problemFilter === 'HIGH') return b.severity === 'HIGH';
      return true;
    });
  }, [allProblems, problemFilter, problemScope, activeTab]);

  const filteredTreeFiles = useMemo(() => {
    if (!fileFilter.trim()) return repoFiles;
    const q = fileFilter.toLowerCase();
    return repoFiles.filter((f) => f.path.toLowerCase().includes(q));
  }, [repoFiles, fileFilter]);

  const treeNodes = useMemo(() => buildFileTree(filteredTreeFiles), [filteredTreeFiles]);

  const pushMessage = (role, text, extra = {}) => {
    setAgentMessages((prev) => [...prev, { id: Date.now() + Math.random(), role, text, ...extra }]);
  };

  // Auto-load repo when navigated with a new initialRepoUrl (including while tab is kept alive)
  const lastInitialRepoRef = useRef('');
  useEffect(() => {
    const trimmed = initialRepoUrl?.trim();
    if (trimmed && trimmed !== lastInitialRepoRef.current) {
      lastInitialRepoRef.current = trimmed;
      setRepoUrl(trimmed);
      loadRepo(trimmed);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialRepoUrl]);

  useEffect(() => {
    if (bottomTab === 'terminal' && bottomOpen) {
      terminalEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [terminalHistory, bottomTab, bottomOpen]);

  const activeFilePath = activeTab?.fromRepo ? activeTab.path : activeTab?.name || 'scratch.py';

  const syncFileToWorkspace = async (path = activeFilePath, content = code, sid = sessionId) => {
    try {
      const res = await fetchFromApi('/api/agent/workspace/write', {
        method: 'POST',
        body: JSON.stringify({ session_id: sid, path, content }),
      });
      if (!res.ok) return null;
      const data = await res.json();
      if (data.status === 'success') {
        if (!terminalCwd && data.workspace) setTerminalCwd(data.workspace);
        setSyncStatus(`Synced ${path.split('/').pop()}`);
        setTimeout(() => setSyncStatus(''), 2000);
        return data;
      }
    } catch {
      // silent best-effort sync
    }
    return null;
  };

  const execTerminalCommand = async (rawCmd = terminalInput) => {
    const cmd = rawCmd.trim();
    if (!cmd) return;
    setTerminalInput('');
    setCmdHistory((prev) => [cmd, ...prev.filter((c) => c !== cmd)].slice(0, 50));
    setCmdHistoryIdx(-1);

    if (cmd.toLowerCase() === 'clear' || cmd.toLowerCase() === 'cls') {
      setTerminalHistory([]);
      return;
    }

    setBottomOpen(true);
    setBottomTab('terminal');
    setIsRunningCmd(true);
    try {
      const res = await fetchFromApi('/api/agent/terminal/exec', {
        method: 'POST',
        body: JSON.stringify({
          session_id: sessionId,
          command: cmd,
          cwd: terminalCwd || undefined,
        }),
      });
      const data = await res.json();
      if (data.cwd) setTerminalCwd(data.cwd);
      setTerminalHistory((prev) => [
        ...prev,
        {
          id: Date.now() + Math.random(),
          command: cmd,
          cwd: terminalCwd || data.cwd || '',
          stdout: data.stdout || '',
          stderr: data.stderr || '',
          exit_code: data.exit_code ?? -1,
          duration_ms: data.duration_ms ?? 0,
        },
      ]);
    } catch (err) {
      setTerminalHistory((prev) => [
        ...prev,
        {
          id: Date.now() + Math.random(),
          command: cmd,
          cwd: terminalCwd,
          stdout: '',
          stderr: `Terminal error: ${err.message}`,
          exit_code: -1,
          duration_ms: 0,
        },
      ]);
    } finally {
      setIsRunningCmd(false);
    }
  };

  const handleTerminalKeyDown = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      execTerminalCommand(terminalInput);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (cmdHistory.length === 0) return;
      const nextIdx = Math.min(cmdHistoryIdx + 1, cmdHistory.length - 1);
      setCmdHistoryIdx(nextIdx);
      setTerminalInput(cmdHistory[nextIdx]);
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (cmdHistoryIdx <= 0) {
        setCmdHistoryIdx(-1);
        setTerminalInput('');
        return;
      }
      const nextIdx = cmdHistoryIdx - 1;
      setCmdHistoryIdx(nextIdx);
      setTerminalInput(cmdHistory[nextIdx]);
    }
  };

  const updateActiveCode = (newContent) => {
    setTabs((prev) => prev.map((t) => (t.id === activeTab.id ? { ...t, content: newContent } : t)));
    setHighlightLine(null);
  };

  const updateActiveLanguage = (newLang) => {
    setTabs((prev) =>
      prev.map((t) =>
        t.id === activeTab.id
          ? {
              ...t,
              language: newLang,
              name: t.id === SCRATCH_ID ? (newLang === 'javascript' ? 'scratch.js' : 'scratch.py') : t.name,
            }
          : t,
      ),
    );
  };

  const handleClear = () => {
    updateActiveCode('');
    setRunResult(null);
    setAiResult(null);
    setFileAuditResult(null);
    setHighlightLine(null);
  };

  const handleToggleDir = (dirPath) => {
    setExpandedDirs((prev) => {
      const next = new Set(prev);
      if (next.has(dirPath)) next.delete(dirPath);
      else next.add(dirPath);
      return next;
    });
  };

  const loadRepo = async (targetUrl = repoUrl) => {
    const cleaned = targetUrl.trim();
    if (!cleaned) return;
    setLoadingTree(true);
    setExplorerError('');
    setRepoFiles([]);
    setRepoMeta(null);
    setRepoAuditResult(null);
    try {
      const res = await fetchFromApi('/api/agent/repo-tree', {
        method: 'POST',
        body: JSON.stringify({ github_url: cleaned }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.status === 'error') {
        setExplorerError(data.message || 'Failed to load repository.');
        return;
      }
      setRepoMeta(data);
      setRepoFiles(Array.isArray(data.files) ? data.files : []);
      const nextSid = (data.repo_name || 'default').replace(/[^a-zA-Z0-9._-]/g, '_');
      setSessionId(nextSid);
      setTerminalCwd('');
      // Expand top-level directories automatically
      const topDirs = new Set();
      for (const f of data.files || []) {
        const first = f.path.split('/')[0];
        if (f.path.includes('/')) topDirs.add(first);
      }
      setExpandedDirs(topDirs);
      pushMessage('agent', `Loaded ${data.repo_name} (${data.files?.length || 0} files, branch ${data.default_branch}). Select a file in the Explorer or run Audit Repo.`);
    } catch (err) {
      setExplorerError(err.message || 'Unable to connect to backend.');
    } finally {
      setLoadingTree(false);
    }
  };

  const openRepoFile = async (filepath, jumpToLine = null) => {
    const existing = tabs.find((t) => t.id === filepath);
    if (existing) {
      setActiveTabId(existing.id);
      if (jumpToLine) setHighlightLine(jumpToLine);
      return;
    }

    if (!repoUrl.trim()) return;
    setLoadingFile(filepath);
    setExplorerError('');
    try {
      const res = await fetchFromApi('/api/agent/repo-file', {
        method: 'POST',
        body: JSON.stringify({
          github_url: repoUrl.trim(),
          path: filepath,
          branch: repoMeta?.default_branch,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.status === 'error') {
        setExplorerError(data.message || 'Failed to fetch file.');
        return;
      }
      const newTab = {
        id: filepath,
        name: filepath.split('/').pop(),
        path: filepath,
        language: data.language || 'text',
        content: data.content || '',
        fromRepo: true,
      };
      setTabs((prev) => [...prev, newTab]);
      setActiveTabId(filepath);
      if (jumpToLine) setHighlightLine(jumpToLine);
      syncFileToWorkspace(filepath, newTab.content);
    } catch (err) {
      setExplorerError(err.message || 'Failed to load file.');
    } finally {
      setLoadingFile('');
    }
  };

  const closeTab = (tabId, e) => {
    e.stopPropagation();
    if (tabs.length <= 1) return;
    const nextTabs = tabs.filter((t) => t.id !== tabId);
    setTabs(nextTabs);
    if (activeTabId === tabId) {
      setActiveTabId(nextTabs[nextTabs.length - 1].id);
    }
  };

  const scrollToLine = (lineNo) => {
    setHighlightLine(lineNo);
    const el = textareaRef.current;
    if (el) {
      const lineHeight = 20;
      el.scrollTop = Math.max(0, (lineNo - 4) * lineHeight);
      el.focus();
    }
  };

  const handleJumpToProblem = async (bug) => {
    if (bug.file && repoFiles.some((f) => f.path === bug.file)) {
      await openRepoFile(bug.file, bug.line_number);
      setTimeout(() => scrollToLine(bug.line_number), 100);
    } else {
      scrollToLine(bug.line_number);
    }
  };

  const scanRepoBugs = async () => {
    const cleaned = repoUrl.trim();
    if (!cleaned) return;
    if (!repoMeta) {
      await loadRepo(cleaned);
    }
    setIsScanningRepo(true);
    setBottomOpen(true);
    setBottomTab('problems');
    setProblemScope('all');
    try {
      const res = await fetchFromApi('/api/agent/scan-repo', {
        method: 'POST',
        body: JSON.stringify({ github_url: cleaned }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setRepoAuditResult(data);
      setLastEngine('ast+static');
      if (data.status === 'error') {
        pushMessage('agent', `Repo audit error: ${data.message}`);
      } else {
        const synCount = data.category_counts?.['Syntax Error'] || 0;
        const logicCount = data.category_counts?.['Logic Bug'] || 0;
        pushMessage(
          'agent',
          `Audited ${data.files_scanned_count} files in ${data.repo_name} — found ${data.total_bugs} issue(s) (${synCount} syntax, ${logicCount} logic, ${data.high_count} high). Click any item in Problems to jump to the line.`,
        );
      }
    } catch (err) {
      pushMessage('agent', `Audit failed: ${err.message}`);
    } finally {
      scanInFlight.current = false;
      setIsScanningRepo(false);
    }
  };

  const auditCurrentFile = async () => {
    if (!code.trim()) return;
    setIsAuditingFile(true);
    setBottomOpen(true);
    setBottomTab('problems');
    setProblemScope('file');
    pushMessage('user', `Audit ${activeTab.name} for syntax & logic bugs`);
    try {
      const res = await fetchFromApi('/api/agent/audit-file', {
        method: 'POST',
        body: JSON.stringify({
          code,
          filename: activeTab.fromRepo ? activeTab.path : activeTab.name,
          language,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setFileAuditResult(data);
      if (data.engine) setLastEngine(data.engine);
      if (data.status === 'error') {
        pushMessage('agent', data.message);
      } else if (data.total_bugs === 0) {
        pushMessage('agent', `No syntax, logic, or security issues detected in ${activeTab.name} (engine: ${data.engine}).`);
      } else {
        pushMessage(
          'agent',
          `Found ${data.total_bugs} issue(s) in ${activeTab.name} (engine: ${data.engine}).`,
          { bugs: data.bugs },
        );
      }
    } catch (err) {
      pushMessage('agent', `File audit failed: ${err.message}`);
    } finally {
      setIsAuditingFile(false);
    }
  };

  const runCode = async (overrideCode = null, overrideLang = null) => {
    const execCode = overrideCode ?? code;
    const execLang = overrideLang ?? runnableLang;
    if (!execCode.trim()) return;
    setIsRunning(true);
    setRunResult(null);
    setBottomOpen(true);
    setBottomTab('terminal');
    // Save active file to workspace so terminal & imports stay in sync
    await syncFileToWorkspace(activeFilePath, execCode);
    const displayCmd = execLang === 'python'
      ? `python "${activeFilePath}"`
      : execLang === 'javascript'
        ? `node "${activeFilePath}"`
        : `run "${activeFilePath}"`;
    try {
      const res = await fetchFromApi('/api/agent/run', {
        method: 'POST',
        body: JSON.stringify({ code: execCode, language: execLang }),
      });
      const data = await res.json();
      setRunResult(data);
      setTerminalHistory((prev) => [
        ...prev,
        {
          id: Date.now() + Math.random(),
          command: displayCmd,
          cwd: terminalCwd,
          stdout: data.stdout || '',
          stderr: data.stderr || '',
          exit_code: data.exit_code ?? -1,
          duration_ms: data.duration_ms ?? 0,
        },
      ]);
    } catch (err) {
      const errObj = { status: 'error', stdout: '', stderr: err.message, duration_ms: 0, exit_code: -1 };
      setRunResult(errObj);
      setTerminalHistory((prev) => [
        ...prev,
        {
          id: Date.now() + Math.random(),
          command: displayCmd,
          cwd: terminalCwd,
          stdout: '',
          stderr: err.message,
          exit_code: -1,
          duration_ms: 0,
        },
      ]);
    } finally {
      runInFlight.current = false;
      setIsRunning(false);
    }
  };

  const handleAIAction = async (actionType, customPrompt = '') => {
    const textPrompt = (customPrompt || prompt).trim();
    if (!code.trim()) return;
    setIsModifying(true);
    setAiResult(null);
    pushMessage('user', textPrompt || `${actionType} ${activeTab.name}`);
    if (!customPrompt) setPrompt('');
    try {
      const res = await fetchFromApi('/api/agent/modify', {
        method: 'POST',
        body: JSON.stringify({
          code,
          prompt: textPrompt,
          action: actionType,
          language,
          filename: activeFilePath,
        }),
      });
      const data = await res.json();
      setAiResult(data);
      if (data.engine) setLastEngine(data.engine);
      if (Array.isArray(data.bugs)) {
        setFileAuditResult({
          status: 'success',
          filename: activeFilePath,
          language,
          engine: data.engine,
          total_bugs: data.bugs.length,
          bugs: data.bugs,
        });
      }
      const bugSummary =
        typeof data.bugs_before_count === 'number' && typeof data.bugs_after_count === 'number'
          ? `\nBug check (${activeTab.name}): ${data.bugs_before_count} → ${data.bugs_after_count} issue(s).`
          : '';
      pushMessage('agent', `${data.explanation || 'Prepared code changes.'}${bugSummary}`, {
        diff: data.diff,
        modifiedCode: data.modified_code,
        suggestions: data.suggestions,
        bugs: data.bugs || [],
      });
    } catch (err) {
      pushMessage('agent', `AI action failed: ${err.message}`);
    } finally {
      setIsModifying(false);
    }
  };

  const explainCode = async () => {
    if (!code.trim()) return;
    setIsModifying(true);
    pushMessage('user', `Explain logic & complexity of ${activeTab.name}`);
    try {
      const res = await fetchFromApi('/api/agent/explain', {
        method: 'POST',
        body: JSON.stringify({ code, language: runnableLang }),
      });
      const data = await res.json();
      if (data.engine) setLastEngine(data.engine);
      const complexityText = typeof data.complexity === 'object'
        ? `Time: ${data.complexity.time || '—'} | Space: ${data.complexity.space || '—'}`
        : data.complexity;
      pushMessage('agent', data.overview || data.summary || 'Analysis complete.', {
        complexity: complexityText,
        logicSteps: data.logic_steps || [],
        suggestions: data.recommendations || [],
      });
    } catch (err) {
      pushMessage('agent', `Explain failed: ${err.message}`);
    } finally {
      setIsModifying(false);
    }
  };

  const applyModifiedCode = (newCode) => {
    if (!newCode) return;
    updateActiveCode(newCode);
    syncFileToWorkspace(activeFilePath, newCode);
    setAiResult(null);
    pushMessage('agent', `Applied proposed changes to ${activeTab.name} and synced to workspace.`);
  };

  const cloneRepoToWorkspace = async () => {
    const cleaned = repoUrl.trim();
    if (!cleaned || isCloningRepo) return;
    setIsCloningRepo(true);
    setExplorerError('');
    try {
      const res = await fetchFromApi('/api/agent/workspace/clone', {
        method: 'POST',
        body: JSON.stringify({
          session_id: sessionId,
          github_url: cleaned,
          branch: repoMeta?.default_branch || null,
        }),
      });
      const data = await res.json();
      if (data.status !== 'success') {
        setExplorerError(data.message || 'Clone failed.');
        pushMessage('agent', `Clone failed: ${data.message || 'Unknown error'}`);
        return;
      }
      if (data.cwd) setTerminalCwd(data.cwd);
      setBottomOpen(true);
      setBottomTab('terminal');
      setTerminalHistory((prev) => [
        ...prev,
        {
          id: Date.now() + Math.random(),
          command: `git clone --depth 1 ${cleaned}`,
          cwd: data.cwd || terminalCwd,
          stdout: `${data.action === 'updated' ? 'Updated' : 'Cloned'} ${data.repo_name} into ${data.workspace_path}`,
          stderr: '',
          exit_code: 0,
          duration_ms: data.duration_ms ?? 0,
        },
      ]);
      pushMessage('agent', `${data.action === 'updated' ? 'Updated' : 'Cloned'} ${data.repo_name} to workspace (${data.duration_ms}ms). Terminal is now inside ${data.repo_name}.`);
    } catch (err) {
      setExplorerError(err.message || 'Clone request failed.');
    } finally {
      setIsCloningRepo(false);
    }
  };

  const createNewFile = async () => {
    const rawName = window.prompt('New file path (relative to workspace, e.g. src/helper.py):', 'new_file.py');
    const cleanPath = (rawName || '').trim().replace(/\\/g, '/').replace(/^\/+/, '');
    if (!cleanPath) return;
    const ext = cleanPath.split('.').pop()?.toLowerCase();
    const detectedLang =
      ext === 'js' || ext === 'jsx' || ext === 'mjs' || ext === 'cjs' ? 'javascript'
        : ext === 'ts' || ext === 'tsx' ? 'typescript'
          : ext === 'json' ? 'json'
            : ext === 'html' ? 'html'
              : ext === 'css' ? 'css'
                : ext === 'md' ? 'markdown'
                  : 'python';
    const newTab = {
      id: cleanPath,
      name: cleanPath.split('/').pop(),
      path: cleanPath,
      language: detectedLang,
      content: '',
      fromRepo: false,
    };
    setTabs((prev) => (prev.some((t) => t.id === cleanPath) ? prev : [...prev, newTab]));
    setActiveTabId(cleanPath);
    await syncFileToWorkspace(cleanPath, '');
    pushMessage('agent', `Created workspace file ${cleanPath}.`);
  };

  const deleteActiveWorkspaceFile = async () => {
    if (!activeTab || activeTab.id === SCRATCH_ID) return;
    if (!window.confirm(`Delete "${activeTab.path}" from the workspace?`)) return;
    try {
      const res = await fetchFromApi('/api/agent/workspace/delete', {
        method: 'POST',
        body: JSON.stringify({ session_id: sessionId, path: activeTab.path }),
      });
      const data = await res.json();
      if (data.status === 'success') {
        pushMessage('agent', `Deleted ${activeTab.path} from workspace.`);
      } else {
        pushMessage('agent', `Closed ${activeTab.path} (${data.message || 'not yet saved in workspace'}).`);
      }
      setTabs((prev) => {
        const next = prev.filter((t) => t.id !== activeTab.id);
        if (next.length === 0) {
          return [{ id: SCRATCH_ID, name: 'scratch.py', path: SCRATCH_ID, language: 'python', content: '', fromRepo: false }];
        }
        return next;
      });
      setActiveTabId((prevId) => (prevId === activeTab.id ? SCRATCH_ID : prevId));
    } catch (err) {
      pushMessage('agent', `Delete failed: ${err.message}`);
    }
  };

  const runWorkspaceSearch = async () => {
    const q = wsSearchQuery.trim();
    if (!q) {
      setWsSearchMatches([]);
      return;
    }
    setIsSearchingWs(true);
    try {
      const res = await fetchFromApi('/api/agent/workspace/search', {
        method: 'POST',
        body: JSON.stringify({ session_id: sessionId, query: q, max_results: 30 }),
      });
      const data = await res.json();
      setWsSearchMatches(Array.isArray(data.matches) ? data.matches : []);
    } catch {
      setWsSearchMatches([]);
    } finally {
      setIsSearchingWs(false);
    }
  };

  const handleApplyBugFix = async (bug) => {
    const isRepoFile = Boolean(bug.file && repoFiles.some((f) => f.path === bug.file));
    if (isRepoFile) {
      await openRepoFile(bug.file, bug.line_number);
    }
    if (bug.suggested_fix) {
      const targetId = isRepoFile ? bug.file : activeTab.id;
      let patched = '';
      setTabs((prev) =>
        prev.map((t) => {
          if (t.id !== targetId) return t;
          const nextContent =
            bug.buggy_code && t.content.includes(bug.buggy_code)
              ? t.content.replace(bug.buggy_code, bug.suggested_fix)
              : bug.suggested_fix;
          patched = nextContent;
          return { ...t, content: nextContent };
        }),
      );
      if (patched) {
        syncFileToWorkspace(bug.file || activeFilePath, patched);
      }
      pushMessage('agent', `Applied fix for ${bug.title} in ${bug.file || activeTab.name} and synced to workspace.`);
    }
  };

  const handleSyncScroll = (e) => {
    if (gutterRef.current) {
      gutterRef.current.scrollTop = e.target.scrollTop;
    }
  };

  const syntaxCount = allProblems.filter((b) => b.category === 'Syntax Error').length;
  const logicCount = allProblems.filter((b) => b.category === 'Logic Bug').length;
  const securityCount = allProblems.filter((b) => b.category === 'Security Vulnerability').length;

  return (
    <div className="flex flex-col h-full min-h-0 w-full bg-[#202124] text-[#e1e4e8] overflow-hidden select-none">
      {/* Top Compact IDE Toolbar */}
      <header className="h-12 shrink-0 bg-[#292b2f] border-b border-[#3a3d42] px-3 flex items-center gap-2 overflow-x-hidden shadow-sm">
        <div className="flex items-center gap-2 pr-2 border-r border-zinc-800 shrink-0">
          <span className="w-2.5 h-2.5 rounded-full bg-[#7d9b8b] " />
          <span className="text-[13px] font-bold tracking-wide text-zinc-100">RepoSense IDE</span>
        </div>

        <input
          type="text"
          value={repoUrl}
          onChange={(e) => setRepoUrl(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && loadRepo()}
          placeholder="https://github.com/owner/repo"
          className="flex-1 min-w-[200px] max-w-md px-3 py-1.5 rounded-md bg-[#191b1f] border border-zinc-700 text-[13px] font-mono text-zinc-200 placeholder-zinc-500 focus:outline-none focus:border-[#8294aa] select-text"
        />

        <button
          type="button"
          onClick={() => loadRepo()}
          disabled={loadingTree || !repoUrl.trim()}
          className="px-3 py-1.5 rounded-md bg-[#34373c] hover:bg-[#41454b] border border-zinc-700 text-[13px] font-semibold text-zinc-100 disabled:opacity-65 shrink-0"
        >
          {loadingTree ? 'Loading…' : 'Open Repo'}
        </button>

        <button
          type="button"
          onClick={cloneRepoToWorkspace}
          disabled={isCloningRepo || !repoUrl.trim()}
          className="px-3 py-1.5 rounded-md bg-[#383c42] hover:bg-[#454a51] border border-[#50565e] text-[13px] font-semibold text-[#f0f2f4] disabled:opacity-65 shrink-0"
          title="Shallow-clone repo into workspace for terminal commands, git, and tests"
        >
          {isCloningRepo ? 'Cloning…' : 'Clone to Terminal'}
        </button>

        <button
          type="button"
          onClick={scanRepoBugs}
          disabled={isScanningRepo || !repoUrl.trim()}
          className="px-3 py-1.5 rounded-md bg-[#3b4047] hover:bg-[#4a5058] border border-[#555c65] text-[13px] font-semibold text-[#f4f5f6] disabled:opacity-65 shrink-0"
        >
          {isScanningRepo ? 'Scanning…' : 'Audit Repo'}
        </button>

        <div className="h-5 w-px bg-[#34373c] mx-1 shrink-0" />

        <button
          type="button"
          onClick={auditCurrentFile}
          disabled={isAuditingFile || !code.trim()}
          className="px-3 py-1.5 rounded-md bg-[#383c42] hover:bg-[#454a51] border border-[#50565e] text-[13px] font-semibold text-[#f0f2f4] disabled:opacity-65 shrink-0"
        >
          {isAuditingFile ? 'Auditing…' : 'Audit File'}
        </button>

        <button
          type="button"
          onClick={() => syncFileToWorkspace()}
          disabled={!code}
          className="px-2.5 py-1.5 rounded-md bg-[#34373c] hover:bg-[#41454b] border border-zinc-700 text-[13px] font-semibold text-zinc-200 disabled:opacity-65 shrink-0"
          title="Save active file to workspace (Ctrl+S)"
        >
          Save
        </button>

        {activeTab && activeTab.id !== SCRATCH_ID && (
          <button
            type="button"
            onClick={deleteActiveWorkspaceFile}
            className="px-2 py-1.5 rounded-md bg-[#383c42] hover:bg-[#454a51] border border-[#50565e] text-[13px] font-semibold text-[#f0f2f4] shrink-0"
            title="Delete active file from workspace"
          >
            Delete
          </button>
        )}

        <button
          type="button"
          onClick={() => runCode()}
          disabled={isRunning || !code.trim()}
          className="px-3 py-1.5 rounded-md bg-[#3b4047] hover:bg-[#4a5058] border border-[#555c65] text-[13px] font-semibold text-[#f4f5f6] disabled:opacity-65 shrink-0"
        >
          {isRunning ? 'Running…' : '▶ Run'}
        </button>

        <button
          type="button"
          onClick={handleClear}
          disabled={!code && !runResult && !aiResult && !fileAuditResult}
          className="px-2.5 py-1.5 rounded-md bg-[#383c42] hover:bg-[#454a51] border border-[#50565e] text-[13px] font-semibold text-[#f0f2f4] disabled:opacity-65 shrink-0"
          title="Clear active editor"
        >
          Clear
        </button>
      </header>

      {/* Main 3-Pane IDE Body */}
      <div data-ide-main className="flex-1 flex min-h-0 overflow-hidden">
        {/* LEFT SIDEBAR: REPOSITORY EXPLORER */}
        <aside style={{ width: `${explorerWidth}px` }} className="shrink-0 bg-[#292b2f] border-r border-[#3a3d42] flex flex-col min-h-0 overflow-hidden">
          <div className="px-3 py-2.5 border-b border-[#3a3d42] flex items-center justify-between gap-2">
            <span className="text-[13px] font-bold uppercase tracking-wider text-zinc-400">
              Explorer
            </span>
            <div className="flex items-center gap-1.5 min-w-0">
              <button
                type="button"
                onClick={createNewFile}
                className="px-1.5 py-0.5 rounded bg-[#34373c] hover:bg-[#41454b] border border-zinc-700 text-[13px] font-semibold text-zinc-200 shrink-0"
                title="Create new workspace file"
              >
                + File
              </button>
              {repoMeta && (
                <span className="text-[13px] font-mono text-zinc-500 truncate max-w-[90px]" title={repoMeta.repo_name}>
                  {repoMeta.repo}
                </span>
              )}
            </div>
          </div>

          <div className="p-2 border-b border-zinc-800/80 space-y-1.5">
            <input
              type="text"
              value={fileFilter}
              onChange={(e) => setFileFilter(e.target.value)}
              placeholder="Filter files…"
              className="w-full px-2.5 py-1 rounded bg-[#191b1f] border border-zinc-800 text-[13px] text-zinc-200 placeholder-[#a0a7b0] focus:outline-none focus:border-[#8294aa] select-text"
            />
            <div className="flex gap-1">
              <input
                type="text"
                value={wsSearchQuery}
                onChange={(e) => setWsSearchQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && runWorkspaceSearch()}
                placeholder="Search workspace text…"
                className="flex-1 min-w-0 px-2 py-1 rounded bg-[#191b1f] border border-zinc-800 text-[13px] text-zinc-200 placeholder-[#a0a7b0] focus:outline-none focus:border-[#8294aa] select-text"
              />
              <button
                type="button"
                onClick={runWorkspaceSearch}
                disabled={isSearchingWs}
                className="px-2 py-1 rounded bg-[#34373c] hover:bg-[#41454b] text-[13px] font-semibold text-zinc-300 shrink-0"
              >
                {isSearchingWs ? '…' : 'Find'}
              </button>
            </div>
            {wsSearchMatches.length > 0 && (
              <div className="max-h-28 overflow-y-auto space-y-0.5 pt-1 border-t border-zinc-800/70">
                {wsSearchMatches.map((m, idx) => (
                  <button
                    key={`${m.path}:${m.line_number}:${idx}`}
                    type="button"
                    onClick={() => openRepoFile(m.path, m.line_number)}
                    className="w-full text-left px-1.5 py-1 rounded hover:bg-[#34373c]/80 text-[13px] font-mono"
                    title={m.line}
                  >
                    <span className="text-[#c0ccd7]">{m.path}:{m.line_number}</span>
                    <span className="block text-zinc-500 truncate">{m.line}</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="flex-1 overflow-y-auto p-1.5 space-y-0.5">
            {explorerError && (
              <div className="m-1 p-2 rounded bg-[#493b3d] border border-[#705457] text-[13px] text-[#d1b4b6]">
                {explorerError}
              </div>
            )}

            {loadingFile && (
              <div className="px-2 py-1 text-[13px] text-[#b5c0cc] animate-pulse">
                Opening {loadingFile.split('/').pop()}…
              </div>
            )}

            {repoFiles.length > 0 ? (
              treeNodes.map((node) => (
                <FileTreeNode
                  key={node.path}
                  node={node}
                  depth={0}
                  expandedDirs={expandedDirs}
                  onToggleDir={handleToggleDir}
                  activePath={activeTab?.path}
                  onSelectFile={openRepoFile}
                  bugCountsByFile={bugCountsByFile}
                />
              ))
            ) : (
              <div className="p-3 text-[13px] text-zinc-500 leading-relaxed">
                Paste a GitHub repository URL above and click <span className="text-zinc-300 font-semibold">Open Repo</span> to browse and edit its files here.
              </div>
            )}
          </div>

          <div className="p-2 border-t border-zinc-800 flex items-center justify-between text-[13px]">
            <button
              type="button"
              onClick={() => setActiveTabId(SCRATCH_ID)}
              className="text-[#aab9c8] hover:text-[#d0d8e0] font-semibold"
            >
              + Scratch Buffer
            </button>
            <span className="text-[#aeb5be] font-mono">{repoFiles.length} files</span>
          </div>
        </aside>

        <div role="separator" aria-label="Resize file explorer" aria-orientation="vertical" onPointerDown={beginPaneResize('explorer')} className="w-1 shrink-0 cursor-col-resize bg-[#303338] hover:bg-[#71869a] active:bg-[#71869a]" />

        {/* CENTER PANE: CODE EDITOR + BOTTOM PANEL */}
        <section className="flex-1 flex flex-col min-w-0 min-h-0 overflow-hidden bg-[#202124]">
          {/* Editor Tabs Bar */}
          <div className="h-10 shrink-0 bg-[#292b2f] border-b border-[#3a3d42] flex items-center justify-between pr-2 overflow-x-auto">
            <div className="flex items-center h-full min-w-0">
              {tabs.map((tab) => {
                const isActive = tab.id === activeTab?.id;
                const count = bugCountsByFile[tab.path] || 0;
                return (
                  <div
                    key={tab.id}
                    onClick={() => setActiveTabId(tab.id)}
                    className={`h-full px-3 flex items-center gap-2 border-r border-zinc-800 cursor-pointer text-[13px] font-mono shrink-0 ${
                      isActive
                        ? 'bg-[#202124] text-[#f0f1f3] border-t-2 border-t-[#647f99]'
                        : 'text-[#b7bdc5] hover:text-white hover:bg-[#383d44]/40'
                    }`}
                  >
                    <span className={`w-1.5 h-1.5 rounded-full ${getLangDot(tab.language)}`} />
                    <span className="truncate max-w-[160px]" title={tab.path}>{tab.name}</span>
                    {count > 0 && (
                      <span className="text-[13px] font-bold text-[#c49b9e]">{count}</span>
                    )}
                    {tabs.length > 1 && (
                      <button
                        type="button"
                        onClick={(e) => closeTab(tab.id, e)}
                        className="text-zinc-600 hover:text-zinc-200 ml-1"
                        aria-label={`Close ${tab.name}`}
                      >
                        ×
                      </button>
                    )}
                  </div>
                );
              })}
            </div>

            <div className="flex items-center gap-2 shrink-0 pl-2">
              <select
                value={language === 'python' || language === 'javascript' ? language : 'python'}
                onChange={(e) => updateActiveLanguage(e.target.value)}
                disabled={activeTab?.fromRepo}
                className="px-2 py-0.5 rounded bg-[#191b1f] border border-zinc-700 text-[13px] font-mono text-zinc-300 disabled:opacity-60 focus:outline-none"
              >
                <option value="python">python</option>
                <option value="javascript">javascript</option>
              </select>
            </div>
          </div>

          {/* Breadcrumbs */}
          <div className="h-7 shrink-0 px-4 flex items-center gap-2 bg-[#202124] border-b border-[#34373b] text-[13px] text-[#a5a9b0] font-sans">
            <span className="text-[#d0d3d8]">{repoMeta?.repo_name || 'RepoSense'}</span>
            <span>›</span>
            <span>{activeTab?.fromRepo ? activeTab.path : 'scratch'}</span>
            <span>›</span>
            <span className="text-[#d0d3d8]">{activeTab?.name}</span>
          </div>

          {/* Code Area with Line Numbers */}
          <div className="flex-1 flex min-h-0 overflow-hidden relative font-mono text-[15px] leading-[23px] bg-[#202124]">
            <div
              ref={gutterRef}
              className="w-14 shrink-0 bg-[#202124] border-r border-[#34373b] py-3 pr-3 text-right text-[#a5a9b0] select-none overflow-hidden"
            >
              {linesArray.map((n) => (
                <div
                  key={n}
                  className={
                    highlightLine === n
                      ? 'text-[#d1c39d] bg-[#514b3d] pr-1 -mr-2 font-bold'
                      : ''
                  }
                >
                  {n}
                </div>
              ))}
            </div>
            <textarea
              ref={textareaRef}
              value={code}
              onChange={(e) => updateActiveCode(e.target.value)}
              onScroll={handleSyncScroll}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                  e.preventDefault();
                  syncFileToWorkspace();
                }
              }}
              spellCheck="false"
              placeholder={
                activeTab?.fromRepo
                  ? 'Empty file.'
                  : 'Open a file from the repository explorer or paste Python / JavaScript code here…'
              }
              className="flex-1 min-h-0 p-3 bg-[#202124] text-[#e0e2e5] placeholder-[#858a92] focus:outline-none resize-none overflow-auto whitespace-pre select-text selection:bg-[#264f78] caret-[#aeafad]"
            />
          </div>

          {/* Bottom Panel: Problems / Terminal */}
          <div style={{ height: bottomOpen ? `${bottomHeight}px` : '32px' }} className="shrink-0 border-t border-[#3a3d42] bg-[#202124] flex flex-col min-h-0">
            {bottomOpen && <div role="separator" aria-label="Resize bottom panel" aria-orientation="horizontal" onPointerDown={beginPaneResize('bottom')} className="h-1 shrink-0 cursor-row-resize bg-[#303338] hover:bg-[#71869a] active:bg-[#71869a]" />}
            <div className="h-8 shrink-0 px-3 bg-[#292b2f] border-b border-[#3a3d42] flex items-center justify-between text-[13px]">
              <div className="flex items-center gap-4">
                <button
                  type="button"
                  onClick={() => { setBottomOpen(true); setBottomTab('problems'); }}
                  className={`h-8 border-b-2 font-semibold flex items-center gap-1.5 ${
                    bottomTab === 'problems' && bottomOpen ? 'border-[#737b85] text-zinc-100' : 'border-transparent text-[#b7bdc5] hover:text-white'
                  }`}
                >
                  <span>Problems</span>
                  <span className={`px-1.5 rounded-full text-[13px] ${allProblems.length > 0 ? 'bg-[#493b3d] text-[#d1b4b6]' : 'bg-[#454b53] text-[#f0f2f4]'}`}>
                    {allProblems.length}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => { setBottomOpen(true); setBottomTab('terminal'); }}
                  className={`h-8 border-b-2 font-semibold ${
                    bottomTab === 'terminal' && bottomOpen ? 'border-[#737b85] text-zinc-100' : 'border-transparent text-[#b7bdc5] hover:text-white'
                  }`}
                >
                  Terminal
                </button>
              </div>
              <button
                type="button"
                onClick={() => setBottomOpen((v) => !v)}
                className="text-zinc-500 hover:text-zinc-200 px-1"
              >
                {bottomOpen ? '▾' : '▴'}
              </button>
            </div>

            {bottomOpen && (
              <div className="flex-1 min-h-0 overflow-y-auto p-2.5 select-text">
                {bottomTab === 'problems' && (
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 pb-1.5 border-b border-zinc-800/80 text-[13px]">
                      <div className="flex flex-wrap gap-1">
                        {[
                          { id: 'ALL', label: `All (${allProblems.length})` },
                          { id: 'SYNTAX', label: `Syntax (${syntaxCount})` },
                          { id: 'LOGIC', label: `Logic (${logicCount})` },
                          { id: 'SECURITY', label: `Security (${securityCount})` },
                          { id: 'HIGH', label: 'High' },
                        ].map((f) => (
                          <button
                            key={f.id}
                            type="button"
                            onClick={() => setProblemFilter(f.id)}
                            className={`px-2 py-0.5 rounded font-semibold ${
                              problemFilter === f.id ? 'bg-[#454b53] text-[#ffffff]' : 'text-[#b7bdc5] hover:text-white hover:bg-[#383d44]'
                            }`}
                          >
                            {f.label}
                          </button>
                        ))}
                      </div>
                      <div className="flex gap-1">
                        <button
                          type="button"
                          onClick={() => setProblemScope('all')}
                          className={`px-2 py-0.5 rounded ${problemScope === 'all' ? 'bg-zinc-700 text-zinc-100' : 'text-[#b7bdc5] hover:text-white'}`}
                        >
                          All Files
                        </button>
                        <button
                          type="button"
                          onClick={() => setProblemScope('file')}
                          className={`px-2 py-0.5 rounded ${problemScope === 'file' ? 'bg-zinc-700 text-zinc-100' : 'text-[#b7bdc5] hover:text-white'}`}
                        >
                          Current File
                        </button>
                      </div>
                    </div>

                    {filteredProblems.length === 0 ? (
                      <p className="text-[13px] text-zinc-500 py-4 text-center">
                        {allProblems.length === 0
                          ? 'No problems detected yet. Run "Audit File" or "Audit Repo" to scan for syntax, logic, and security bugs.'
                          : 'No problems match the current filter.'}
                      </p>
                    ) : (
                      filteredProblems.map((bug, idx) => (
                        <div
                          key={bug.id || `${bug.file}-${bug.line_number}-${idx}`}
                          className="p-2 rounded-lg bg-[#191b1f] border border-zinc-800 hover:border-zinc-700 text-[13px] space-y-1.5"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => handleJumpToProblem(bug)}
                              className="text-left min-w-0 flex-1"
                            >
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className={`px-1.5 py-0.2 rounded text-[13px] font-bold ${
                                  bug.category === 'Syntax Error'
                                    ? 'bg-[#493b3d] text-[#c5aeb0]'
                                    : bug.category === 'Logic Bug'
                                      ? 'bg-[#45414d] text-[#c4bdcf]'
                                      : bug.category === 'Security Vulnerability'
                                        ? 'bg-[#493b3d] text-[#d1b4b6]'
                                        : 'bg-[#514b3d] text-[#d1c39d]'
                                }`}>
                                  {bug.category}
                                </span>
                                <span className={`text-[13px] font-bold ${
                                  bug.severity === 'HIGH' ? 'text-[#c49b9e]' : bug.severity === 'MEDIUM' ? 'text-[#c4b58f]' : 'text-[#aebdca]'
                                }`}>
                                  {bug.severity}
                                </span>
                                <span className="font-semibold text-zinc-100">{bug.title}</span>
                                <span className="font-mono text-[13px] text-zinc-500">
                                  {bug.file}:{bug.line_number}
                                </span>
                              </div>
                              <p className="text-[13px] text-zinc-400 mt-0.5">{bug.description}</p>
                            </button>
                            {bug.suggested_fix && (
                              <button
                                type="button"
                                onClick={() => handleApplyBugFix(bug)}
                                className="px-2 py-1 rounded bg-[#496456]/20 hover:bg-[#526d5d]/40 border border-[#607568] text-[#b6c9bd] text-[13px] font-bold shrink-0"
                              >
                                Apply Fix
                              </button>
                            )}
                          </div>
                          {bug.buggy_code && (
                            <pre className="p-1.5 rounded bg-red-950/30 border border-red-900/40 text-[#d1b4b6] font-mono text-[13px] overflow-x-auto whitespace-pre-wrap">
                              {bug.buggy_code}
                            </pre>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                )}

                {bottomTab === 'terminal' && (
                  <div
                    className="h-full flex flex-col font-mono text-[13px]"
                    onClick={() => terminalInputRef.current?.focus()}
                  >
                    <div className="flex items-center justify-between gap-2 pb-1.5 mb-1.5 border-b border-zinc-800/80 text-[13px] text-zinc-500 shrink-0">
                      <span className="truncate" title={terminalCwd}>
                        cwd: {terminalCwd || 'workspace (auto-created on command)'}
                      </span>
                      <div className="flex items-center gap-2 shrink-0">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            syncFileToWorkspace();
                          }}
                          className="text-[#aab9c8] hover:text-[#d0d8e0] font-semibold"
                        >
                          Sync Active File
                        </button>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setTerminalHistory([]);
                          }}
                          className="text-zinc-400 hover:text-zinc-200 font-semibold"
                        >
                          Clear
                        </button>
                      </div>
                    </div>

                    <div className="flex-1 overflow-y-auto space-y-2.5 pr-1">
                      {terminalHistory.length === 0 && (
                        <p className="text-zinc-500 text-[13px]">
                          Interactive shell ready. Try <span className="text-zinc-300">ls</span>, <span className="text-zinc-300">python --version</span>, <span className="text-zinc-300">node -v</span>, <span className="text-zinc-300">python {activeFilePath}</span>, or any shell command.
                        </p>
                      )}
                      {terminalHistory.map((entry) => (
                        <div key={entry.id} className="space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <div className="text-[#c0ccd7] break-all">
                              <span className="text-[#a8bdb0] font-bold mr-1.5">$</span>
                              {entry.command}
                            </div>
                            <span className={`text-[13px] shrink-0 ${entry.exit_code === 0 ? 'text-zinc-500' : 'text-[#c49b9e]'}`}>
                              exit {entry.exit_code} · {entry.duration_ms}ms
                            </span>
                          </div>
                          {entry.stdout && (
                            <pre className="text-zinc-200 whitespace-pre-wrap break-words leading-relaxed pl-3 border-l border-zinc-800">{entry.stdout}</pre>
                          )}
                          {entry.stderr && (
                            <pre className="text-[#d1b4b6] whitespace-pre-wrap break-words leading-relaxed pl-3 border-l border-red-800/70">{entry.stderr}</pre>
                          )}
                        </div>
                      ))}
                      {isRunningCmd && (
                        <div className="text-[#d1c39d] text-[13px] animate-pulse">Running command…</div>
                      )}
                      <div ref={terminalEndRef} />
                    </div>

                    <div className="flex items-center gap-2 pt-2 mt-1.5 border-t border-zinc-800/80 shrink-0">
                      <span className="text-[#a8bdb0] font-bold">$</span>
                      <input
                        ref={terminalInputRef}
                        type="text"
                        value={terminalInput}
                        onChange={(e) => setTerminalInput(e.target.value)}
                        onKeyDown={handleTerminalKeyDown}
                        disabled={isRunningCmd}
                        placeholder="Enter any command (↑/↓ history, 'clear' to reset)…"
                        className="flex-1 min-w-0 bg-transparent text-zinc-100 placeholder-[#a0a7b0] focus:outline-none text-[13px] font-mono"
                      />
                      <button
                        type="button"
                        onClick={() => execTerminalCommand(terminalInput)}
                        disabled={isRunningCmd || !terminalInput.trim()}
                        className="px-2 py-0.5 rounded bg-[#34373c] hover:bg-[#41454b] text-[13px] font-semibold text-zinc-200 disabled:opacity-65"
                      >
                        Run
                      </button>
                    </div>
                  </div>
                )}


              </div>
            )}
          </div>
        </section>

        <div role="separator" aria-label="Resize AI Agent panel" aria-orientation="vertical" onPointerDown={beginPaneResize('agent')} className="w-1 shrink-0 cursor-col-resize bg-[#303338] hover:bg-[#71869a] active:bg-[#71869a]" />

        {/* RIGHT SIDEBAR: AI AGENT PANEL */}
        <aside style={{ width: `${agentWidth}px` }} className="shrink-0 bg-[#292b2f] border-l border-[#3a3d42] flex flex-col min-h-0 overflow-hidden">
          <div className="px-3 py-2 border-b border-zinc-800 flex items-center justify-between">
            <span className="text-[13px] font-bold uppercase tracking-wider text-[#b5c0cc] flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-[#8a929d]" />
              AI Agent
            </span>
            <span className="text-[13px] font-mono text-zinc-500 truncate max-w-[150px]">
              {activeTab?.name} · {lineCount}L
            </span>
          </div>

          {/* Quick Actions */}
          <div className="p-2 border-b border-zinc-800 grid grid-cols-3 gap-1.5">
            <button
              type="button"
              onClick={auditCurrentFile}
              disabled={isAuditingFile || !code.trim()}
              className="py-1 px-2 rounded bg-[#34373c] hover:bg-[#41454b] text-[#d0d3d8] border border-[#4a4e55] text-[13px] font-semibold disabled:opacity-65 transition-colors"
            >
              Audit Logic
            </button>
            <button
              type="button"
              onClick={() => handleAIAction('fix', 'Fix syntax and logical bugs')}
              disabled={isModifying || !code.trim()}
              className="py-1 px-2 rounded bg-[#34373c] hover:bg-[#41454b] text-[#d0d3d8] border border-[#4a4e55] text-[13px] font-semibold disabled:opacity-65 transition-colors"
            >
              Fix Bugs
            </button>
            <button
              type="button"
              onClick={explainCode}
              disabled={isModifying || !code.trim()}
              className="py-1 px-2 rounded bg-[#34373c] hover:bg-[#41454b] text-[#d0d3d8] border border-[#4a4e55] text-[13px] font-semibold disabled:opacity-65 transition-colors"
            >
              Explain
            </button>
            <button
              type="button"
              onClick={() => handleAIAction('refactor', 'Refactor cleanly and improve readability')}
              disabled={isModifying || !code.trim()}
              className="py-1 px-2 rounded bg-[#34373c] hover:bg-[#41454b] text-[#d0d3d8] border border-[#4a4e55] text-[13px] font-semibold disabled:opacity-65 transition-colors"
            >
              Refactor
            </button>
            <button
              type="button"
              onClick={() => handleAIAction('optimize', 'Optimize time and space complexity')}
              disabled={isModifying || !code.trim()}
              className="py-1 px-2 rounded bg-[#34373c] hover:bg-[#41454b] text-[#d0d3d8] border border-[#4a4e55] text-[13px] font-semibold disabled:opacity-65 transition-colors"
            >
              Optimize
            </button>
            <button
              type="button"
              onClick={() => handleAIAction('custom', 'Generate unit tests covering edge cases')}
              disabled={isModifying || !code.trim()}
              className="py-1 px-2 rounded bg-[#34373c] hover:bg-[#41454b] text-[#d0d3d8] border border-[#4a4e55] text-[13px] font-semibold disabled:opacity-65 transition-colors"
            >
              Unit Tests
            </button>
          </div>

          {/* Agent Conversation Feed */}
          <div className="flex-1 min-h-0 overflow-y-auto p-3 space-y-3 select-text text-[13px]">
            {agentMessages.length === 0 ? (
              <div className="text-zinc-500 leading-relaxed space-y-2 pt-2">
                <p className="text-zinc-300 font-semibold">Ready to inspect code.</p>
                <p>Open any file from a GitHub repo or write code in the editor, then:</p>
                <ul className="list-disc list-inside space-y-1 text-[13px]">
                  <li><span className="text-[#e1e4e8]">Audit Logic</span> — syntax, logical &amp; AI review</li>
                  <li><span className="text-[#e1e4e8]">Audit Repo</span> — scan the entire repository</li>
                  <li><span className="text-[#e1e4e8]">▶ Run</span> — execute Python / JS live</li>
                </ul>
              </div>
            ) : (
              agentMessages.map((msg) => (
                <div
                  key={msg.id}
                  className={`p-2.5 rounded-xl border leading-relaxed ${
                    msg.role === 'user'
                      ? 'bg-[#343a42] border-[#555d67] text-[#f0f2f4] ml-4'
                      : 'bg-[#191b1f] border-zinc-800 text-zinc-300'
                  }`}
                >
                  <div className="whitespace-pre-wrap break-words">{msg.text}</div>
                  {msg.complexity && (
                    <div className="mt-2 px-2 py-1 rounded bg-[#45414d] border border-[#625b70] font-mono text-[13px] text-[#c4bdcf]">
                      {msg.complexity}
                    </div>
                  )}
                  {msg.logicSteps && msg.logicSteps.length > 0 && (
                    <ol className="mt-2 space-y-1 text-[13px] text-zinc-400 list-decimal list-inside">
                      {msg.logicSteps.map((s, i) => <li key={i}>{s}</li>)}
                    </ol>
                  )}
                  {msg.modifiedCode && (
                    <button
                      type="button"
                      onClick={() => applyModifiedCode(msg.modifiedCode)}
                      className="mt-2 w-full py-1 rounded bg-[#3b4047] hover:bg-[#4a5058] border border-[#555c65] text-[#f4f5f6] text-[13px] font-semibold"
                    >
                      Apply Changes to Editor
                    </button>
                  )}
                  {msg.bugs && msg.bugs.length > 0 && (
                    <div className="mt-2 space-y-1.5">
                      {msg.bugs.map((b) => (
                        <button
                          key={b.id}
                          type="button"
                          onClick={() => handleJumpToProblem(b)}
                          className="w-full text-left p-1.5 rounded bg-zinc-900 hover:bg-[#34373c] border border-zinc-800 text-[13px]"
                        >
                          <span className="font-bold text-[#d1c39d]">L{b.line_number}</span>{' '}
                          <span className="text-zinc-200">{b.title}</span>
                          <span className="block text-zinc-500">{b.category} · {b.severity}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
            {(isModifying || isAuditingFile || isScanningRepo) && (
              <div className="text-[13px] text-[#b5c0cc] animate-pulse px-1">Analyzing code…</div>
            )}
          </div>

          {/* Prompt Composer */}
          <div className="p-2.5 border-t border-[#3a3d42] bg-[#292b2f]">
            <div className="flex gap-1.5">
              <input
                type="text"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && prompt.trim() && code.trim()) {
                    e.preventDefault();
                    handleAIAction('custom', prompt);
                  }
                }}
                placeholder="Ask AI to edit or fix…"
                className="flex-1 min-w-0 px-2.5 py-2 rounded-lg bg-[#191b1f] border border-zinc-700 text-[13px] text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-[#8294aa] select-text"
              />
              <button
                type="button"
                onClick={() => handleAIAction('custom', prompt)}
                disabled={isModifying || !prompt.trim() || !code.trim()}
                className="px-3 py-2 rounded-lg bg-[#3b4047] hover:bg-[#4a5058] border border-[#555c65] text-[#f4f5f6] text-[13px] font-bold disabled:opacity-65"
              >
                Send
              </button>
            </div>
          </div>
        </aside>
      </div>

      {/* Bottom Status Bar */}
      <footer className="h-6 shrink-0 bg-[#30343a] border-t border-[#454b53] px-3 flex items-center justify-between text-[13px] font-mono text-[#f1f3f5]">
        <div className="flex items-center gap-3">
          {repoMeta && <span>git:{repoMeta.default_branch}</span>}
          <span>⚠ {allProblems.length} Problems</span>
          <span>Syntax: {syntaxCount}</span>
          <span>Logic: {logicCount}</span>
          <span>Security: {securityCount}</span>
        </div>
        <div className="flex items-center gap-3">
          {syncStatus && <span>{syncStatus}</span>}
          {lastEngine && <span>engine: {lastEngine}</span>}
          <span>{language}</span>
          <span>Ln {lineCount}</span>
        </div>
      </footer>
    </div>
  );
}
