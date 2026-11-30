import React, { useState, useEffect, useRef } from 'react';
import Editor from '@monaco-editor/react';
import { assessmentService } from '../services/api';
import { Play, Send, ShieldCheck, AlertTriangle, CheckCircle2, XCircle, Terminal, Clock } from 'lucide-react';

export interface CodingChallengePayload {
  problem_title: string;
  problem_statement?: string;
  workspace_url?: string;
  challenge_token?: string;
  time_limit_seconds?: number;
  memory_limit_mb?: number;
  language: string;
  function_name?: string;
  starter_code?: string;
  sample_tests?: Array<{ args: any[]; expected: any; description?: string }>;
}

interface SecureCodeEditorProps {
  sessionId: string;
  questionId: string;
  challenge: CodingChallengePayload;
  onSubmitted: (code: string, sandboxResult: any, proctoringEvents: any[]) => void;
}

export const SecureCodeEditor: React.FC<SecureCodeEditorProps> = ({
  sessionId,
  questionId,
  challenge,
  onSubmitted,
}) => {
  const [code, setCode] = useState<string>(challenge.starter_code || '');
  const [isRunning, setIsRunning] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [runResult, setRunResult] = useState<any>(null);
  const [securityNotice, setSecurityNotice] = useState<string | null>(null);
  const [proctoringEvents, setProctoringEvents] = useState<any[]>([]);
  const [secondsRemaining, setSecondsRemaining] = useState<number>(300);
  const editorRef = useRef<any>(null);

  useEffect(() => {
    setCode(challenge.starter_code || '');
    setRunResult(null);
    setSecondsRemaining(300);
  }, [questionId, challenge.starter_code]);

  // 5-minute coding countdown display
  useEffect(() => {
    const interval = setInterval(() => {
      setSecondsRemaining((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(interval);
  }, [questionId]);

  // Proctoring: detect tab switches / window blur while secure editor is open
  useEffect(() => {
    const recordEvent = (eventType: string) => {
      setProctoringEvents((prev) => [
        ...prev,
        { type: eventType, timestamp: new Date().toISOString(), question_id: questionId },
      ]);
      setSecurityNotice('Tab switch / focus loss detected and logged for proctoring.');
    };

    const handleVisibility = () => {
      if (document.hidden) recordEvent('tab_hidden');
    };
    const handleBlur = () => recordEvent('window_blur');

    document.addEventListener('visibilitychange', handleVisibility);
    window.addEventListener('blur', handleBlur);
    return () => {
      document.removeEventListener('visibilitychange', handleVisibility);
      window.removeEventListener('blur', handleBlur);
    };
  }, [questionId]);

  const blockClipboard = (action: string) => (e: React.ClipboardEvent | React.MouseEvent) => {
    e.preventDefault();
    setSecurityNotice(`${action} is disabled in the secure coding editor.`);
    setProctoringEvents((prev) => [
      ...prev,
      { type: `blocked_${action.toLowerCase()}`, timestamp: new Date().toISOString(), question_id: questionId },
    ]);
  };

  const handleEditorMount = (editor: any, monaco: any) => {
    editorRef.current = editor;
    editor.onKeyDown((e: any) => {
      const isMod = e.ctrlKey || e.metaKey;
      if (isMod && (e.keyCode === monaco.KeyCode.KeyV || e.keyCode === monaco.KeyCode.KeyC || e.keyCode === monaco.KeyCode.KeyX)) {
        e.preventDefault();
        e.stopPropagation();
        const action = e.keyCode === monaco.KeyCode.KeyV ? 'Paste' : e.keyCode === monaco.KeyCode.KeyC ? 'Copy' : 'Cut';
        setSecurityNotice(`${action} is disabled in the secure coding editor.`);
        setProctoringEvents((prev) => [
          ...prev,
          { type: `blocked_${action.toLowerCase()}`, timestamp: new Date().toISOString(), question_id: questionId },
        ]);
      }
    });
  };

  const formatTimer = (secs: number) => {
    const mins = Math.floor(secs / 60);
    const rem = secs % 60;
    return `${mins}:${rem.toString().padStart(2, '0')}`;
  };

  const handleRunTests = async () => {
    setIsRunning(true);
    setRunResult(null);
    try {
      const res = await assessmentService.runCode(
        sessionId,
        code,
        challenge.function_name || 'solve',
        challenge.sample_tests || []
      );
      setRunResult(res);
    } catch (err: any) {
      setRunResult({ error: err.response?.data?.detail || 'Failed to execute tests.' });
    } finally {
      setIsRunning(false);
    }
  };

  const handleSubmit = async () => {
    setIsSubmitting(true);
    try {
      const res = await assessmentService.submitCode(sessionId, questionId, code, proctoringEvents);
      setRunResult(res.sandbox_result);
      onSubmitted(code, res.sandbox_result, proctoringEvents);
    } catch (err: any) {
      setRunResult({ error: err.response?.data?.detail || 'Failed to submit code.' });
      setIsSubmitting(false);
    }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-2xl shadow-sm flex flex-col overflow-hidden h-full">
      {/* Secure Header */}
      <div className="px-5 py-3.5 border-b border-slate-200 bg-slate-50 flex items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-wider px-2 py-0.5 rounded bg-indigo-100 text-indigo-700">
              {challenge.language || 'python'}
            </span>
            <h3 className="font-bold text-slate-900 text-sm">{challenge.problem_title}</h3>
          </div>
          <p className="text-xs text-slate-600 mt-1">{challenge.problem_statement}</p>
        </div>
        <div className="flex items-center gap-2 flex-shrink-0">
          <div
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs font-mono font-semibold ${
              secondsRemaining <= 60
                ? 'bg-red-50 border-red-200 text-red-700'
                : 'bg-slate-100 border-slate-200 text-slate-700'
            }`}
          >
            <Clock className="w-3.5 h-3.5" />
            <span>{formatTimer(secondsRemaining)}</span>
          </div>
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs font-medium">
            <ShieldCheck className="w-4 h-4" />
            <span>Secured Mode</span>
          </div>
        </div>
      </div>

      {/* Proctoring / Security Alert */}
      {securityNotice && (
        <div className="px-4 py-2 bg-amber-50 border-b border-amber-200 text-amber-800 text-xs flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 flex-shrink-0" />
          <span>{securityNotice}</span>
        </div>
      )}

      {/* Professional Monaco Code Editor */}
      <div
        className="flex-1 bg-[#1e1e1e] overflow-hidden min-h-[280px]"
        onContextMenu={blockClipboard('Right-click')}
        onPasteCapture={blockClipboard('Paste')}
        onCopyCapture={blockClipboard('Copy')}
        onCutCapture={blockClipboard('Cut')}
      >
        <Editor
          height="100%"
          language={(challenge.language || 'python').toLowerCase()}
          theme="vs-dark"
          value={code}
          onChange={(val) => setCode(val ?? '')}
          onMount={handleEditorMount}
          options={{
            minimap: { enabled: false },
            fontSize: 13,
            tabSize: 4,
            insertSpaces: true,
            automaticLayout: true,
            scrollBeyondLastLine: false,
            contextmenu: false,
            wordWrap: 'on',
            padding: { top: 12, bottom: 12 },
          }}
        />
      </div>

      {/* Sandbox Output */}
      {runResult && (
        <div className="border-t border-slate-200 bg-slate-50 p-3.5 max-h-44 overflow-y-auto text-xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-slate-800 flex items-center gap-1.5">
              <Terminal className="w-3.5 h-3.5 text-indigo-600" />
              Sandbox Output ({runResult.sandbox_mode || 'sandbox'})
            </span>
            {typeof runResult.passed === 'number' && (
              <span className={`font-semibold ${runResult.all_passed ? 'text-emerald-600' : 'text-amber-600'}`}>
                {runResult.passed}/{runResult.total} Passed ({runResult.runtime_ms}ms)
              </span>
            )}
          </div>
          {runResult.error && (
            <div className="p-2 rounded bg-red-50 border border-red-200 text-red-700 font-mono">
              {runResult.error}
            </div>
          )}
          {Array.isArray(runResult.results) &&
            runResult.results.map((r: any) => (
              <div
                key={r.case}
                className={`p-2 rounded border flex items-center justify-between ${
                  r.passed ? 'bg-emerald-50 border-emerald-200 text-emerald-800' : 'bg-red-50 border-red-200 text-red-800'
                }`}
              >
                <span className="flex items-center gap-1.5 font-medium">
                  {r.passed ? <CheckCircle2 className="w-3.5 h-3.5" /> : <XCircle className="w-3.5 h-3.5" />}
                  Test {r.case}: {r.passed ? 'Passed' : r.error || `Got ${r.output}, expected ${r.expected}`}
                </span>
              </div>
            ))}
        </div>
      )}

      {/* Action Bar */}
      <div className="px-4 py-3 border-t border-slate-200 bg-white flex items-center justify-between gap-3">
        <span className="text-[11px] text-slate-500">
          Proctoring events: {proctoringEvents.length}
        </span>
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={handleRunTests}
            disabled={isRunning || isSubmitting}
            className="px-4 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-semibold flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5 text-indigo-600" />
            <span>{isRunning ? 'Running...' : 'Run Sample Tests'}</span>
          </button>
          <button
            type="button"
            onClick={handleSubmit}
            disabled={isSubmitting}
            className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
          >
            <Send className="w-3.5 h-3.5" />
            <span>{isSubmitting ? 'Submitting...' : 'Submit Solution'}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
