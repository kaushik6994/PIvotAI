import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import {
  Activity as ActivityIcon,
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Check,
  CheckCheck,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Clock3,
  Database,
  FileCheck2,
  FilePlus2,
  FileSearch,
  FileText,
  FolderOpen,
  LayoutDashboard,
  LoaderCircle,
  LockKeyhole,
  LogOut,
  Menu,
  MoreHorizontal,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Upload,
  WandSparkles,
  X,
  XCircle,
  AlertCircle,
  CircleDashed,
  Layers3,
  RefreshCw,
  KeyRound,
  ExternalLink,
} from 'lucide-react';
import { api, ApiError, getAccessKey, setAccessKey } from './api';
import type {
  Activity,
  AIConnection,
  DocumentRecord,
  Evaluation,
  Library,
  Policy,
  SearchResponse,
  Settings,
  Suggestion,
} from './types';
import Rulebook from './Rulebook';

type Page = 'overview' | 'documents' | 'rulebook' | 'knowledge' | 'activity' | 'settings';
type Toast = { message: string; error: boolean };
const pageNames: Record<Page, string> = {
  overview: 'Overview',
  documents: 'Documents',
  rulebook: 'Rulebook',
  knowledge: 'Knowledge base',
  activity: 'Activity',
  settings: 'Settings',
};
const navItems = [
  { id: 'overview', icon: LayoutDashboard },
  { id: 'documents', icon: FileText },
  { id: 'rulebook', icon: SlidersHorizontal },
  { id: 'knowledge', icon: Database },
  { id: 'activity', icon: ActivityIcon },
] as const;
const statusLabels = {
  draft: 'Not reviewed',
  awaiting_review: 'Review incomplete',
  needs_changes: 'Needs attention',
  ready: 'Ready to add',
  ingested: 'In knowledge base',
};
const dateLabel = (value: string) =>
  new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
const timeLabel = (value: string) =>
  new Date(value).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
const number = (value: number) => value.toLocaleString();
const reviewIncomplete = (evaluation: Evaluation | null) =>
  Boolean(
    evaluation &&
      (evaluation.status === 'incomplete' ||
        evaluation.results.some((rule) => rule.status === 'unverified')),
  );
const documentStatus = (doc: DocumentRecord): DocumentRecord['status'] =>
  reviewIncomplete(doc.evaluation) ? 'awaiting_review' : doc.status;

