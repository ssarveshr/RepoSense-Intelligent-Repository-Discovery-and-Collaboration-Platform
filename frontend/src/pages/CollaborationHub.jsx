import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchRepositoryIssues } from '../services/api';
import { listMeetings } from '../services/meetingApi';
import { useProfileAuth } from '../providers/profileAuthContext.js';
import { formatRelativeTime } from '../components/profile/profileUtils.js';
import { launchMeetingInNewTab } from '../utils/openMeetingTab.js';

const ChatBubbleIcon = () => (
  <svg className="w-5 h-5 text-blue-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
  </svg>
);

const UserIcon = () => (
  <svg className="w-4 h-4 text-gray-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
  </svg>
);

const TABS = [
  { id: 'trending', label: 'Most Discussed', state: 'open', sort: 'comments' },
  { id: 'latest', label: 'Latest Open', state: 'open', sort: 'created' },
  { id: 'closed', label: 'Closed', state: 'closed', sort: 'updated' },
];

export default function CollaborationHub({ repoName, owner, repoUrl, openIssuesCount }) {
  const { isSignedIn, isLoaded, getAuthToken } = useProfileAuth();
  const [activeTab, setActiveTab] = useState('trending');
  const [issues, setIssues] = useState([]);
  const [stats, setStats] = useState({ contributors: null, open_issues: openIssuesCount ?? null, closed_issues: null });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [activeMeetings, setActiveMeetings] = useState([]);

  const tabConfig = useMemo(
    () => TABS.find((t) => t.id === activeTab) || TABS[0],
    [activeTab],
  );

  useEffect(() => {
    if (!owner || !repoName) return undefined;
    let cancelled = false;

    async function load() {
      setLoading(true);
      setError('');
      try {
        const data = await fetchRepositoryIssues(owner, repoName, {
          state: tabConfig.state,
          sort: tabConfig.sort,
          perPage: 15,
        });
        if (cancelled) return;
        if (data.status === 'error') {
          setError(data.message || 'Unable to load issues from GitHub.');
          setIssues([]);
        } else {
          setIssues(Array.isArray(data.issues) ? data.issues : []);
          if (data.stats) {
            setStats({
              contributors: data.stats.contributors ?? null,
              open_issues: data.stats.open_issues ?? openIssuesCount ?? null,
              closed_issues: data.stats.closed_issues ?? null,
            });
          }
        }
      } catch (err) {
        if (!cancelled) {
          setError(err.message || 'Failed to load repository discussions.');
          setIssues([]);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    load();
    return () => {
      cancelled = true;
    };
  }, [owner, repoName, tabConfig.state, tabConfig.sort, openIssuesCount]);

  useEffect(() => {
    if (!isLoaded || !isSignedIn) {
      setActiveMeetings([]);
      return undefined;
    }

    let cancelled = false;
    (async () => {
      try {
        const token = await getAuthToken();
        if (!token) return;
        const meetings = await listMeetings(token);
        if (!cancelled && Array.isArray(meetings)) {
          const matching = meetings.filter(
            (m) =>
              m.status !== 'ended' &&
              (!repoName ||
                m.repository_name?.toLowerCase() === repoName.toLowerCase() ||
                m.repository_url?.toLowerCase() === repoUrl?.toLowerCase()),
          );
          setActiveMeetings(matching);
        }
      } catch {
        if (!cancelled) setActiveMeetings([]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [isLoaded, isSignedIn, getAuthToken, repoName, repoUrl]);

  const newIssueUrl = repoUrl ? `${repoUrl.replace(/\/+$/, '')}/issues/new` : null;

  return (
    <div className="space-y-8 animate-fade-in-up">
      <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <h2 className="text-2xl font-extrabold pb-2">
            Discussions &amp; Issues in {repoName || 'Repository'}
          </h2>
          <p className="text-gray-600 dark:text-gray-400">
            Live issues from GitHub and active RepoSense collaboration meetings.
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Link
            to="/meetings"
            state={{ githubUrl: repoUrl, repoName }}
            className="px-6 py-2.5 bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-700 hover:to-indigo-700 text-white font-semibold rounded-xl transition-all hover:-translate-y-0.5 shadow-md flex items-center space-x-2 text-sm"
          >
            <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
              <path d="M15 10l4.553-2.276A1 1 0 0121 8.618v6.764a1 1 0 01-1.447.894L15 14M5 18h8a2 2 0 002-2V8a2 2 0 00-2-2H5a2 2 0 00-2 2v8a2 2 0 002 2z" />
            </svg>
            <span>Start Meeting &amp; Invite Collaborators</span>
          </Link>
          {newIssueUrl && (
            <a
              href={newIssueUrl}
              target="_blank"
              rel="noreferrer"
              className="px-6 py-2.5 bg-gray-200 dark:bg-gray-800 hover:bg-gray-300 dark:hover:bg-gray-700 text-gray-900 dark:text-white font-semibold rounded-xl transition-all shadow-sm text-sm"
            >
              New Issue on GitHub
            </a>
          )}
        </div>
      </div>

      <div className="flex space-x-2 border-b border-gray-200 dark:border-gray-800 pb-1">
        {TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setActiveTab(tab.id)}
            className={`px-4 py-2 font-medium text-sm transition-colors rounded-t-lg
              ${activeTab === tab.id 
                ? 'border-b-2 border-blue-600 text-blue-600 dark:border-blue-400 dark:text-blue-400'
                : 'text-gray-500 hover:text-gray-700 hover:bg-gray-100 dark:hover:bg-gray-800 dark:text-gray-400'}`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
        <div className="md:col-span-2 space-y-4">
          {loading && (
            <div className="p-8 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl text-center text-gray-500 text-sm">
              Loading issues from GitHub…
            </div>
          )}

          {!loading && error && (
            <div className="p-6 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-2xl text-red-700 dark:text-red-300 text-sm">
              {error}
            </div>
          )}

          {!loading && !error && issues.length === 0 && (
            <div className="p-8 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl text-center text-gray-500 text-sm">
              No {tabConfig.state} issues found for this repository.
            </div>
          )}

          {!loading && !error && issues.map((issue) => (
            <a
              key={issue.id}
              href={issue.url}
              target="_blank"
              rel="noreferrer"
              className="block p-6 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl hover:border-blue-300 dark:hover:border-blue-700 transition-colors shadow-sm"
            >
              <div className="flex justify-between items-start gap-4">
                <div className="space-y-2 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${
                      issue.state === 'open'
                        ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300'
                        : 'bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300'
                    }`}>
                      {issue.is_pr ? 'PR' : issue.state} #{issue.number}
                    </span>
                  </div>
                  <h3 className="text-lg font-bold hover:text-blue-600 dark:hover:text-blue-400 transition-colors">
                    {issue.title}
                  </h3>
                  <div className="flex flex-wrap items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
                    {issue.author && (
                      <span className="flex items-center space-x-1 shrink-0 bg-gray-100 dark:bg-gray-800 px-2 py-1 rounded-full text-xs font-semibold">
                        <UserIcon /> <span className="ml-1">{issue.author}</span>
                      </span>
                    )}
                    {issue.created_at && (
                      <span>• {formatRelativeTime(issue.created_at)}</span>
                    )}
                  </div>
                  {issue.labels && issue.labels.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {issue.labels.map((tag) => (
                        <span key={tag} className="text-xs font-medium text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-900/20 px-2.5 py-1 rounded-lg">
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
                <div className="flex items-center space-x-1 text-gray-500 dark:text-gray-400 bg-gray-50 dark:bg-gray-800 px-3 py-1.5 rounded-xl border border-gray-100 dark:border-gray-700 shrink-0">
                  <ChatBubbleIcon />
                  <span className="font-semibold text-sm">{issue.comments}</span>
                </div>
              </div>
            </a>
          ))}
        </div>

        <div className="space-y-6">
          {activeMeetings.length > 0 && (
            <div className="p-6 bg-gradient-to-br from-emerald-500/10 to-teal-500/10 border border-emerald-500/30 rounded-2xl shadow-sm">
              <h3 className="font-bold text-base text-emerald-800 dark:text-emerald-300 mb-3 flex items-center justify-between">
                <span>Active RepoSense Meetings</span>
                <span className="text-xs bg-emerald-500 text-white px-2 py-0.5 rounded-full font-bold">Live</span>
              </h3>
              <div className="space-y-2">
                {activeMeetings.map((meeting) => (
                  <div key={meeting.id} className="p-3 bg-white dark:bg-gray-900 border border-emerald-500/20 rounded-xl text-xs flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="font-bold text-gray-900 dark:text-white truncate">{meeting.title}</p>
                      <p className="text-gray-500 font-mono text-[10px]">{meeting.short_code}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => launchMeetingInNewTab(meeting.id)}
                      className="px-3 py-1 bg-emerald-600 hover:bg-emerald-700 text-white font-bold rounded-lg text-[11px] shrink-0"
                    >
                      Join
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="p-6 bg-gradient-to-br from-indigo-50 to-blue-50 dark:from-gray-900 dark:to-gray-800 rounded-2xl border border-indigo-100 dark:border-gray-700">
            <h3 className="font-bold text-lg mb-3">Repo Stats</h3>
            <ul className="space-y-3 text-sm font-medium">
              <li className="flex justify-between text-gray-600 dark:text-gray-400">
                <span>Contributors</span>
                <span className="text-gray-900 dark:text-white font-bold">
                  {stats.contributors !== null ? Number(stats.contributors).toLocaleString() : '—'}
                </span>
              </li>
              <li className="flex justify-between text-gray-600 dark:text-gray-400">
                <span>Open Issues</span>
                <span className="text-gray-900 dark:text-white font-bold">
                  {stats.open_issues !== null ? Number(stats.open_issues).toLocaleString() : '—'}
                </span>
              </li>
              <li className="flex justify-between text-gray-600 dark:text-gray-400">
                <span>Closed Issues</span>
                <span className="text-gray-900 dark:text-white font-bold">
                  {stats.closed_issues !== null ? Number(stats.closed_issues).toLocaleString() : '—'}
                </span>
              </li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  );
}
