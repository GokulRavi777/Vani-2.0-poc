import React, { useState } from 'react';
import { Mic, Send, Code2, Bug, CheckSquare, CircleDot, MessageSquare, Layers } from 'lucide-react';
import { CandidateQuestionPayload } from '../types';
import { SecureCodeEditor } from './SecureCodeEditor';

interface QuestionRendererProps {
  sessionId: string;
  question: CandidateQuestionPayload;
  onSubmitAnswer: (questionId: string, flavor: string, candidateResponse: Record<string, any>) => Promise<void>;
  onSubmitCoding: (questionId: string, code: string, sandboxResult: any, proctoringEvents: any[]) => Promise<void>;
}

const VoicePromptBadge: React.FC<{ label?: string }> = ({ label = 'Respond verbally using your microphone' }) => (
  <div className="mt-4 inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-indigo-50 border border-indigo-200 text-xs font-medium text-indigo-700">
    <Mic className="w-3.5 h-3.5" />
    <span>{label}</span>
  </div>
);

export const ConceptualQuestion: React.FC<{ question: CandidateQuestionPayload }> = ({ question }) => (
  <div className="w-full max-w-2xl bg-white rounded-2xl border border-slate-200 shadow-sm p-6 text-left">
    <div className="flex items-center gap-2 text-xs font-semibold text-indigo-600 uppercase tracking-wider mb-2">
      <MessageSquare className="w-4 h-4" />
      <span>Conceptual • {question.topic}</span>
    </div>
    <p className="text-base font-medium text-slate-900 leading-relaxed">
      {question.question_content.prompt_text}
    </p>
    <VoicePromptBadge />
  </div>
);

export const MCQQuestion: React.FC<{
  question: CandidateQuestionPayload;
  onSubmit: (resp: Record<string, any>) => Promise<void>;
}> = ({ question, onSubmit }) => {
  const [selected, setSelected] = useState<string>('');
  const [submitting, setSubmitting] = useState(false);
  const options = question.question_content.options || [];

  const handleSubmit = async () => {
    if (!selected || submitting) return;
    setSubmitting(true);
    try {
      await onSubmit({ selected_option_id: selected });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="w-full max-w-2xl bg-white rounded-2xl border border-slate-200 shadow-sm p-6 text-left">
      <div className="flex items-center gap-2 text-xs font-semibold text-indigo-600 uppercase tracking-wider mb-2">
        <CircleDot className="w-4 h-4" />
        <span>Single Choice (MCQ) • {question.topic}</span>
      </div>
      <p className="text-base font-medium text-slate-900 mb-4">{question.question_content.prompt_text}</p>
      <div className="space-y-2.5">
        {options.map((opt) => (
          <label
            key={opt.option_id}
            className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition ${
              selected === opt.option_id
                ? 'border-indigo-500 bg-indigo-50/60'
                : 'border-slate-200 hover:bg-slate-50'
            }`}
          >
            <input
              type="radio"
              name={`mcq_${question.question_id}`}
              value={opt.option_id}
              checked={selected === opt.option_id}
              onChange={() => setSelected(opt.option_id)}
              className="mt-1 accent-indigo-600"
            />
            <span className="text-sm text-slate-800">{opt.text}</span>
          </label>
        ))}
      </div>
      <div className="mt-5 flex justify-end">
        <button
          onClick={handleSubmit}
          disabled={!selected || submitting}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-sm font-semibold transition cursor-pointer"
        >
          <Send className="w-4 h-4" />
          <span>{submitting ? 'Submitting...' : 'Submit Answer'}</span>
        </button>
      </div>
    </div>
  );
};

export const MSQQuestion: React.FC<{
  question: CandidateQuestionPayload;
  onSubmit: (resp: Record<string, any>) => Promise<void>;
}> = ({ question, onSubmit }) => {
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const options = question.question_content.options || [];

  const toggle = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleSubmit = async () => {
    if (selectedIds.length === 0 || submitting) return;
    setSubmitting(true);
    try {
      await onSubmit({ selected_option_ids: selectedIds });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="w-full max-w-2xl bg-white rounded-2xl border border-slate-200 shadow-sm p-6 text-left">
      <div className="flex items-center gap-2 text-xs font-semibold text-indigo-600 uppercase tracking-wider mb-2">
        <CheckSquare className="w-4 h-4" />
        <span>Multiple Select (MSQ) • {question.topic}</span>
      </div>
      <p className="text-base font-medium text-slate-900 mb-4">{question.question_content.prompt_text}</p>
      <div className="space-y-2.5">
        {options.map((opt) => {
          const checked = selectedIds.includes(opt.option_id);
          return (
            <label
              key={opt.option_id}
              className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition ${
                checked ? 'border-indigo-500 bg-indigo-50/60' : 'border-slate-200 hover:bg-slate-50'
              }`}
            >
              <input
                type="checkbox"
                checked={checked}
                onChange={() => toggle(opt.option_id)}
                className="mt-1 accent-indigo-600"
              />
              <span className="text-sm text-slate-800">{opt.text}</span>
            </label>
          );
        })}
      </div>
      <div className="mt-5 flex justify-end">
        <button
          onClick={handleSubmit}
          disabled={selectedIds.length === 0 || submitting}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-sm font-semibold transition cursor-pointer"
        >
          <Send className="w-4 h-4" />
          <span>{submitting ? 'Submitting...' : 'Submit Selections'}</span>
        </button>
      </div>
    </div>
  );
};