function Brand() {
  return (
    <div className="brand">
      <div className="brand-symbol">
        <Layers3 size={23} strokeWidth={2.4} />
      </div>
      <span>
        pivot<span className="brand-ai">AI</span>
        <span className="brand-dot">.</span>
      </span>
    </div>
  );
}
function Spinner({ label = 'Working…' }: { label?: string }) {
  return (
    <>
      <LoaderCircle className="spin" size={16} />
      <span>{label}</span>
    </>
  );
}
function Status({ status }: { status: DocumentRecord['status'] }) {
  return (
    <span className={`status status-${status}`}>
      <span className="status-dot" />
      {statusLabels[status]}
    </span>
  );
}
function Empty({
  icon,
  title,
  children,
  action,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <div className="empty-icon">{icon}</div>
      <h3>{title}</h3>
      <p>{children}</p>
      {action}
    </div>
  );
}
function Modal({
  title,
  children,
  onClose,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  const root = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const node = root.current;
    (
      node?.querySelector<HTMLElement>('input,textarea') ||
      node?.querySelector<HTMLElement>('button')
    )?.focus();
    const handle = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeRef.current();
      if (e.key === 'Tab' && node) {
        const list = [
          ...node.querySelectorAll<HTMLElement>(
            'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), [tabindex="0"]',
          ),
        ];
        const first = list[0],
          last = list[list.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener('keydown', handle);
    return () => {
      document.removeEventListener('keydown', handle);
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={root}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`modal ${wide ? 'modal-wide' : ''}`}
      >
        <div className="modal-heading">
          <h2>{title}</h2>
          <button className="icon-button" onClick={onClose} aria-label="Close dialog">
            <X size={20} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

export default function App() {
  const [page, setPage] = useState<Page>('overview');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [library, setLibrary] = useState<Library>({
    document_count: 0,
    chunk_count: 0,
    documents: [],
  });
  const [settings, setSettings] = useState<Settings | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [busy, setBusy] = useState('');
  const [toast, setToast] = useState<Toast | null>(null);
  const [mobileMenu, setMobileMenu] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [authOpen, setAuthOpen] = useState(false);
  const [editorDirty, setEditorDirty] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const notify = useCallback((message: string, error = false) => setToast({ message, error }), []);
  const handleError = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 401) setAuthOpen(true);
      notify(
        error instanceof Error ? error.message : 'Something went wrong. Please try again.',
        true,
      );
    },
    [notify],
  );
  const refresh = useCallback(async () => {
    const [docs, nextPolicy, events, nextLibrary] = await Promise.all([
      api.documents(),
      api.policy(),
      api.activity(),
      api.library(),
    ]);
    setDocuments(docs);
    setPolicy(nextPolicy);
    setActivity(events);
    setLibrary(nextLibrary);
    setLoadError('');
  }, []);
  const initialize = useCallback(async () => {
    setLoading(true);
    try {
      const nextSettings = await api.settings();
      setSettings(nextSettings);
      if (nextSettings.auth_required && !getAccessKey()) {
        setAuthOpen(true);
        return;
      }
      await refresh();
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : 'Could not load your workspace.');
      if (error instanceof ApiError && error.status === 401) setAuthOpen(true);
    } finally {
      setLoading(false);
    }
  }, [refresh]);
  useEffect(() => {
    void initialize();
  }, [initialize]);
  useEffect(() => {
    if (toast) {
      const timer = window.setTimeout(() => setToast(null), toast.error ? 9000 : 4500);
      return () => window.clearTimeout(timer);
    }
  }, [toast]);
  const navigate = (next: Page, id: string | null = null) => {
    if (editorDirty && !window.confirm('You have unsaved changes. Leave without saving?')) return;
    setEditorDirty(false);
    setPage(next);
    setSelectedId(id);
    setMobileMenu(false);
    window.scrollTo({ top: 0, behavior: 'instant' });
  };
  const openDocument = (doc: DocumentRecord) => navigate('documents', doc.id);
  const upload = async (file: File) => {
    if (busy) return;
    if (file.size > (settings?.max_upload_mb || 15) * 1024 * 1024) {
      notify(`Please choose a file smaller than ${settings?.max_upload_mb || 15} MB.`, true);
      return;
    }
    setBusy('upload');
    try {
      const doc = await api.upload(file);
      await refresh();
      navigate('documents', doc.id);
      notify('Document uploaded. Run a review to see how it matches your rules.');
    } catch (error) {
      handleError(error);
    } finally {
      setBusy('');
      if (fileInput.current) fileInput.current.value = '';
    }
  };
  const loadDemo = async () => {
    setBusy('demo');
    try {
      const doc = await api.demo();
      await refresh();
      navigate('documents', doc.id);
      notify('Sample document loaded. Explore its review, or try editing it.');
    } catch (error) {
      handleError(error);
    } finally {
      setBusy('');
    }
  };
  const selected = documents.find((doc) => doc.id === selectedId);
  const documentUpdated = async (doc: DocumentRecord, message: string) => {
    setDocuments((items) => items.map((item) => (item.id === doc.id ? doc : item)));
    await refresh();
    notify(message);
  };
  const chooseFile = () => fileInput.current?.click();
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      {mobileMenu && (
        <button
          className="sidebar-overlay"
          aria-label="Close navigation"
          onClick={() => setMobileMenu(false)}
        />
      )}
      <aside className={`sidebar ${mobileMenu ? 'is-open' : ''}`}>
        <button
          className="brand-button"
          onClick={() => navigate('overview')}
          aria-label="PIvotAI overview"
        >
          <Brand />
        </button>
        <div className="workspace-switch">
          <div className="workspace-avatar">P</div>
          <div>
            <strong>My workspace</strong>
            <span>Knowledge quality</span>
          </div>
        </div>
        <div className="nav-caption">WORKSPACE</div>
        <nav aria-label="Main navigation">
          {navItems.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${page === item.id ? 'active' : ''}`}
              onClick={() => navigate(item.id)}
              aria-current={page === item.id ? 'page' : undefined}
            >
              <item.icon size={19} strokeWidth={1.7} />
              <span>{pageNames[item.id]}</span>
              {item.id === 'documents' && documents.length > 0 && (
                <span className="nav-count">{documents.length}</span>
              )}
              {item.id === 'knowledge' && library.document_count > 0 && (
                <span className="nav-count">{library.document_count}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-note">
            <div className="sidebar-note-icon">
              <ShieldCheck size={21} />
            </div>
            <h3>Quality is a habit.</h3>
            <p>Set your standard. Make every document live up to it.</p>
            <button onClick={() => navigate('rulebook')}>
              Explore your rulebook <ArrowUpRight size={15} />
            </button>
          </div>
          <button
            className={`nav-item ${page === 'settings' ? 'active' : ''}`}
            onClick={() => navigate('settings')}
          >
            <Settings2 size={19} strokeWidth={1.7} />
            <span>Settings</span>
          </button>
          <button className="nav-item" onClick={() => setShowHelp(true)}>
            <CircleHelp size={19} strokeWidth={1.7} />
            <span>Quick guide</span>
            <ArrowUpRight size={14} />
          </button>
          <div className="sidebar-footer">
            <span className="status-dot" /> Built for better knowledge<span>v1.0</span>
          </div>
        </div>
      </aside>
      <div className="workspace-shell">
        <header className="topbar">
          <div className="breadcrumb">
            <button
              className="icon-button mobile-menu"
              aria-label="Open navigation"
              onClick={() => setMobileMenu(true)}
            >
              <Menu size={21} />
            </button>
            <span className="breadcrumb-workspace">Workspace</span>
            <ChevronRight size={14} />
            <span>{pageNames[page]}</span>
            {selected && (
              <>
                <ChevronRight size={14} />
                <span className="breadcrumb-document">Document review</span>
              </>
            )}
          </div>
          <div className="topbar-right">
            <span className="environment-chip">
              <span className="status-dot" />
              {settings?.mode === 'production' ? 'Shared workspace' : 'Local workspace'}
            </span>
            <button
              className="topbar-key icon-button"
              aria-label="Manage workspace access"
              onClick={() => (settings?.auth_required ? setAuthOpen(true) : navigate('settings'))}
            >
              <SettingsIcon settings={settings} />
            </button>
            <div className="workspace-initial" aria-label="Personal workspace">
              P
            </div>
          </div>
        </header>
        <main id="main-content">
          {loading ? (
            <div className="loading-page">
              <div className="brand-symbol">
                <Layers3 size={25} />
              </div>
              <h2>Opening your workspace</h2>
              <p>Good knowledge starts here.</p>
              <LoaderCircle className="spin" size={22} />
            </div>
          ) : loadError ? (
            <div className="page-content">
              <Empty
                icon={<AlertCircle size={27} />}
                title="Let's reconnect your workspace"
                action={
                  <button className="button button-primary" onClick={() => void initialize()}>
                    <RefreshCw size={16} />
                    Try again
                  </button>
                }
              >
                {loadError}
              </Empty>
            </div>
          ) : selected && page === 'documents' ? (
            <DocumentEditor
              key={selected.id}
              doc={selected}
              policy={policy}
              settings={settings}
              onBack={() => navigate('documents')}
              onUpdated={documentUpdated}
              onError={handleError}
              onDirty={setEditorDirty}
              onSettings={() => navigate('settings')}
              onDeleted={async () => {
                setEditorDirty(false);
                setSelectedId(null);
                await refresh();
                notify('Document deleted from the workspace and knowledge base.');
              }}
            />
          ) : (
            <div className="page-content">
              {page === 'overview' && (
                <Overview
                  documents={documents}
                  activity={activity}
                  library={library}
                  policy={policy}
                  settings={settings}
                  onUpload={chooseFile}
                  onDrop={upload}
                  onDemo={loadDemo}
                  onDocument={openDocument}
                  onNavigate={navigate}
                  busy={busy}
                />
              )}
              {page === 'documents' && (
                <DocumentsPage
                  documents={documents}
                  onDocument={openDocument}
                  onUpload={chooseFile}
                  onCreate={() => setCreateOpen(true)}
                />
              )}
              {page === 'rulebook' && policy && (
                <Rulebook
                  policy={policy}
                  settings={settings}
                  onDirty={setEditorDirty}
                  onSaved={(next) => {
                    setPolicy(next);
                    void refresh().catch(handleError);
                    notify(
                      'Rules document activated. Review documents again against your new standard.',
                    );
                  }}
                  onError={handleError}
                />
              )}
              {page === 'knowledge' && (
                <KnowledgeBase
                  key={policy?.revision}
                  library={library}
                  settings={settings}
                  onDocument={openDocument}
                  onNavigate={navigate}
                  onError={handleError}
                />
              )}
              {page === 'activity' && (
                <ActivityPage activity={activity} documents={documents} onDocument={openDocument} />
              )}
              {page === 'settings' && (
                <SettingsPage
                  settings={settings}
                  onSettingsUpdated={setSettings}
                  onAccess={() => setAuthOpen(true)}
                  onLogout={() => {
                    setAccessKey('');
                    setDocuments([]);
                    setActivity([]);
                    setLibrary({ document_count: 0, chunk_count: 0, documents: [] });
                    setPolicy(null);
                    setSelectedId(null);
                    setAuthOpen(true);
                    notify('Workspace access key removed from this tab.');
                  }}
                />
              )}
            </div>
          )}
          <footer className="main-footer">
            <span>
              <Layers3 size={13} /> A little more clarity. A lot more confidence.
            </span>
            <span>PIvotAI · Knowledge quality workspace</span>
          </footer>
        </main>
      </div>
      <input
        ref={fileInput}
        type="file"
        className="visually-hidden"
        tabIndex={-1}
        accept=".pdf,.docx,.txt,.md,.csv,.json,.html,.htm,.pptx,.xlsx"
        aria-label="Upload document file"
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) void upload(file);
        }}
      />
      {busy === 'upload' && (
        <div className="upload-progress" role="status">
          <Spinner label="Extracting your document…" />
          <span>This usually takes just a moment.</span>
        </div>
      )}
      {toast && (
        <div
          className={`toast ${toast.error ? 'toast-error' : ''}`}
          role={toast.error ? 'alert' : 'status'}
        >
          {toast.error ? <AlertCircle size={20} /> : <CheckCircle2 size={20} />}
          <span>{toast.message}</span>
          <button
            className="icon-button"
            onClick={() => setToast(null)}
            aria-label="Dismiss notification"
          >
            <X size={16} />
          </button>
        </div>
      )}
      {createOpen && (
        <CreateDocument
          onClose={() => setCreateOpen(false)}
          onCreated={async (doc) => {
            setCreateOpen(false);
            await refresh();
            navigate('documents', doc.id);
            notify('Document created. You can now review it against your rules.');
          }}
          onError={handleError}
        />
      )}
      {authOpen && (
        <AccessDialog
          required={Boolean(settings?.auth_required)}
          onClose={() => setAuthOpen(false)}
          onSuccess={async () => {
            await refresh();
            setAuthOpen(false);
            setLoadError('');
            notify('Workspace unlocked.');
          }}
        />
      )}
      {showHelp && (
        <Modal title="From document to trusted knowledge" onClose={() => setShowHelp(false)}>
          <p className="modal-description">
            A simple review loop. A higher standard for everything you know.
          </p>
          <div className="guide-steps">
            {[
              {
                title: 'Define your standard',
                text: 'Upload a rules document in the Rulebook, or write one in the document editor. Preview it, then activate it as your standard.',
                icon: SlidersHorizontal,
              },
              {
                title: 'Bring in a document',
                text: 'Upload a supported file or create a text document. Use the sample to explore without your own files.',
                icon: Upload,
              },
              {
                title: 'Find and close the gaps',
                text: 'Review the evidence, edit the text or preview suggested fixes. Save your edits and run a fresh review.',
                icon: FileSearch,
              },
              {
                title: 'Make it searchable',
                text: 'Add passing documents to the knowledge base. Search their passages, or ask questions with a configured AI provider.',
                icon: Database,
              },
            ].map((step, index) => (
              <div key={step.title} className="guide-step">
                <span>{index + 1}</span>
                <div>
                  <h3>
                    <step.icon size={16} />
                    {step.title}
                  </h3>
                  <p>{step.text}</p>
                </div>
              </div>
            ))}
          </div>
          <div className="notice">
            <ShieldCheck size={18} />
            <span>
              Uploading a file never adds it to the knowledge base automatically. You stay in
              control.
            </span>
          </div>
          <button className="button button-primary full-width" onClick={() => setShowHelp(false)}>
            Got it. Let’s get started <ArrowRight size={16} />
          </button>
        </Modal>
      )}
    </div>
  );
}

function SettingsIcon({ settings }: { settings: Settings | null }) {
  return settings?.auth_required ? <LockKeyhole size={17} /> : <ShieldCheck size={17} />;
}

function Overview({
  documents,
  activity,
  library,
  policy,
  settings,
  onUpload,
  onDrop,
  onDemo,
  onDocument,
  onNavigate,
  busy,
}: {
  documents: DocumentRecord[];
  activity: Activity[];
  library: Library;
  policy: Policy | null;
  settings: Settings | null;
  onUpload: () => void;
  onDrop: (file: File) => void;
  onDemo: () => void;
  onDocument: (doc: DocumentRecord) => void;
  onNavigate: (page: Page) => void;
  busy: string;
}) {
  const [dragging, setDragging] = useState(false);
  const evaluated = documents.filter(
    (doc) => doc.score !== null && !reviewIncomplete(doc.evaluation),
  );
  const average = evaluated.length
    ? Math.round(evaluated.reduce((sum, doc) => sum + (doc.score || 0), 0) / evaluated.length)
    : null;
  const needsWork = documents.filter((doc) =>
    ['needs_changes', 'draft', 'awaiting_review'].includes(documentStatus(doc)),
  ).length;
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow">
            <span /> YOUR KNOWLEDGE, WITH CONFIDENCE
          </div>
          <h1>
            Workspace overview<span className="heading-dot">.</span>
          </h1>
          <p className="page-description">A clearer path from your documents to trusted answers.</p>
        </div>
        <button className="button button-primary" onClick={onUpload} disabled={Boolean(busy)}>
          <Plus size={18} />
          Upload document
        </button>
      </div>
      <section className="hero-card">
        <div className="hero-copy">
          <span className="hero-kicker">
            <Sparkles size={13} /> A HIGHER STANDARD STARTS HERE
          </span>
          <h2>
            Good documents.
            <br />
            <span>Trusted answers.</span>
          </h2>
          <p>
            Check every document against your rules.
            <br className="desktop-break" /> Close the gaps. Build a knowledge base you can trust.
          </p>
          <div className="hero-actions">
            <button className="button button-dark" onClick={onUpload} disabled={Boolean(busy)}>
              Start a review <ArrowUpRight size={17} />
            </button>
            <button className="hero-text-button" onClick={onDemo} disabled={Boolean(busy)}>
              {busy === 'demo' ? (
                <Spinner label="Loading sample" />
              ) : (
                <>
                  Try a sample <ArrowRight size={16} />
                </>
              )}
            </button>
          </div>
          <div className="hero-footnote">
            <CheckCircle2 size={13} /> Your rules. Your threshold. Your final say.
          </div>
        </div>
        <div className="hero-visual" aria-hidden="true">
          <div className="visual-orbit orbit-one" />
          <div className="visual-orbit orbit-two" />
          <div className="visual-orbit orbit-three" />
          <div className="floating-label label-top">
            <span className="status-dot" /> Review before you rely
          </div>
          <div className="visual-paper paper-back" />
          <div className="visual-paper paper-front">
            <div className="paper-heading">
              <div className="paper-icon">
                <FileText size={25} />
              </div>
              <span>Document quality</span>
              <MoreHorizontal size={19} />
            </div>
            <div className="paper-rule">
              <span className="paper-line width-80" />
              <CheckCircle2 size={16} />
            </div>
            <div className="paper-rule">
              <span className="paper-line width-65" />
              <CheckCircle2 size={16} />
            </div>
            <div className="paper-rule">
              <span className="paper-line width-75" />
              <CheckCircle2 size={16} />
            </div>
            <div className="paper-divider" />
            <div className="paper-footer">
              <span>
                <ShieldCheck size={15} /> Built on your rules
              </span>
              <div className="paper-mini-bar">
                <i />
                <i />
                <i />
                <i />
                <i />
              </div>
            </div>
          </div>
          <div className="visual-check">
            <Check size={28} strokeWidth={2.7} />
          </div>
          <div className="floating-label label-bottom">
            <Database size={15} />
            <span>Ready for better answers</span>
            <ArrowUpRight size={15} />
          </div>
          <div className="visual-spark spark-one">+</div>
          <div className="visual-spark spark-two">+</div>
        </div>
      </section>
      <section className="stats-grid" aria-label="Workspace statistics">
        {[
          {
            label: 'Total documents',
            value: number(documents.length),
            icon: FileText,
            text: 'Everything in your workspace',
            color: 'neutral',
          },
          {
            label: 'Needs attention',
            value: number(needsWork),
            icon: FileSearch,
            text: 'Waiting for review or a little work',
            color: 'amber',
          },
          {
            label: 'In knowledge base',
            value: number(library.document_count),
            icon: Database,
            text: `${number(library.chunk_count)} searchable passages`,
            color: 'green',
          },
          {
            label: 'Average quality',
            value: average === null ? '—' : `${average}%`,
            icon: ShieldCheck,
            text:
              average === null
                ? 'Review a document to get started'
                : `Across ${evaluated.length} reviewed document${evaluated.length === 1 ? '' : 's'}`,
            color: 'neutral',
          },
        ].map((stat) => (
          <div className="stat-card" key={stat.label}>
            <div className="stat-top">
              <span>{stat.label}</span>
              <stat.icon size={18} className={`text-${stat.color}`} />
            </div>
            <strong>{stat.value}</strong>
            <p>{stat.text}</p>
          </div>
        ))}
      </section>
      <div className="overview-grid">
        <section className="card upload-card">
          <div className="card-heading">
            <div>
              <h2>Your next great document starts here</h2>
              <p>Bring the content. We’ll help you find the gaps.</p>
            </div>
            <span className="pill pill-muted">01 / UPLOAD</span>
          </div>
          <button
            className={`dropzone ${dragging ? 'dragging' : ''}`}
            onClick={onUpload}
            disabled={Boolean(busy)}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              if (event.dataTransfer.files[0]) onDrop(event.dataTransfer.files[0]);
            }}
          >
            <span className="upload-icon">
              <Upload size={26} strokeWidth={1.7} />
            </span>
            <strong>
              {dragging ? 'Drop it here. We’re ready.' : 'Drop a document, open a possibility.'}
            </strong>
            <span>
              Drag your file here, or <b>browse files</b>
            </span>
            <small>
              PDF, Word, text, spreadsheets & more · Up to {settings?.max_upload_mb || 15} MB
            </small>
          </button>
          <div className="upload-footer">
            <LockKeyhole size={13} />
            <span>Nothing enters your knowledge base without passing your standard.</span>
          </div>
        </section>
        <section className="card standard-card">
          <div className="card-heading">
            <div>
              <h2>Your quality standard</h2>
              <p>Good knowledge has a clear definition.</p>
            </div>
            <SlidersHorizontal size={18} />
          </div>
          <div className="standard-threshold">
            <div>
              <span>MINIMUM PASSING SCORE</span>
              <strong>
                {policy?.threshold || 85}
                <small>%</small>
              </strong>
            </div>
            <ScoreRing score={policy?.threshold || 85} small neutral />
          </div>
          <div className="standard-bar">
            <span style={{ width: `${policy?.threshold || 85}%` }} />
          </div>
          <div className="standard-rule-count">
            <span>
              <span className="status-dot" />
              {policy?.rules.filter((rule) => rule.enabled).length || 0} active rules
            </span>
            <span>
              {policy?.rules.filter((rule) => rule.enabled && rule.critical).length || 0} critical
              checks
            </span>
          </div>
          <button className="standard-link" onClick={() => onNavigate('rulebook')}>
            Open your rules document <ArrowRight size={16} />
          </button>
        </section>
      </div>
      <section className="card documents-card">
        <div className="card-heading">
          <div>
            <h2>
              Recent documents <span className="count-label">{documents.length}</span>
            </h2>
            <p>A small step today. Better knowledge tomorrow.</p>
          </div>
          <button
            className="button button-ghost button-small"
            onClick={() => onNavigate('documents')}
          >
            View all documents <ArrowRight size={15} />
          </button>
        </div>
        {documents.length ? (
          <DocumentTable documents={documents.slice(0, 5)} onDocument={onDocument} />
        ) : (
          <div className="documents-empty">
            <div className="empty-file-stack">
              <FileText size={26} />
            </div>
            <div>
              <h3>Your first document is the start of something good.</h3>
              <p>Upload a file, or explore the workflow with a sample document.</p>
            </div>
            <button
              className="button button-secondary button-small"
              onClick={onDemo}
              disabled={Boolean(busy)}
            >
              {busy === 'demo' ? (
                <Spinner label="Loading" />
              ) : (
                <>
                  Try a sample <ArrowUpRight size={15} />
                </>
              )}
            </button>
          </div>
        )}
      </section>
      <div className="overview-bottom">
        <span>
          <ShieldCheck size={15} /> Quality checks happen before knowledge enters your database.
        </span>
        <button onClick={() => onNavigate('activity')}>
          {activity.length ? 'See your latest activity' : 'Every step leaves a clear trail'}
          <ArrowUpRight size={14} />
        </button>
      </div>
    </>
  );
}

function ScoreRing({
  score,
  small = false,
  neutral = false,
  passed,
  pendingLabel = 'not reviewed',
}: {
  score: number | null;
  small?: boolean;
  neutral?: boolean;
  passed?: boolean;
  pendingLabel?: string;
}) {
  const radius = 42,
    circumference = 2 * Math.PI * radius;
  return (
    <div
      className={`score-ring ${small ? 'score-ring-small' : ''} ${neutral ? 'ring-neutral' : passed ? 'ring-passed' : 'ring-warning'}`}
    >
      <svg viewBox="0 0 100 100" aria-hidden="true">
        <circle cx="50" cy="50" r={radius} className="ring-track" />
        <circle
          cx="50"
          cy="50"
          r={radius}
          className="ring-progress"
          strokeDasharray={`${((score || 0) / 100) * circumference} ${circumference}`}
        />
      </svg>
      <div>
        {small ? (
          <ShieldCheck size={24} />
        ) : (
          <>
            <strong>
              {score === null ? '—' : Math.round(score)}
              <small>{score === null ? '' : '%'}</small>
            </strong>
            <span>{score === null ? pendingLabel : 'quality score'}</span>
          </>
        )}
      </div>
    </div>
  );
}

function DocumentTable({
  documents,
  onDocument,
}: {
  documents: DocumentRecord[];
  onDocument: (doc: DocumentRecord) => void;
}) {
  return (
    <div className="table-scroll">
      <table className="document-table">
        <thead>
          <tr>
            <th>DOCUMENT NAME</th>
            <th>STATUS</th>
            <th>QUALITY SCORE</th>
            <th>UPDATED</th>
            <th>
              <span className="visually-hidden">Open document</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {documents.map((doc) => (
            <tr key={doc.id}>
              <td>
                <button className="document-name-button" onClick={() => onDocument(doc)}>
                  <span className={`file-icon file-${doc.file_type}`}>
                    <FileText size={20} />
                  </span>
                  <span>
                    <strong>{doc.title}</strong>
                    <small>
                      {doc.file_type.toUpperCase()} · {number(doc.word_count)} words
                      {doc.is_sample && <span className="sample-marker">Sample</span>}
                    </small>
                  </span>
                </button>
              </td>
              <td>
                <Status status={documentStatus(doc)} />
              </td>
              <td>
                {doc.score === null || reviewIncomplete(doc.evaluation) ? (
                  <span className="muted">
                    {reviewIncomplete(doc.evaluation) ? 'Awaiting review' : '—'}
                  </span>
                ) : (
                  <div className="table-score">
                    <span>
                      {Math.round(doc.score)}
                      <small>%</small>
                    </span>
                    <span className="score-line">
                      <i
                        className={doc.evaluation?.passed ? 'passing' : ''}
                        style={{ width: `${doc.score}%` }}
                      />
                    </span>
                  </div>
                )}
              </td>
              <td className="date-cell">{dateLabel(doc.updated_at)}</td>
              <td>
                <button
                  className="icon-button"
                  onClick={() => onDocument(doc)}
                  aria-label={`Open ${doc.title}`}
                >
                  <ArrowUpRight size={17} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DocumentsPage({
  documents,
  onDocument,
  onUpload,
  onCreate,
}: {
  documents: DocumentRecord[];
  onDocument: (doc: DocumentRecord) => void;
  onUpload: () => void;
  onCreate: () => void;
}) {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const visible = documents.filter(
    (doc) =>
      (filter === 'all' || documentStatus(doc) === filter) &&
      `${doc.title} ${doc.filename || ''}`.toLowerCase().includes(query.toLowerCase()),
  );
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow">YOUR DOCUMENT WORKSPACE</div>
          <h1>
            Every document. One clear view<span className="heading-dot">.</span>
          </h1>
          <p className="page-description">
            Upload, review, and improve your content before it becomes knowledge.
          </p>
        </div>
        <div className="button-row">
          <button className="button button-secondary" onClick={onCreate}>
            <FilePlus2 size={17} />
            Write a document
          </button>
          <button className="button button-primary" onClick={onUpload}>
            <Plus size={18} />
            Upload document
          </button>
        </div>
      </div>
      <div className="card">
        <div className="list-toolbar">
          <div className="search-input">
            <Search size={17} />
            <input
              aria-label="Search documents"
              placeholder="Find a document…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            {query && (
              <button aria-label="Clear document search" onClick={() => setQuery('')}>
                <X size={15} />
              </button>
            )}
          </div>
          <div className="filter-control">
            <SlidersHorizontal size={16} />
            <select
              aria-label="Filter by document status"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            >
              <option value="all">All statuses</option>
              <option value="draft">Not reviewed</option>
              <option value="awaiting_review">Review incomplete</option>
              <option value="needs_changes">Needs attention</option>
              <option value="ready">Ready to add</option>
              <option value="ingested">In knowledge base</option>
            </select>
          </div>
          <span className="list-total">
            {visible.length} document{visible.length === 1 ? '' : 's'}
          </span>
        </div>
        {visible.length ? (
          <DocumentTable documents={visible} onDocument={onDocument} />
        ) : (
          <Empty
            icon={<FolderOpen size={29} />}
            title={
              documents.length
                ? 'No documents match that search'
                : 'A blank page, full of possibility'
            }
            action={
              documents.length ? (
                <button
                  className="button button-secondary"
                  onClick={() => {
                    setQuery('');
                    setFilter('all');
                  }}
                >
                  Clear filters
                </button>
              ) : (
                <button className="button button-primary" onClick={onUpload}>
                  <Upload size={16} />
                  Upload your first document
                </button>
              )
            }
          >
            {documents.length
              ? 'Try another title or choose a different status.'
              : 'Bring in your policies, research, reports, or presentations. Your rules will do the rest.'}
          </Empty>
        )}
      </div>
    </>
  );
}

function DocumentEditor({
  doc,
  policy,
  settings,
  onBack,
  onUpdated,
  onError,
  onDirty,
  onDeleted,
  onSettings,
}: {
  doc: DocumentRecord;
  policy: Policy | null;
  settings: Settings | null;
  onBack: () => void;
  onUpdated: (doc: DocumentRecord, message: string) => Promise<void>;
  onError: (error: unknown) => void;
  onDirty: (dirty: boolean) => void;
  onDeleted: () => Promise<void>;
  onSettings: () => void;
}) {
  const [text, setText] = useState(doc.text);
  const [title, setTitle] = useState(doc.title);
  const [busy, setBusy] = useState('');
  const [suggestion, setSuggestion] = useState<Suggestion | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [findingsFilter, setFindingsFilter] = useState<'all' | 'gaps' | 'unverified'>('gaps');
  const dirty = text !== doc.text || title !== doc.title;
  useEffect(() => {
    setText(doc.text);
    setTitle(doc.title);
  }, [doc.text, doc.title]);
  useEffect(() => {
    onDirty(dirty);
    return () => onDirty(false);
  }, [dirty, onDirty]);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (dirty) {
        e.preventDefault();
        e.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  const evaluation = doc.evaluation;
  const incomplete = reviewIncomplete(evaluation);
  const gaps = evaluation?.results.filter((rule) => rule.status === 'fail') || [];
  const unverified = evaluation?.results.filter((rule) => rule.status === 'unverified') || [];
  const unverifiedReasons = [...new Set(unverified.map((finding) => finding.evidence))];
  const findings =
    findingsFilter === 'all'
      ? evaluation?.results || []
      : findingsFilter === 'unverified'
        ? unverified
        : gaps;
  const run = async (action: string, operation: () => Promise<void>) => {
    setBusy(action);
    try {
      await operation();
    } catch (error) {
      onError(error);
    } finally {
      setBusy('');
    }
  };
  const save = () =>
    run('save', async () => {
      const updated = await api.update(doc.id, text, title);
      await onUpdated(updated, 'Edits saved. Run a fresh review to check your updated document.');
    });
  const evaluate = () =>
    run('evaluate', async () => {
      let current = doc;
      if (dirty) {
        current = await api.update(doc.id, text, title);
        await onUpdated(current, 'Edits saved. Checking your latest version.');
      }
      const updated = await api.evaluate(current.id);
      await onUpdated(
        updated,
        updated.evaluation?.passed
          ? 'Your document passed its quality review.'
          : reviewIncomplete(updated.evaluation)
            ? 'Review incomplete. Some checks could not be verified; no final score is available.'
            : 'Review complete. Your findings are ready.',
      );
    });
  const suggest = () =>
    run('suggest', async () => {
      setSuggestion(await api.suggest(doc.id, Boolean(settings?.ai_enabled)));
    });
  const ingest = () =>
    run('ingest', async () => {
      await onUpdated(
        await api.ingest(doc.id),
        'Added to your knowledge base. Your content is now searchable.',
      );
    });
  const exportText = () => {
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `${title.replace(/[^a-z0-9 _-]/gi, '').slice(0, 100) || 'document'}.txt`;
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="page-content editor-page">
      <button className="back-link" onClick={onBack}>
        <ArrowLeft size={15} />
        All documents
      </button>
      <div className="page-heading editor-heading">
        <div>
          <div className="eyebrow">
            DOCUMENT REVIEW{' '}
            {doc.is_sample && <span className="pill pill-muted">SAMPLE DOCUMENT</span>}
          </div>
          <h1>{doc.title}</h1>
          <div className="document-meta">
            <Status status={documentStatus(doc)} />
            <span>{doc.file_type.toUpperCase()}</span>
            <span>{number(doc.word_count)} words</span>
            <span>Version {doc.revision}</span>
            <span>Updated {dateLabel(doc.updated_at)}</span>
          </div>
        </div>
        <div className="button-row">
          <button className="button button-secondary button-small" onClick={exportText}>
            <ArrowDownToLine size={15} />
            Export text
          </button>
          <button
            className="icon-button delete-document"
            onClick={() => setDeleteOpen(true)}
            aria-label="Delete document"
          >
            <Trash2 size={17} />
          </button>
        </div>
      </div>
      {doc.status === 'ingested' && (
        <div className="notice notice-success">
          <CheckCircle2 size={18} />
          <div>
            <strong>This document is part of your trusted knowledge.</strong>
            <span>
              {' '}
              Saving any changes will remove it from search until it passes review again.
            </span>
          </div>
        </div>
      )}
      <div className="review-summary card">
        <ScoreRing
          score={incomplete ? null : (evaluation?.score ?? null)}
          passed={evaluation?.passed}
          pendingLabel={incomplete ? 'review incomplete' : 'not reviewed'}
        />
        <div className="review-summary-copy">
          <div className="eyebrow">
            {evaluation
              ? incomplete
                ? 'QUALITY REVIEW · INCOMPLETE'
                : evaluation.engine === 'ai-assisted'
                  ? 'AI-ASSISTED QUALITY REVIEW'
                  : 'RULE-BASED QUALITY REVIEW'
              : 'A LITTLE REVIEW GOES A LONG WAY'}
          </div>
          <h2>
            {evaluation
              ? incomplete
                ? 'Review incomplete'
                : evaluation.passed
                  ? 'Looking good. Ready for your knowledge base.'
                  : 'A few gaps between here and great.'
              : 'Let’s see where your document stands.'}
          </h2>
          <p>
            {(incomplete
              ? `${unverified.length} check${unverified.length === 1 ? '' : 's'} could not be verified. A final compliance score will be available when every check has been assessed.`
              : evaluation?.summary) ||
              `Your document will be checked against ${policy?.rules.filter((rule) => rule.enabled).length || 0} active rules, with a minimum passing score of ${policy?.threshold || 85}%.`}
          </p>
          <div className="review-pills">
            <span>
              <ShieldCheck size={14} />
              {evaluation?.threshold || policy?.threshold || 85}% threshold
            </span>
            {evaluation && (
              <>
                <span>
                  <CheckCheck size={14} />
                  {incomplete
                    ? `${evaluation.results.filter((rule) => rule.status === 'pass').length} passed · ${gaps.length} gaps · ${unverified.length} not verified`
                    : `${evaluation.results.filter((rule) => rule.status === 'pass').length} / ${evaluation.results.length} checks passed`}
                </span>
                <span>
                  <Clock3 size={13} />
                  {timeLabel(evaluation.evaluated_at)}
                </span>
              </>
            )}
          </div>
        </div>
        <button
          className="button button-primary review-run"
          onClick={() => void evaluate()}
          disabled={Boolean(busy) || !text.trim() || !title.trim()}
        >
          {busy === 'evaluate' ? (
            <Spinner label="Reviewing…" />
          ) : (
            <>
              <FileSearch size={17} />
              {evaluation ? 'Review again' : 'Run quality review'}
            </>
          )}
        </button>
      </div>
      {incomplete && (
        <div className="notice notice-warning review-incomplete-notice" role="status">
          <CircleDashed size={20} />
          <div>
            <strong>Some checks still need verification.</strong>
            <p>
              {unverified.some((finding) => finding.kind === 'ai_review')
                ? settings?.ai_enabled
                  ? 'The AI review did not finish. Check the connection in Settings, resolve any account or connection issue, then review again.'
                  : 'Connect your AI provider in Settings, restart the app, then review this document again.'
                : 'A check could not be completed. See the details below and review again once the issue is resolved.'}{' '}
              Unverified checks are not evidence of a document mistake. This document cannot be
              added to the knowledge base yet.
            </p>
            <details>
              <summary>Why the review is incomplete</summary>
              <ul>
                {unverifiedReasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </details>
          </div>
          {unverified.some((finding) => finding.kind === 'ai_review') && (
            <button
              className="button button-secondary button-small"
              onClick={onSettings}
              disabled={Boolean(busy)}
            >
              <Settings2 size={15} /> Open AI settings
            </button>
          )}
        </div>
      )}
      <div className="editor-grid">
        <section className="card document-editor-card">
          <div className="card-heading">
            <div>
              <h2>
                <FileText size={17} />
                Document editor
              </h2>
              <p>Make it clear. Make it complete. Make it yours.</p>
            </div>
            <span className={`pill ${dirty ? 'pill-amber' : 'pill-muted'}`}>
              {dirty ? 'Unsaved edits' : 'All changes saved'}
            </span>
          </div>
          <div className="editor-title-field">
            <label htmlFor="document-title">DOCUMENT TITLE</label>
            <input
              id="document-title"
              disabled={Boolean(busy)}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={200}
            />
          </div>
          <textarea
            className="document-textarea"
            disabled={Boolean(busy)}
            aria-label="Document content"
            value={text}
            onChange={(e) => setText(e.target.value)}
            spellCheck
            maxLength={200000}
          />
          <div className="editor-footer">
            <span>
              {number(text.trim() ? text.trim().split(/\s+/).length : 0)} words <span>·</span>{' '}
              {number(text.length)} characters
            </span>
            <button
              className="button button-secondary button-small"
              onClick={() => void save()}
              disabled={!dirty || Boolean(busy) || !text.trim() || !title.trim()}
            >
              {busy === 'save' ? (
                <Spinner label="Saving…" />
              ) : (
                <>
                  <Check size={15} />
                  Save changes
                </>
              )}
            </button>
          </div>
        </section>
        <section className="findings-panel">
          <div className="card findings-card">
            <div className="card-heading">
              <div>
                <h2>{incomplete ? 'Review findings' : 'What needs a little work?'}</h2>
                <p>
                  {incomplete
                    ? 'Confirmed gaps and pending checks are shown separately.'
                    : 'Every finding comes with a way forward.'}
                </p>
              </div>
              <span className="count-label">{gaps.length}</span>
            </div>
            {evaluation ? (
              <>
                <div className="findings-tabs">
                  <button
                    className={findingsFilter === 'gaps' ? 'active' : ''}
                    onClick={() => setFindingsFilter('gaps')}
                  >
                    Gaps to close <span>{gaps.length}</span>
                  </button>
                  {unverified.length > 0 && (
                    <button
                      className={findingsFilter === 'unverified' ? 'active' : ''}
                      onClick={() => setFindingsFilter('unverified')}
                    >
                      Not verified <span>{unverified.length}</span>
                    </button>
                  )}
                  <button
                    className={findingsFilter === 'all' ? 'active' : ''}
                    onClick={() => setFindingsFilter('all')}
                  >
                    All checks <span>{evaluation.results.length}</span>
                  </button>
                </div>
                <div className="findings-list">
                  {findings.length ? (
                    findings.map((finding) => (
                      <article
                        key={finding.rule_id}
                        className={`finding finding-${finding.status}`}
                      >
                        <div className="finding-title">
                          <span className="finding-icon">
                            {finding.status === 'pass' ? (
                              <CheckCircle2 size={18} />
                            ) : finding.status === 'unverified' ? (
                              <CircleDashed size={18} />
                            ) : (
                              <AlertCircle size={18} />
                            )}
                          </span>
                          <h3>{finding.name}</h3>
                          {finding.critical && <span className="critical-badge">Critical</span>}
                        </div>
                        {finding.status !== 'unverified' && <p>{finding.evidence}</p>}
                        {finding.matched_excerpt && (
                          <blockquote>{finding.matched_excerpt}</blockquote>
                        )}
                        {finding.status === 'fail' && (
                          <div className="finding-suggestion">
                            <WandSparkles size={14} />
                            <span>{finding.suggestion}</span>
                          </div>
                        )}
                        <div className="finding-foot">
                          <span>
                            {finding.status === 'pass'
                              ? 'Passed'
                              : finding.status === 'unverified'
                                ? 'Needs verification'
                                : 'Needs attention'}
                          </span>
                          <span>Weight {finding.weight}</span>
                        </div>
                      </article>
                    ))
                  ) : (
                    <div className="all-good">
                      <div>
                        {incomplete ? <CircleDashed size={27} /> : <CheckCheck size={27} />}
                      </div>
                      <h3>{incomplete ? 'No confirmed gaps yet' : 'All clear. Nicely done.'}</h3>
                      <p>
                        {incomplete
                          ? `${unverified.length} checks still need verification. Complete the review before relying on a score.`
                          : 'Your document passed every active rule. It’s ready for the next step.'}
                      </p>
                    </div>
                  )}
                </div>
              </>
            ) : (
              <Empty icon={<FileSearch size={26} />} title="Clarity is one review away">
                Run a quality review to get a detailed look at your document’s strengths and gaps.
              </Empty>
            )}
            <div className="suggestion-action">
              <button
                className="button button-secondary full-width"
                onClick={() => void suggest()}
                disabled={
                  Boolean(busy) ||
                  dirty ||
                  !text.trim() ||
                  !evaluation ||
                  incomplete ||
                  !gaps.length
                }
              >
                {busy === 'suggest' ? (
                  <Spinner label="Finding improvements…" />
                ) : (
                  <>
                    <Sparkles size={16} />
                    {settings?.ai_enabled ? 'Suggest fixes with AI' : 'Preview suggested fixes'}
                  </>
                )}
              </button>
              <p>
                {incomplete
                  ? 'Complete the review before requesting document fixes.'
                  : dirty
                    ? 'Review your latest edits before requesting fixes.'
                    : settings?.ai_enabled
                      ? 'AI proposes. You review and decide.'
                      : 'Safe rule-based fixes. Connect AI in Settings for deeper help.'}
              </p>
            </div>
          </div>
          <div className="ingest-card">
            <div className="ingest-icon">
              <Database size={21} />
            </div>
            <div>
              <h3>Make good content useful.</h3>
              <p>
                {doc.status === 'ingested'
                  ? 'This document is already searchable in your knowledge base.'
                  : dirty
                    ? 'Save and review your edits before adding this document.'
                    : incomplete
                      ? 'Complete the pending checks before this document can be approved.'
                      : evaluation?.passed
                        ? 'Your document has passed. Add it when you’re ready.'
                        : 'Pass your quality standard to unlock the knowledge base.'}
              </p>
            </div>
            <button
              className="button button-primary full-width"
              onClick={() => void ingest()}
              disabled={
                Boolean(busy) ||
                dirty ||
                incomplete ||
                !evaluation?.passed ||
                doc.status === 'ingested'
              }
            >
              {busy === 'ingest' ? (
                <Spinner label="Adding to knowledge…" />
              ) : doc.status === 'ingested' ? (
                <>
                  <CheckCircle2 size={16} />
                  In knowledge base
                </>
              ) : (
                <>
                  {!evaluation?.passed || dirty ? (
                    <LockKeyhole size={16} />
                  ) : (
                    <Database size={16} />
                  )}
                  Add to knowledge base <ArrowRight size={16} />
                </>
              )}
            </button>
            <small>Only current, passing reviews can be added.</small>
          </div>
        </section>
      </div>
      {suggestion && (
        <Modal
          title={
            suggestion.engine === 'ai'
              ? 'Your AI-assisted improvement draft'
              : 'Your suggested improvements'
          }
          onClose={() => setSuggestion(null)}
          wide
        >
          <p className="modal-description">
            Review the changes before applying them. Applying updates your editor; you’ll still need
            to save and review again.
          </p>
          <div className="suggestion-summary">
            <span className="pill pill-green">
              {suggestion.engine === 'ai' ? 'AI-assisted' : 'Rule-based'}
            </span>
            {suggestion.changes.length ? (
              <ul>
                {suggestion.changes.map((change, index) => (
                  <li key={index}>
                    <Check size={14} />
                    {change}
                  </li>
                ))}
              </ul>
            ) : (
              <p>
                No automatic edits were safe to make. Use the findings to add the missing
                information.
              </p>
            )}
          </div>
          {suggestion.warnings.map((warning, index) => (
            <div className="notice notice-warning" key={index}>
              <AlertCircle size={17} />
              <span>{warning}</span>
            </div>
          ))}
          <label className="suggestion-label" htmlFor="suggestion-preview">
            PROPOSED DOCUMENT · READ BEFORE APPLYING
          </label>
          <textarea
            id="suggestion-preview"
            className="suggestion-preview"
            readOnly
            value={suggestion.text}
          />
          <div className="modal-actions">
            <button className="button button-secondary" onClick={() => setSuggestion(null)}>
              Keep my version
            </button>
            <button
              className="button button-primary"
              disabled={suggestion.text === text}
              onClick={() => {
                setText(suggestion.text);
                setSuggestion(null);
              }}
            >
              <Check size={16} />
              Apply to editor
            </button>
          </div>
        </Modal>
      )}
      {deleteOpen && (
        <Modal title="Delete this document?" onClose={() => setDeleteOpen(false)}>
          <p className="modal-description">
            “{doc.title}” and any searchable passages will be permanently removed from this
            workspace. This cannot be undone.
          </p>
          <div className="modal-actions">
            <button
              className="button button-secondary"
              onClick={() => setDeleteOpen(false)}
              disabled={Boolean(busy)}
            >
              Keep document
            </button>
            <button
              className="button button-danger"
              disabled={Boolean(busy)}
              onClick={() =>
                void run('delete', async () => {
                  await api.remove(doc.id);
                  await onDeleted();
                })
              }
            >
              {busy === 'delete' ? (
                <Spinner label="Deleting…" />
              ) : (
                <>
                  <Trash2 size={16} />
                  Delete document
                </>
              )}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function KnowledgeBase({
  library,
  settings,
  onDocument,
  onNavigate,
  onError,
}: {
  library: Library;
  settings: Settings | null;
  onDocument: (doc: DocumentRecord) => void;
  onNavigate: (page: Page) => void;
  onError: (error: unknown) => void;
}) {
  const [query, setQuery] = useState('');
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [lastQuery, setLastQuery] = useState('');
  const search = async (event: FormEvent) => {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    try {
      const next = await api.search(query.trim());
      setResult(next);
      setLastQuery(query.trim());
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow">BUILT ON CONTENT YOU CAN TRUST</div>
          <h1>
            Your knowledge, connected<span className="heading-dot">.</span>
          </h1>
          <p className="page-description">
            Find what matters. See where it came from. Know it passed your standard.
          </p>
        </div>
        <span className="knowledge-count">
          <Database size={16} />
          {library.document_count} documents · {library.chunk_count} passages
        </span>
      </div>
      <section className="knowledge-search-card">
        <div className="knowledge-search-icon">
          <Sparkles size={25} />
        </div>
        <h2>A good answer starts with good knowledge.</h2>
        <p>
          {settings?.ai_enabled
            ? 'Ask a question. Get an answer grounded in your approved documents.'
            : 'Search the passages in your approved documents. Every result has a source.'}
        </p>
        <form className="knowledge-search-form" onSubmit={(event) => void search(event)}>
          <Search size={21} />
          <input
            aria-label="Search knowledge base"
            placeholder={
              settings?.ai_enabled
                ? 'What would you like to know?'
                : 'Search your knowledge, e.g. onboarding or project scope…'
            }
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            maxLength={500}
          />
          <button
            className="button button-primary"
            type="submit"
            disabled={busy || !query.trim() || !library.document_count}
          >
            {busy ? <LoaderCircle className="spin" size={17} /> : <ArrowRight size={20} />}
            <span className="visually-hidden">Search knowledge base</span>
          </button>
        </form>
        <div className="search-footnote">
          <ShieldCheck size={13} />
          Only documents that passed your current rules ·{' '}
          {settings?.ai_enabled
            ? 'AI answers with source citations'
            : 'Keyword search with source passages'}
        </div>
      </section>
      {result && (
        <section className="search-results">
          <div className="section-title">
            <h2>Results for “{lastQuery}”</h2>
            <span>{result.results.length} sources</span>
          </div>
          {result.answer && (
            <article className="card answer-card">
              <h3>
                <Sparkles size={18} />A grounded answer
              </h3>
              <p className="answer-text">{result.answer}</p>
              <div className="answer-footer">
                <CircleHelp size={14} />
                AI answers can make mistakes. Check the cited passages below.
              </div>
            </article>
          )}
          {result.results.length ? (
            <div className="source-grid">
              {result.results.map((source, index) => (
                <article className="card source-card" key={source.id}>
                  <div className="source-heading">
                    <span className="source-number">{index + 1}</span>
                    <div>
                      <h3>{source.title}</h3>
                      <span>Passage {source.chunk_index + 1}</span>
                    </div>
                    <FileText size={18} />
                  </div>
                  <p>{source.excerpt}</p>
                  <button
                    className="button button-ghost button-small"
                    onClick={() => {
                      const doc = library.documents.find((item) => item.id === source.document_id);
                      if (doc) onDocument(doc);
                    }}
                  >
                    Open source document <ArrowUpRight size={15} />
                  </button>
                </article>
              ))}
            </div>
          ) : (
            <div className="card">
              <Empty icon={<Search size={27} />} title="No matching passages yet">
                {result.message ||
                  'Try a different phrase, or add a relevant document to your knowledge base.'}
              </Empty>
            </div>
          )}
          {result.results.length > 0 && <p className="retrieval-note">{result.message}</p>}
        </section>
      )}
      <section className="card documents-card">
        <div className="card-heading">
          <div>
            <h2>
              Approved & searchable <span className="count-label">{library.document_count}</span>
            </h2>
            <p>The foundation for every answer you find here.</p>
          </div>
          <span className="pill pill-green">
            <ShieldCheck size={12} />
            Quality checked
          </span>
        </div>
        {library.documents.length ? (
          <DocumentTable documents={library.documents} onDocument={onDocument} />
        ) : (
          <Empty
            icon={<Database size={28} />}
            title="Build a little knowledge. Unlock a lot of possibility."
            action={
              <button className="button button-primary" onClick={() => onNavigate('documents')}>
                Review your documents <ArrowRight size={16} />
              </button>
            }
          >
            Documents appear here after passing your rules and being added to the knowledge base.
            Start with one.
          </Empty>
        )}
      </section>
    </>
  );
}

function ActivityPage({
  activity,
  documents,
  onDocument,
}: {
  activity: Activity[];
  documents: DocumentRecord[];
  onDocument: (doc: DocumentRecord) => void;
}) {
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow">NOTHING LOST ALONG THE WAY</div>
          <h1>
            A clear trail of progress<span className="heading-dot">.</span>
          </h1>
          <p className="page-description">
            Every upload, review, edit, and approval has a place in your story.
          </p>
        </div>
        <span className="pill pill-muted">Latest {activity.length} events</span>
      </div>
      <section className="card activity-card">
        {activity.length ? (
          <div className="activity-timeline">
            {activity.map((event) => {
              const doc = documents.find((item) => item.id === event.document_id);
              const Icon = /ingest/.test(event.action)
                ? Database
                : /evaluat|review/.test(event.action)
                  ? FileCheck2
                  : /polic|rule/.test(event.action)
                    ? SlidersHorizontal
                    : /delet/.test(event.action)
                      ? Trash2
                      : /upload|creat/.test(event.action)
                        ? FilePlus2
                        : FileText;
              return (
                <article key={event.id} className="activity-item">
                  <div className="activity-event-icon">
                    <Icon size={19} />
                  </div>
                  <div className="activity-copy">
                    <h3>{event.title}</h3>
                    <p>{event.detail}</p>
                    {doc && (
                      <button onClick={() => onDocument(doc)}>
                        {doc.title}
                        <ArrowUpRight size={13} />
                      </button>
                    )}
                  </div>
                  <time dateTime={event.created_at}>{timeLabel(event.created_at)}</time>
                </article>
              );
            })}
          </div>
        ) : (
          <Empty icon={<ActivityIcon size={29} />} title="Your next step starts the story">
            Upload a document or update your rules. We’ll keep a clear record of what happens next.
          </Empty>
        )}
      </section>
    </>
  );
}

function SettingsPage({
  settings,
  onSettingsUpdated,
  onAccess,
  onLogout,
}: {
  settings: Settings | null;
  onSettingsUpdated: (settings: Settings) => void;
  onAccess: () => void;
  onLogout: () => void;
}) {
  const [connection, setConnection] = useState<AIConnection | null>(null);
  const [connectionError, setConnectionError] = useState('');
  const [checking, setChecking] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const isGemini = settings?.ai_provider === 'gemini';
  const providerLabel = isGemini ? 'Gemini (direct API)' : 'OpenAI-compatible API';
  const checkConnection = async () => {
    setChecking(true);
    setConnection(null);
    setConnectionError('');
    try {
      setConnection(await api.checkAIConnection());
    } catch (error) {
      setConnectionError(
        error instanceof Error
          ? error.message
          : 'The AI connection could not be checked. Try again.',
      );
    } finally {
      setChecking(false);
    }
  };
  const refreshConfiguration = async () => {
    setRefreshing(true);
    setConnection(null);
    setConnectionError('');
    try {
      onSettingsUpdated(await api.settings());
    } catch (error) {
      setConnectionError(
        error instanceof Error ? error.message : 'Could not refresh the server configuration.',
      );
    } finally {
      setRefreshing(false);
    }
  };
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="eyebrow">MAKE YOURSELF AT HOME</div>
          <h1>
            Your workspace, explained<span className="heading-dot">.</span>
          </h1>
          <p className="page-description">
            A transparent look at what’s connected, what’s stored, and how it works.
          </p>
        </div>
      </div>
      <div className="settings-grid">
        <section className="card settings-card">
          <div className="settings-card-icon">
            <Sparkles size={23} />
          </div>
          <div className="section-title">
            <h2>AI assistance</h2>
            <span className={`pill ${connection ? 'pill-green' : 'pill-muted'}`}>
              {connection
                ? 'Connected'
                : settings?.ai_enabled
                  ? 'Key configured · Not checked'
                  : 'AI not connected'}
            </span>
          </div>
          {settings?.ai_provider && <p className="muted small-text">Provider: {providerLabel}</p>}
          <p>
            {settings?.ai_enabled
              ? `A key is configured for ${settings.ai_model}. Check the connection below before running an AI review.`
              : `Your uploaded rulebook may need AI to assess its meaning. Connect your ${isGemini ? 'Gemini' : 'OpenAI'} API key to enable these checks, suggested improvements, and cited answers.`}
          </p>
          <div className="configuration-guide">
            <h3>Connect {isGemini ? 'Gemini' : 'OpenAI'} in VS Code</h3>
            <ol>
              <li>
                Open <code>.env</code> in the project folder beside <code>package.json</code>. If it
                does not exist, copy <code>.env.example</code> and name the copy <code>.env</code>.
              </li>
              <li>
                Set these three lines, replacing the placeholder with your private API key:
                <pre>
                  <code>
                    {isGemini
                      ? 'AI_API_KEY=your_gemini_api_key\nAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta\nAI_MODEL=gemini-2.5-flash-lite'
                      : 'AI_API_KEY=your_openai_api_key\nAI_BASE_URL=https://api.openai.com/v1\nAI_MODEL=gpt-4o-mini'}
                  </code>
                </pre>
              </li>
              <li>
                Save the file. In the terminal running the app, press <kbd>Ctrl</kbd> + <kbd>C</kbd>
                , then run <code>npm run dev</code> again.
              </li>
              <li>
                Refresh the configuration below, then choose <strong>Check AI connection</strong>.
              </li>
              <li>
                Return to your document and choose <strong>Review again</strong>.
              </li>
            </ol>
            <small>
              Keep the key in <code>.env</code>; do not paste it into chat or commit it to GitHub.{' '}
              {isGemini
                ? 'Gemini free-tier availability and limits depend on your account and model. Use fictional, non-sensitive demo documents until you have checked Google’s data-use terms.'
                : 'OpenAI API billing is separate from a ChatGPT subscription.'}{' '}
              The connection check makes one small API request; document reviews also use your API
              account.
            </small>
          </div>
          <div className="button-row settings-actions">
            <button
              className="button button-primary"
              onClick={() => void checkConnection()}
              disabled={!settings?.ai_enabled || checking || refreshing}
            >
              {checking ? (
                <Spinner label="Checking connection…" />
              ) : (
                <>
                  <Sparkles size={16} /> Check AI connection
                </>
              )}
            </button>
            <button
              className="button button-secondary"
              onClick={() => void refreshConfiguration()}
              disabled={checking || refreshing}
            >
              {refreshing ? (
                <Spinner label="Refreshing…" />
              ) : (
                <>
                  <RefreshCw size={16} /> Refresh configuration
                </>
              )}
            </button>
          </div>
          {connection && (
            <div className="notice notice-success" role="status">
              <CheckCircle2 size={18} />
              <div>
                <strong>AI connection verified</strong>
                <p>
                  {connection.provider === 'gemini' && 'Gemini (direct API). '}
                  {connection.message} Model: {connection.model}. You can now run your document
                  review.
                </p>
              </div>
            </div>
          )}
          {connectionError && (
            <div className="notice notice-warning" role="alert">
              <AlertCircle size={18} />
              <p>{connectionError}</p>
            </div>
          )}
          <p className="muted small-text ai-privacy-note">
            AI reviews send document and rulebook text to your configured provider. Review proposed
            changes before applying them. A successful connection check confirms access now; each
            document still needs its own review.
          </p>
        </section>
        <section className="card settings-card">
          <div className="settings-card-icon">
            <LockKeyhole size={23} />
          </div>
          <div className="section-title">
            <h2>Workspace access</h2>
            <span className={`pill ${settings?.auth_required ? 'pill-green' : 'pill-amber'}`}>
              {settings?.auth_required ? 'Key protected' : 'Local development'}
            </span>
          </div>
          <p>
            {settings?.auth_required
              ? 'Your workspace uses access keys. A manager key is required to update the rulebook when configured. Your browser key is kept only for this tab’s session.'
              : 'This local workspace does not require a key. Before sharing it, enable production mode and set separate reviewer and manager keys on the server.'}
          </p>
          <div className="setting-data-row">
            <span>Environment</span>
            <strong>{settings?.mode || 'development'}</strong>
          </div>
          <div className="setting-data-row">
            <span>Manager authorization</span>
            <strong>
              {settings?.manager_key_required ? 'Required for rules' : 'Local access'}
            </strong>
          </div>
          {settings?.auth_required && (
            <div className="button-row settings-actions">
              <button className="button button-secondary" onClick={onAccess}>
                <KeyRound size={16} />
                Change access key
              </button>
              <button className="button button-ghost" onClick={onLogout}>
                <LogOut size={16} />
                Sign out
              </button>
            </div>
          )}
        </section>
        <section className="card settings-card">
          <div className="settings-card-icon">
            <Database size={23} />
          </div>
          <h2>Storage & search</h2>
          <p>
            Your workspace keeps extracted document text, rule definitions, review results, activity
            history, and approved search passages in your configured database directory.
          </p>
          <div className="setting-data-row">
            <span>Database</span>
            <strong>{settings?.storage || 'SQLite + FTS5'}</strong>
          </div>
          <div className="setting-data-row">
            <span>Retrieval</span>
            <strong>Full-text keyword search</strong>
          </div>
          <div className="setting-data-row">
            <span>Uploaded original files</span>
            <strong>Not retained</strong>
          </div>
          <div className="notice">
            <ShieldCheck size={17} />
            <span>
              Editing content or saving new rules removes affected documents from search until they
              pass review again.
            </span>
          </div>
        </section>
        <section className="card settings-card">
          <div className="settings-card-icon">
            <FileText size={23} />
          </div>
          <h2>Bring your documents</h2>
          <p>
            From research to reports, use the same quality workflow. Extracted text is editable;
            original document layout is not preserved.
          </p>
          <div className="format-tags">
            {(
              settings?.supported_formats || [
                'pdf',
                'docx',
                'txt',
                'md',
                'csv',
                'json',
                'html',
                'pptx',
                'xlsx',
              ]
            ).map((format) => (
              <span key={format}>{format.replace(/^\./, '').toUpperCase()}</span>
            ))}
          </div>
          <div className="setting-data-row">
            <span>Maximum file size</span>
            <strong>{settings?.max_upload_mb || 15} MB</strong>
          </div>
          <p className="muted small-text">
            Text-based PDFs are supported. Scanned images need OCR before upload. Encrypted files
            and formats outside this list cannot be read.
          </p>
        </section>
      </div>
    </>
  );
}

function CreateDocument({
  onClose,
  onCreated,
  onError,
}: {
  onClose: () => void;
  onCreated: (doc: DocumentRecord) => Promise<void>;
  onError: (error: unknown) => void;
}) {
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await onCreated(await api.create(title.trim(), text));
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Start with a blank page" onClose={onClose} wide>
      <p className="modal-description">
        Paste your content or write something new. You can review and improve it next.
      </p>
      <form onSubmit={(e) => void submit(e)}>
        <label className="field">
          <span>Document title</span>
          <input
            autoFocus
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Give your document a clear name"
            required
            maxLength={200}
          />
        </label>
        <label className="field">
          <span>Your content</span>
          <textarea
            className="create-document-text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Start writing, or paste the text you’d like to review…"
            required
            maxLength={200000}
          />
        </label>
        <div className="modal-actions">
          <button className="button button-secondary" type="button" onClick={onClose}>
            Cancel
          </button>
          <button
            className="button button-primary"
            disabled={busy || !text.trim() || !title.trim()}
          >
            {busy ? (
              <Spinner label="Creating…" />
            ) : (
              <>
                Create document <ArrowRight size={16} />
              </>
            )}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function AccessDialog({
  required,
  onClose,
  onSuccess,
}: {
  required: boolean;
  onClose: () => void;
  onSuccess: () => Promise<void>;
}) {
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    const previous = getAccessKey();
    setAccessKey(key.trim());
    try {
      await onSuccess();
    } catch (err) {
      setAccessKey(previous);
      setError(err instanceof Error ? err.message : 'Could not unlock the workspace.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Welcome to your workspace" onClose={onClose}>
      <div className="access-icon">
        <KeyRound size={28} />
      </div>
      <p className="modal-description">
        {required
          ? 'Enter your reviewer or manager access key. Ask your workspace owner if you need one.'
          : 'This workspace is running locally. Access keys can be configured on the server before sharing.'}
      </p>
      <form onSubmit={(e) => void submit(e)}>
        <label className="field">
          <span>Workspace access key</span>
          <input
            type="password"
            autoComplete="off"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            placeholder="Enter your access key"
            required
            autoFocus
          />
        </label>
        {error && (
          <div className="notice notice-warning" role="alert">
            <AlertCircle size={17} />
            <span>{error}</span>
          </div>
        )}
        <button
          type="submit"
          className="button button-primary full-width"
          disabled={busy || !key.trim()}
        >
          {busy ? (
            <Spinner label="Checking access…" />
          ) : (
            <>
              Open workspace <ArrowRight size={16} />
            </>
          )}
        </button>
      </form>
      <p className="access-note">
        <LockKeyhole size={13} />
        Stored for this browser tab’s session only.
      </p>
    </Modal>
  );
}
