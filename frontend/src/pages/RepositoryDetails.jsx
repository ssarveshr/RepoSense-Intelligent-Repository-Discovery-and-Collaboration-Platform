import { useEffect, useState } from 'react';
import { useParams, useLocation, useNavigate, Link } from 'react-router-dom';
import CollaborationHub from './CollaborationHub';
import { ArrowLeftIcon, FolderIcon, StarIcon } from '../components/icons';
import { fetchRepositoryDetails, summarizeRepo } from '../services/api';

export default function RepositoryDetails() {
  const { id } = useParams();
  const location = useLocation();
  const navigate = useNavigate();

  const [repo, setRepo] = useState(location.state?.repo || null);
  const [loadingRepo, setLoadingRepo] = useState(!location.state?.repo);
  const [repoError, setRepoError] = useState('');
  const [activeView, setActiveView] = useState('overview');

  const [aiSummary, setAiSummary] = useState(null);
  const [loadingSummary, setLoadingSummary] = useState(false);
  const [summaryError, setSummaryError] = useState('');
  const [copiedClone, setCopiedClone] = useState(false);

  useEffect(() => {
    if (!id) return undefined;
    let cancelled = false;

    async function load() {
      if (!location.state?.repo) {
        setLoadingRepo(true);
      }
      setRepoError('');
      try {
        const data = await fetchRepositoryDetails(id);
        if (cancelled) return;
        if (data.status === 'success' && data.repository) {
          setRepo((prev) => ({ ...(prev || {}), ...data.repository }));
        } else if (!location.state?.repo) {
          setRepoError(data.message || 'Repository could not be loaded.');
        }
      } catch (err) {
        if (!cancelled && !location.state?.repo) {
          setRepoError(err.message || 'Failed to load repository details.');
        }
      } finally {
        if (!cancelled) setLoadingRepo(false);
      }
    }

    load();
    return () => {
      cancelled = true;
    };
  }, [id, location.state?.repo]);

  const handleGenerateSummary = async () => {
    if (!repo?.url) return;
    setLoadingSummary(true);
    setSummaryError('');
    try {
      const data = await summarizeRepo(repo.url);
      if (data.status === 'error') {
        setSummaryError(data.message || 'Failed to generate AI summary.');
      } else {
        setAiSummary(data.summary);
      }
    } catch (err) {
      setSummaryError(err.message || 'Failed to connect to summarization service.');
    } finally {
      setLoadingSummary(false);
    }
  };

  const handleCopyClone = async () => {
    const cloneUrl = repo?.clone_url || (repo?.url ? `${repo.url}.git` : '');
    if (!cloneUrl) return;
    try {
      await navigator.clipboard.writeText(`git clone ${cloneUrl}`);
      setCopiedClone(true);
      setTimeout(() => setCopiedClone(false), 2000);
    } catch {
      window.open(repo.url, '_blank', 'noreferrer');
    }
  };

  if (loadingRepo) {
    return (
      <div className="space-y-6 animate-fade-in-up">
        <Link to="/" className="inline-flex items-center text-sm font-medium text-gray-500 dark:text-gray-400 hover:text-blue-600 dark:hover:text-blue-400 transition-colors">
          <ArrowLeftIcon /> Back to discover
        </Link>
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-3xl p-12 text-center text-gray-500">
          Loading repository details…
        </div>
      </div>
    );
  }

  if (repoError || !repo) {
    return (
      <div className="space-y-6 animate-fade-in-up">
        <Link to="/" className="inline-flex items-center text-sm font-medium text-gray-500 dark:text-gray-400 hover:text-blue-600 dark:hover:text-blue-400 transition-colors">
          <ArrowLeftIcon /> Back to discover
        </Link>
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-3xl p-8 text-red-700 dark:text-red-300">
          {repoError || 'Repository not found.'}
        </div>
      </div>
    );
  }

  const techStack = aiSummary?.technical_details?.tech_stack || aiSummary?.tech_stack || [];
  const topics = Array.isArray(repo.topics) ? repo.topics : [];
  const displayTech = techStack.length > 0 ? techStack : [repo.language, ...topics].filter(Boolean);
  const summaryText =
    aiSummary?.what_it_does && aiSummary.what_it_does !== '-'
      ? aiSummary.what_it_does
      : aiSummary?.purpose || '';
  const owner = repo.owner || (repo.full_name ? repo.full_name.split('/')[0] : '');

  return (
    <div className="space-y-8 animate-fade-in-up">
      <Link to="/" className="inline-flex items-center text-sm font-medium text-gray-500 dark:text-gray-400 hover:text-blue-600 dark:hover:text-blue-400 transition-colors">
        <ArrowLeftIcon /> Back to discover
      </Link>

      <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-3xl p-8 shadow-sm">
        {/* Repo Header */}
        <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4 border-b border-gray-100 dark:border-gray-800 pb-6 mb-6">
          <div className="flex items-center space-x-4 min-w-0">
            <div className="p-3 bg-blue-50 dark:bg-blue-900/20 rounded-xl border border-blue-100 dark:border-blue-800/50 shrink-0">
              <FolderIcon />
            </div>
            <div className="min-w-0">
              <h1 className="text-3xl font-extrabold truncate">{repo.full_name || repo.name}</h1>
              <div className="flex flex-wrap items-center gap-3 text-sm mt-1">
                {(repo.language || repo.category) && (
                  <span className="font-medium text-blue-600 dark:text-blue-400">
                    {repo.language || repo.category}
                  </span>
                )}
                {repo.stars !== undefined && (
                  <span className="inline-flex items-center gap-1 text-gray-600 dark:text-gray-400">
                    <StarIcon /> {Number(repo.stars).toLocaleString()}
                  </span>
                )}
                {repo.forks !== undefined && (
                  <span className="text-gray-500 dark:text-gray-400">
                    {Number(repo.forks).toLocaleString()} forks
                  </span>
                )}
                {repo.license && (
                  <span className="text-xs px-2 py-0.5 rounded bg-gray-100 dark:bg-gray-800 text-gray-600 dark:text-gray-300">
                    {repo.license}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap gap-2 shrink-0">
            {repo.url && (
              <button
                type="button"
                onClick={() => navigate('/ai-agent', { state: { repoUrl: repo.url } })}
                className="px-4 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white font-semibold rounded-xl text-sm transition-colors shadow-md"
              >
                Audit Bugs
              </button>
            )}
            <button
              type="button"
              onClick={handleCopyClone}
              disabled={!repo.clone_url && !repo.url}
              className="px-6 py-2.5 bg-gray-900 dark:bg-gray-100 text-white dark:text-gray-900 font-semibold rounded-xl hover:scale-105 transition-transform shadow-md text-sm disabled:opacity-50"
            >
              {copiedClone ? 'Copied git clone!' : 'Copy Clone Command'}
            </button>
            {repo.url && (
              <a
                href={repo.url}
                target="_blank"
                rel="noreferrer"
                className="px-4 py-2.5 border border-gray-300 dark:border-gray-700 text-gray-800 dark:text-gray-200 font-semibold rounded-xl hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors text-sm"
              >
                View on GitHub
              </a>
            )}
          </div>
        </div>

        {/* Tab Navigation */}
        <div className="flex space-x-6 border-b border-gray-200 dark:border-gray-800 mb-8 overflow-x-auto">
          {['overview', 'discussions'].map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setActiveView(tab)}
              className={`pb-3 text-sm font-bold uppercase tracking-wider transition-colors whitespace-nowrap
                ${activeView === tab 
                  ? 'border-b-2 border-indigo-600 text-indigo-600 dark:border-indigo-400 dark:text-indigo-400' 
                  : 'text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-200'}`}
            >
              {tab}
            </button>
          ))}
        </div>

        {/* Dynamic View Rendering */}
        {activeView === 'overview' ? (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-8 animate-fade-in-up">
            <div className="lg:col-span-2 space-y-8">
              <section className="space-y-4">
                <h2 className="text-xl font-bold border-l-4 border-gray-400 pl-3">Description</h2>
                <p className="text-gray-600 dark:text-gray-300 leading-relaxed">
                  {repo.description || 'No description provided on GitHub.'}
                </p>
              </section>

              <section className="space-y-4">
                <div className="flex items-center justify-between gap-4">
                  <h2 className="text-xl font-bold border-l-4 border-blue-500 pl-3">AI-Generated Summary</h2>
                  <button
                    type="button"
                    onClick={handleGenerateSummary}
                    disabled={loadingSummary || !repo.url}
                    className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold rounded-xl transition-colors disabled:opacity-50"
                  >
                    {loadingSummary ? 'Analyzing…' : (aiSummary ? 'Regenerate Summary' : 'Generate AI Summary')}
                  </button>
                </div>

                {summaryError && (
                  <p className="text-sm text-red-600 dark:text-red-400">{summaryError}</p>
                )}

                {summaryText ? (
                  <p className="text-gray-600 dark:text-gray-300 leading-relaxed bg-blue-50/50 dark:bg-gray-800/50 p-5 rounded-2xl border border-blue-100 dark:border-gray-700 whitespace-pre-wrap">
                    {summaryText}
                  </p>
                ) : (
                  <div className="text-sm text-gray-500 dark:text-gray-400 bg-gray-50 dark:bg-gray-800/40 p-5 rounded-2xl border border-gray-200 dark:border-gray-700">
                    {loadingSummary
                      ? 'Fetching repository structure and analyzing source files…'
                      : 'Click "Generate AI Summary" to analyze this repository with the AI summarizer.'}
                  </div>
                )}
              </section>

              {aiSummary?.how_to_run && (
                <section className="space-y-4">
                  <h2 className="text-xl font-bold border-l-4 border-indigo-500 pl-3">Setup Instructions</h2>
                  <div className="bg-gray-900 text-gray-100 p-5 rounded-2xl overflow-x-auto font-mono text-sm leading-relaxed shadow-inner border border-gray-800">
                    <pre className="whitespace-pre-wrap">{aiSummary.how_to_run}</pre>
                  </div>
                </section>
              )}
            </div>

            <div className="space-y-8">
              <section className="space-y-4 bg-gray-50 dark:bg-gray-800/50 p-5 rounded-2xl border border-gray-100 dark:border-gray-700">
                <h3 className="text-lg font-bold">Tech Stack &amp; Topics</h3>
                {displayTech.length > 0 ? (
                  <div className="flex flex-wrap gap-2">
                    {displayTech.map((t, i) => (
                      <span key={i} className="px-3 py-1.5 text-sm font-medium bg-white dark:bg-gray-900 text-gray-700 dark:text-gray-300 rounded-lg shadow-sm border border-gray-200 dark:border-gray-700">
                        {t}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-gray-500">No tech stack or topics reported yet.</p>
                )}
              </section>

              <section className="space-y-3 bg-gray-50 dark:bg-gray-800/50 p-5 rounded-2xl border border-gray-100 dark:border-gray-700 text-sm">
                <h3 className="text-lg font-bold">Repository Info</h3>
                <div className="flex justify-between">
                  <span className="text-gray-500">Default Branch</span>
                  <span className="font-mono font-semibold">{repo.default_branch || '—'}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-gray-500">Open Issues</span>
                  <span className="font-semibold">{repo.open_issues_count !== undefined ? Number(repo.open_issues_count).toLocaleString() : '—'}</span>
                </div>
                {repo.watchers !== undefined && (
                  <div className="flex justify-between">
                    <span className="text-gray-500">Watchers</span>
                    <span className="font-semibold">{Number(repo.watchers).toLocaleString()}</span>
                  </div>
                )}
                {repo.homepage && (
                  <div className="pt-2 border-t border-gray-200 dark:border-gray-700">
                    <a
                      href={repo.homepage}
                      target="_blank"
                      rel="noreferrer"
                      className="text-blue-600 dark:text-blue-400 hover:underline truncate block"
                    >
                      {repo.homepage}
                    </a>
                  </div>
                )}
              </section>
            </div>
          </div>
        ) : (
          <div className="animate-fade-in-up">
            <CollaborationHub
              repoName={repo.name}
              owner={owner}
              repoUrl={repo.url}
              openIssuesCount={repo.open_issues_count}
            />
          </div>
        )}
      </div>
    </div>
  );
}
