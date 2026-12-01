import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  FilePenLine,
  FileText,
  LoaderCircle,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from 'lucide-react';
import { api } from './api';
import type { Policy, PolicyPreview, Rule, Settings } from './types';
import './rulebook-document.css';

const EXAMPLE_RULEBOOK = `# Team document standard
Pass threshold: 85%

- Must include a section named "Purpose".
- Must include a section named "Scope".
- Must include the phrase "Owner:".
- Must include a section named "Procedure".
- Must contain at least 120 words.
- Critical: Must not contain the phrase "TBD".
`;
const DEFAULT_FORMATS = ['pdf', 'docx', 'pptx', 'xlsx', 'txt', 'md', 'csv', 'json', 'html'];

function downloadText(text: string, filename: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function readableRule(rule: Rule): string {
  const value = JSON.stringify(rule.value);
  const sentence = {
    required_section: `Must include a section named ${value}.`,
    required_text: `Must include the phrase ${value}.`,
    forbidden_text: `Must not contain the phrase ${value}.`,
    min_words: `Must contain at least ${rule.value} words.`,
    pattern: `Must match the text pattern ${value}.`,
    ai_review: rule.value,
  }[rule.kind];
  return `- ${rule.critical ? 'Critical: ' : ''}${sentence}`;
}

function readablePolicy(policy: Policy): string {
  return `# ${policy.name}\nPass threshold: ${policy.threshold}%\n\n${policy.rules
    .filter((rule) => rule.enabled)
    .map(readableRule)
    .join('\n')}`;
}

function ActivationDialog({
  name,
  busy,
  onClose,
  onActivate,
}: {
  name: string;
  busy: boolean;
  onClose: () => void;
  onActivate: () => void;
}) {
  const dialog = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  const busyRef = useRef(busy);
  closeRef.current = onClose;
  busyRef.current = busy;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialog.current?.querySelector<HTMLElement>('.button-secondary')?.focus();
    const handle = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busyRef.current) closeRef.current();
      if (event.key !== 'Tab') return;
      const controls = dialog.current?.querySelectorAll<HTMLElement>(
        'button:not(:disabled), [tabindex="0"]',
      );
      if (!controls?.length) {
        event.preventDefault();
        return;
      }
      const first = controls[0],
        last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', handle);
    return () => {
      document.removeEventListener('keydown', handle);
      document.body.style.overflow = previousOverflow;
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onClose();
      }}
    >
      <div
        ref={dialog}
        className="modal rb-activation-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="rb-activate-title"
        aria-describedby="rb-activate-description"
      >
        <div className="modal-heading">
          <div className="rb-dialog-icon">
            <ShieldCheck size={25} />
          </div>
          <button
            className="icon-button"
            aria-label="Close confirmation"
            disabled={busy}
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </div>
        <h2 id="rb-activate-title">Make this your active rulebook?</h2>
        <p id="rb-activate-description">
          “{name}” will replace the current standard. All documents will need a new review.
          Documents in the knowledge base will be removed from search until they pass the new rules
          and are added again. Your document text stays intact.
        </p>
        <div className="modal-actions">
          <button className="button button-secondary" disabled={busy} onClick={onClose}>
            Keep reviewing
          </button>
          <button className="button button-primary" disabled={busy} onClick={onActivate}>
            {busy ? <LoaderCircle className="spin" size={16} /> : <Check size={16} />}{' '}
            {busy ? 'Activating…' : 'Activate rulebook'}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function Rulebook({
  policy,
  settings,
  onSaved,
  onError,
  onDirty,
}: {
  policy: Policy;
  settings: Settings | null;
  onSaved: (policy: Policy) => void;
  onError: (error: unknown) => void;
  onDirty: (dirty: boolean) => void;
}) {
  const [mode, setMode] = useState<'active' | 'write' | 'preview'>('active');
  const [text, setText] = useState('');
  const [preview, setPreview] = useState<PolicyPreview | null>(null);
  const [busy, setBusy] = useState<'upload' | 'preview' | 'activate' | ''>('');
  const [error, setError] = useState('');
  const [dragging, setDragging] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const busyRef = useRef(false);
  const dirty = mode === 'preview' || (mode === 'write' && Boolean(text.trim()));
  const maxSize = settings?.max_upload_mb || 15;
  const formats = settings?.supported_formats || DEFAULT_FORMATS;
  const currentSource = policy.source_document;
  const currentText = currentSource?.text || readablePolicy(policy);
  const currentRules = policy.rules.filter((rule) => rule.enabled);

  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [dirty, onDirty]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  useEffect(() => {
    if (mode === 'write') editor.current?.focus();
  }, [mode]);

  const showError = (err: unknown) => {
    setError(
      err instanceof Error
        ? err.message
        : 'The rules document could not be read. Please try again.',
    );
    onError(err);
  };
  const goBack = () => {
    if (busy) return;
    if (dirty && !window.confirm('Discard this draft and keep your current rulebook?')) return;
    setMode('active');
    setPreview(null);
    setText('');
    setError('');
  };
  const upload = async (file: File) => {
    if (busyRef.current) return;
    if (file.size > maxSize * 1024 * 1024) {
      setError(`Choose a rules document smaller than ${maxSize} MB.`);
      return;
    }
    busyRef.current = true;
    setBusy('upload');
    setError('');
    try {
      const next = await api.previewRulebookUpload(file);
      setPreview(next);
      setMode('preview');
    } catch (err) {
      showError(err);
    } finally {
      busyRef.current = false;
      setBusy('');
      if (input.current) input.current.value = '';
    }
  };
  const previewText = async () => {
    if (busyRef.current || !text.trim()) return;
    busyRef.current = true;
    setBusy('preview');
    setError('');
    try {
      const next = await api.previewRulebookText(text);
      setPreview(next);
      setMode('preview');
    } catch (err) {
      showError(err);
    } finally {
      busyRef.current = false;
      setBusy('');
    }
  };
  const activate = async () => {
    if (!preview || busyRef.current) return;
    busyRef.current = true;
    setBusy('activate');
    setError('');
    try {
      const next = await api.activateRulebook(preview.id);
      setConfirming(false);
      setPreview(null);
      setMode('active');
      setText('');
      onDirty(false);
      onSaved(next);
    } catch (err) {
      setConfirming(false);
      showError(err);
    } finally {
      busyRef.current = false;
      setBusy('');
    }
  };
  const pickFile = () => input.current?.click();
  const beginWriting = () => {
    setMode('write');
    setText('');
    setError('');
  };

  return (
    <div className="rb-document-workspace">
      <input
        ref={input}
        type="file"
        className="visually-hidden"
        tabIndex={-1}
        accept=".pdf,.docx,.pptx,.xlsx,.txt,.md,.csv,.json,.html,.htm"
        aria-label="Upload rules document file"
        disabled={Boolean(busy)}
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) void upload(file);
        }}
      />
      {mode !== 'active' && (
        <button className="back-link" onClick={goBack} disabled={Boolean(busy)}>
          <ArrowLeft size={15} />
          Back to active rulebook
        </button>
      )}
      <div className="page-heading">
        <div>
          <div className="eyebrow">YOUR DOCUMENT IS THE STANDARD</div>
          <h1>
            {mode === 'write'
              ? 'Write your rules document.'
              : mode === 'preview'
                ? 'Review your rules document.'
                : 'The rulebook.'}
          </h1>
          <p className="page-description">
            {mode === 'write'
              ? 'Write your requirements in plain language. One document. One clear standard.'
              : mode === 'preview'
                ? 'Check the source and its requirements before making it your active standard.'
                : 'Upload the document that defines your rules. We’ll use it to review everything that follows.'}
          </p>
        </div>
        {mode === 'active' && (
          <span className="rb-active-version">
            <span />
            Version {policy.revision} active
          </span>
        )}
        {mode === 'preview' && <span className="pill pill-amber">Preview · not active yet</span>}
      </div>

      {error && (
        <div className="notice notice-warning" role="alert">
          <AlertTriangle size={18} />
          <span>{error}</span>
        </div>
      )}

      {mode === 'active' && (
        <>
          <section
            className={`rb-intake ${dragging ? 'rb-dragging' : ''}`}
            aria-label="Upload a rules document"
            onDragOver={(event) => {
              event.preventDefault();
              if (!busy) setDragging(true);
            }}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null))
                setDragging(false);
            }}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              const file = event.dataTransfer.files[0];
              if (file && !busy) void upload(file);
            }}
          >
            <div className="rb-intake-art" aria-hidden="true">
              <div className="rb-paper-back" />
              <div className="rb-paper-front">
                <FileText size={27} />
                <i />
                <i />
                <i />
                <span>
                  <ShieldCheck size={21} />
                </span>
              </div>
            </div>
            <div className="rb-intake-copy">
              <div className="rb-small-label">A SIMPLER WAY TO SET YOUR STANDARD</div>
              <h2>
                Bring the rules.
                <br />
                <span>Leave the forms behind.</span>
              </h2>
              <p>
                Drop a policy, guideline, checklist, or brief here. Your uploaded document becomes
                the source for every review.
              </p>
              <div className="rb-intake-actions">
                <button
                  className="button button-primary"
                  onClick={pickFile}
                  disabled={Boolean(busy)}
                >
                  {busy === 'upload' ? (
                    <LoaderCircle className="spin" size={17} />
                  ) : (
                    <Upload size={17} />
                  )}
                  {busy === 'upload' ? 'Reading document…' : 'Upload rules document'}
                </button>
                <button
                  className="button button-secondary"
                  onClick={beginWriting}
                  disabled={Boolean(busy)}
                >
                  <FilePenLine size={17} />
                  Create a rules document
                </button>
              </div>
              <p className="rb-file-support">
                PDF, Word, PowerPoint, Excel, text & more · up to {maxSize} MB
              </p>
            </div>
          </section>
          <div className="rb-intake-bottom">
            <span>
              <ShieldCheck size={15} />
              Your current rulebook stays active until you approve its replacement.
            </span>
            <button
              className="rb-text-action"
              onClick={() => downloadText(EXAMPLE_RULEBOOK, 'example-rulebook.md')}
            >
              <ArrowDownToLine size={15} />
              Download example rulebook
            </button>
          </div>
          <section className="rb-active-document" aria-labelledby="rb-active-title">
            <div className="rb-section-heading">
              <div>
                <div className="rb-small-label">CURRENT STANDARD</div>
                <h2 id="rb-active-title">{currentSource?.title || policy.name}</h2>
                <p>
                  {currentSource
                    ? 'This source document governs your document reviews.'
                    : 'Your existing standard is still active. Upload a document whenever you’re ready to replace it.'}
                </p>
              </div>
              <button
                className="button button-secondary button-small"
                onClick={() => downloadText(currentText, 'current-rulebook.txt')}
              >
                <ArrowDownToLine size={15} />
                Download text
              </button>
            </div>
            <div className="rb-source-strip">
              <span>
                <FileText size={15} />
                {currentSource
                  ? currentSource.filename || 'Written in PIvotAI'
                  : 'Existing standard · readable summary'}
              </span>
              <span>{currentRules.length} active requirements</span>
              <span>{policy.threshold}% pass threshold</span>
              <span>Version {policy.revision}</span>
            </div>
            <div className="rb-document-paper">
              <div className="rb-paper-caption">
                <BookOpen size={16} />
                <span>RULES DOCUMENT</span>
                <span className="rb-read-only">Read only</span>
              </div>
              <pre className="rb-source-text" aria-label="Active rules document">
                {currentText}
              </pre>
            </div>
            {currentRules.some((rule) => rule.kind === 'ai_review') && (
              <div className={`notice ${settings?.ai_enabled ? '' : 'notice-warning'}`}>
                <Sparkles size={17} />
                <span>
                  {settings?.ai_enabled
                    ? 'Meaning-based requirements are assessed by your configured AI provider. Review findings and evidence before approving content.'
                    : 'This standard includes meaning-based requirements. Configure AI in Settings to evaluate them; unverified requirements block ingestion.'}
                </span>
              </div>
            )}
          </section>
          <div className="rb-format-note">
            <FileText size={16} />
            <p>
              Supported:{' '}
              {formats.map((format) => format.replace(/^\./, '').toUpperCase()).join(', ')}. Scanned
              documents need OCR first. The full extracted text is kept as your source; original
              page layout is not preserved.
            </p>
          </div>
        </>
      )}

      {mode === 'write' && (
        <section className="rb-compose" aria-labelledby="rb-compose-title">
          <div className="rb-compose-toolbar">
            <span>
              <FilePenLine size={18} />
              <strong id="rb-compose-title">A blank page for your standard</strong>
            </span>
            <span>The first heading becomes the title</span>
          </div>
          <textarea
            ref={editor}
            className="rb-writing-surface"
            aria-label="Rules document content"
            value={text}
            disabled={Boolean(busy)}
            onChange={(event) => setText(event.target.value)}
            maxLength={200000}
            placeholder={
              '# Our document standard\n\nWrite the requirements your documents should follow.\n\nFor example:\nPass threshold: 85%\nMust include a section named "Purpose".\nMust contain at least 120 words.\nMust not contain the phrase "TBD".'
            }
          />
          <div className="rb-compose-footer">
            <span>
              {text.trim() ? text.trim().split(/\s+/).length.toLocaleString() : 0} words ·{' '}
              {text.length.toLocaleString()} / 200,000 characters
            </span>
            <button
              className="button button-primary"
              disabled={!text.trim() || Boolean(busy)}
              onClick={() => void previewText()}
            >
              {busy === 'preview' ? (
                <LoaderCircle className="spin" size={16} />
              ) : (
                <ArrowRight size={16} />
              )}
              {busy === 'preview' ? 'Preparing preview…' : 'Preview rules document'}
            </button>
          </div>
          <div className="rb-writing-help">
            <BookOpen size={17} />
            <p>
              Describe the standard in your document, including a passing score if you want to
              change it. Clear text requirements work locally. Requirements that need an
              understanding of meaning use AI and remain unverified until a provider is configured.
            </p>
          </div>
        </section>
      )}

      {mode === 'preview' && preview && (
        <>
          <section className="rb-preview-overview">
            <div className="rb-preview-symbol">
              <FileText size={24} />
            </div>
            <div>
              <h2>{preview.name}</h2>
              <p>
                {preview.source_document.filename || 'Written in PIvotAI'} ·{' '}
                {preview.source_document.word_count.toLocaleString()} words
              </p>
            </div>
            <div className="rb-preview-facts">
              <span>
                <strong>{preview.rules.filter((rule) => rule.enabled).length}</strong> requirements
              </span>
              <span>
                <strong>{preview.threshold}%</strong> pass threshold
              </span>
            </div>
          </section>
          {preview.requires_ai && (
            <div className={`notice ${settings?.ai_enabled ? '' : 'notice-warning'}`}>
              <Sparkles size={18} />
              <div>
                <strong>
                  {settings?.ai_enabled
                    ? 'Some requirements need AI assessment.'
                    : 'AI is needed to assess some requirements.'}
                </strong>
                <p>
                  {settings?.ai_enabled
                    ? 'Your configured provider will use this source document when reviewing submitted content. AI findings still need your judgment.'
                    : 'You can save this rulebook now, but meaning-based requirements will stay unverified until an AI provider is configured. Documents cannot enter the knowledge base with unverified checks.'}
                </p>
              </div>
            </div>
          )}
          {[...new Set(preview.warnings)].map((warning, index) => (
            <div className="notice" key={index}>
              <AlertTriangle size={17} />
              <span>{warning}</span>
            </div>
          ))}
          <section className="rb-document-paper rb-preview-paper">
            <div className="rb-paper-caption">
              <BookOpen size={16} />
              <span>YOUR SOURCE DOCUMENT</span>
              <span className="rb-read-only">Read only preview</span>
            </div>
            <pre className="rb-source-text" aria-label="Preview rules document">
              {preview.source_document.text}
            </pre>
          </section>
          <details className="rb-check-explanation">
            <summary>
              <span>
                <ShieldCheck size={17} />
                How your document will be checked
              </span>
              <ChevronDown size={17} />
            </summary>
            <p>
              These checks come from your document. Change the source document to change the
              requirements.
            </p>
            <ol>
              {preview.rules
                .filter((rule) => rule.enabled)
                .map((rule) => (
                  <li key={rule.id}>
                    <div>
                      <strong>{rule.name}</strong>
                      <span>
                        {rule.kind === 'ai_review' ? 'AI assessment' : 'Text check'}
                        {rule.critical ? ' · Must pass' : ''}
                      </span>
                    </div>
                    <p>{rule.description || rule.value}</p>
                  </li>
                ))}
            </ol>
          </details>
          <div className="rb-preview-actions">
            <div>
              <CheckCircle2 size={20} />
              <p>
                Ready to make this your standard?
                <span>Your current rulebook remains active until you confirm.</span>
              </p>
            </div>
            <div className="rb-preview-buttons">
              {!preview.source_document.filename && (
                <button
                  className="button button-secondary"
                  disabled={Boolean(busy)}
                  onClick={() => {
                    setText(preview.source_document.text);
                    setPreview(null);
                    setMode('write');
                    setError('');
                  }}
                >
                  <FilePenLine size={16} />
                  Continue writing
                </button>
              )}
              <button
                className="button button-primary"
                disabled={Boolean(busy)}
                onClick={() => setConfirming(true)}
              >
                <ShieldCheck size={17} />
                Use this rulebook
                <ArrowRight size={16} />
              </button>
            </div>
          </div>
        </>
      )}
      {confirming && preview && (
        <ActivationDialog
          name={preview.name}
          busy={busy === 'activate'}
          onClose={() => setConfirming(false)}
          onActivate={() => void activate()}
        />
      )}
    </div>
  );
}