export const OutputPredictionQuestion: React.FC<{
  question: CandidateQuestionPayload;
  onSubmit: (resp: Record<string, any>) => Promise<void>;
}> = ({ question, onSubmit }) => {
  const [output, setOutput] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async () => {
    if (!output.trim() || submitting) return;
    setSubmitting(true);
    try {
      await onSubmit({ predicted_output: output });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="w-full max-w-2xl bg-white rounded-2xl border border-slate-200 shadow-sm p-6 text-left">
      <div className="flex items-center gap-2 text-xs font-semibold text-indigo-600 uppercase tracking-wider mb-2">
        <Code2 className="w-4 h-4" />
        <span>Output Prediction • {question.topic}</span>
      </div>
      <p className="text-base font-medium text-slate-900 mb-3">{question.question_content.prompt_text}</p>
      <pre className="bg-slate-900 text-slate-100 rounded-xl p-4 text-xs font-mono overflow-x-auto mb-4">
        <code>{question.question_content.code_snippet}</code>
      </pre>
      <label className="block text-xs font-semibold text-slate-700 mb-1.5">Predicted Output</label>
      <textarea
        rows={3}
        value={output}
        onChange={(e) => setOutput(e.target.value)}
        placeholder="Enter exact expected output..."
        className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-indigo-500"
      />
      <div className="mt-4 flex justify-end">
        <button
          onClick={handleSubmit}
          disabled={!output.trim() || submitting}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-sm font-semibold transition cursor-pointer"
        >
          <Send className="w-4 h-4" />
          <span>{submitting ? 'Submitting...' : 'Submit Output'}</span>
        </button>
      </div>
    </div>
  );
};

export const DebuggingQuestion: React.FC<{ question: CandidateQuestionPayload }> = ({ question }) => (
  <div className="w-full max-w-2xl bg-white rounded-2xl border border-slate-200 shadow-sm p-6 text-left">
    <div className="flex items-center gap-2 text-xs font-semibold text-amber-600 uppercase tracking-wider mb-2">
      <Bug className="w-4 h-4" />
      <span>Debugging • {question.topic}</span>
    </div>
    <p className="text-base font-medium text-slate-900 mb-3">{question.question_content.prompt_text}</p>
    {question.question_content.symptom_description && (
      <p className="text-xs text-slate-600 mb-3">
        Symptom: {question.question_content.symptom_description}
      </p>
    )}
    <pre className="bg-slate-900 text-slate-100 rounded-xl p-4 text-xs font-mono overflow-x-auto">
      <code>{question.question_content.buggy_code}</code>
    </pre>
    <VoicePromptBadge label="Explain the bug and fix verbally" />
  </div>
);

export const ScenarioQuestion: React.FC<{ question: CandidateQuestionPayload }> = ({ question }) => (
  <div className="w-full max-w-2xl bg-white rounded-2xl border border-slate-200 shadow-sm p-6 text-left">
    <div className="flex items-center gap-2 text-xs font-semibold text-emerald-600 uppercase tracking-wider mb-2">
      <Layers className="w-4 h-4" />
      <span>Scenario-Based • {question.topic}</span>
    </div>
    {question.question_content.scenario_context && (
      <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5 text-sm text-slate-700 mb-3">
        {question.question_content.scenario_context}
      </div>
    )}
    <p className="text-base font-medium text-slate-900">{question.question_content.prompt_text}</p>
    <VoicePromptBadge />
  </div>
);

export const PracticalCodingQuestion: React.FC<{
  sessionId: string;
  question: CandidateQuestionPayload;
  onSubmitCoding: (questionId: string, code: string, sandboxResult: any, proctoringEvents: any[]) => Promise<void>;
}> = ({ sessionId, question, onSubmitCoding }) => {
  const c = question.question_content;
  if (c.workspace_url) {
    return (
      <iframe
        src={c.workspace_url}
        title={c.problem_title || 'Coding Challenge'}
        className="w-full h-full border-0 rounded-2xl shadow-sm bg-slate-950 min-h-[480px]"
        allow="clipboard-read; clipboard-write"
      />
    );
  }
  return (
    <SecureCodeEditor
      key={question.question_id}
      sessionId={sessionId}
      questionId={question.question_id}
      challenge={{
        problem_title: c.problem_title || 'Coding Challenge',
        problem_statement: c.problem_statement || '',
        language: c.language || 'python',
        function_name: c.function_name || 'solve',
        starter_code: c.starter_code || '',
        sample_tests: c.sample_tests || [],
      }}
      onSubmitted={(code: string, sandboxResult: any, proctoringEvents: any[]) =>
        onSubmitCoding(question.question_id, code, sandboxResult, proctoringEvents)
      }
    />
  );
};

export const QuestionRenderer: React.FC<QuestionRendererProps> = ({
  sessionId,
  question,
  onSubmitAnswer,
  onSubmitCoding,
}) => {
  switch (question.flavor) {
    case 'conceptual':
      return <ConceptualQuestion question={question} />;
    case 'mcq':
      return (
        <MCQQuestion
          key={question.question_id}
          question={question}
          onSubmit={(resp) => onSubmitAnswer(question.question_id, 'mcq', resp)}
        />
      );
    case 'msq':
      return (
        <MSQQuestion
          key={question.question_id}
          question={question}
          onSubmit={(resp) => onSubmitAnswer(question.question_id, 'msq', resp)}
        />
      );
    case 'output_prediction':
      return (
        <OutputPredictionQuestion
          key={question.question_id}
          question={question}
          onSubmit={(resp) => onSubmitAnswer(question.question_id, 'output_prediction', resp)}
        />
      );
    case 'debugging':
      return <DebuggingQuestion question={question} />;
    case 'practical_coding':
      return (
        <PracticalCodingQuestion
          sessionId={sessionId}
          question={question}
          onSubmitCoding={onSubmitCoding}
        />
      );
    case 'scenario_based':
      return <ScenarioQuestion question={question} />;
    default:
      return <ConceptualQuestion question={question} />;
  }
};

export default QuestionRenderer;
