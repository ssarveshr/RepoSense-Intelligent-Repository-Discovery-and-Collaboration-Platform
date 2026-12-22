import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useProfile } from '../hooks/useProfile.js';
import { useGitHubProfile } from '../hooks/useGitHubProfile.js';
import { useGitHubConnection } from '../hooks/useGitHubConnection.js';
import { useProfileAuth } from '../providers/profileAuthContext.js';
import { getProfileActivity } from '../services/meetingApi.js';
import { formatRelativeTime } from '../components/profile/profileUtils.js';

const CheckCircleIcon = () => (
  <svg className="w-5 h-5 text-green-500 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
  </svg>
);

const UserIcon = ({ className = 'w-12 h-12 text-gray-400' }) => (
  <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor">
    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
  </svg>
);

export default function Profile() {
  const { isSignedIn, isLoaded, clerkEnabled, getAuthToken } = useProfileAuth();
  const { profile, loading: profileLoading, error: profileError, saveProfile } = useProfile();
  const { data: githubData, loading: githubLoading, error: githubError, reload: reloadGithub } = useGitHubProfile();
  const { connectGitHub, disconnect: disconnectGitHub } = useGitHubConnection();

  const [meetingActivity, setMeetingActivity] = useState([]);
  const [meetingActivityError, setMeetingActivityError] = useState('');
  const [isEditing, setIsEditing] = useState(false);
  const [editUsername, setEditUsername] = useState('');
  const [editBio, setEditBio] = useState('');
  const [editSkills, setEditSkills] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState('');
  const [saveError, setSaveError] = useState('');
  const [connecting, setConnecting] = useState(false);

  useEffect(() => {
    if (!isLoaded || !isSignedIn) {
      setMeetingActivity([]);
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        const token = await getAuthToken();
        if (!token) return;
        const data = await getProfileActivity(token);
        if (!cancelled) {
          setMeetingActivity(Array.isArray(data?.items) ? data.items : []);
          setMeetingActivityError('');
        }
      } catch (err) {
        if (!cancelled) {
          setMeetingActivityError(err.message || 'Unable to load activity.');
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [isLoaded, isSignedIn, getAuthToken]);

  const openEditor = () => {
    setEditUsername(profile.clerkUsername || '');
    setEditBio(profile.bio || '');
    setEditSkills((profile.skills || []).join(', '));
    setSaveMessage('');
    setSaveError('');
    setIsEditing(true);
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    setSaving(true);
    setSaveError('');
    setSaveMessage('');
    const parsedSkills = editSkills
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);

    const result = await saveProfile({
      username: editUsername,
      bio: editBio.trim(),
      skills: parsedSkills,
    });

    setSaving(false);
    if (result.ok) {
      setSaveMessage(result.message || 'Profile updated.');
      setIsEditing(false);
    } else {
      setSaveError(result.error || 'Could not save profile changes.');
    }
  };

  const handleConnectGitHub = async () => {
    setConnecting(true);
    setSaveError('');
    try {
      await connectGitHub();
    } catch (err) {
      setSaveError(err.message || 'Could not start GitHub connection.');
      setConnecting(false);
    }
  };

  const handleDisconnectGitHub = async () => {
    setSaveError('');
    try {
      await disconnectGitHub();
      reloadGithub();
    } catch (err) {
      setSaveError(err.message || 'Could not disconnect GitHub.');
    }
  };

  const ghProfile = githubData?.connected ? githubData.profile : null;
  const ghRepos = githubData?.connected && Array.isArray(githubData.repositories) ? githubData.repositories : [];
  const ghActivity = githubData?.connected && Array.isArray(githubData.activity) ? githubData.activity : [];
  const ghLanguages = githubData?.connected && Array.isArray(githubData.languages) ? githubData.languages : [];

  const displayName =
    profile.displayName ||
    ghProfile?.name ||
    ghProfile?.login ||
    (isSignedIn ? 'Account' : 'Not signed in');

  const displayHandle =
    profile.usernameHandle ||
    (githubData?.github_username ? `@${githubData.github_username}` : '');

  const avatarUrl = profile.imageUrl || ghProfile?.avatarUrl || ghProfile?.avatar_url || null;
  const bio = profile.bio || ghProfile?.bio || '';

  return (
    <div className="space-y-12 animate-fade-in-up max-w-4xl mx-auto">
      {!isSignedIn && isLoaded && (
        <div className="p-5 rounded-2xl bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800/50 text-amber-800 dark:text-amber-200 text-sm">
          {clerkEnabled
            ? 'Sign in to load your profile, saved skills, GitHub account, and meeting activity.'
            : 'Authentication is not configured. Configure Clerk keys in the frontend environment to enable user profiles.'}
        </div>
      )}

      {saveMessage && (
        <div className="p-4 rounded-2xl bg-emerald-50 dark:bg-emerald-900/20 border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 text-sm font-medium">
          {saveMessage}
        </div>
      )}

      {(saveError || profileError) && (
        <div className="p-4 rounded-2xl bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 text-sm font-medium">
          {saveError || profileError}
        </div>
      )}

      <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-3xl p-8 shadow-sm relative overflow-hidden">
        <div className="absolute top-0 right-0 -mt-16 -mr-16 w-64 h-64 bg-gradient-to-br from-blue-400/20 to-indigo-500/20 rounded-full blur-3xl mix-blend-multiply dark:mix-blend-lighten pointer-events-none"></div>

        <div className="relative z-10 flex flex-col md:flex-row items-center md:items-start gap-8">
          <div className="w-32 h-32 rounded-full bg-gray-100 dark:bg-gray-800 border-4 border-white dark:border-gray-900 shadow-xl flex items-center justify-center overflow-hidden shrink-0">
            {avatarUrl ? (
              <img src={avatarUrl} alt={displayName} className="w-full h-full object-cover" />
            ) : profile.initials ? (
              <span className="text-3xl font-extrabold text-gray-600 dark:text-gray-300">{profile.initials}</span>
            ) : (
              <UserIcon className="w-16 h-16 text-gray-400" />
            )}
          </div>

          <div className="flex-1 text-center md:text-left space-y-4 pt-2 min-w-0">
            <div>
              <h1 className="text-3xl font-extrabold">
                {profileLoading ? 'Loading…' : displayName}
              </h1>
              {displayHandle && (
                <p className="text-gray-500 font-medium">{displayHandle}</p>
              )}
            </div>

            {bio ? (
              <p className="text-gray-600 dark:text-gray-300 max-w-lg leading-relaxed">{bio}</p>
            ) : (
              <p className="text-gray-400 italic text-sm">
                {isSignedIn ? 'No bio added yet.' : ''}
              </p>
            )}

            {profile.skills.length > 0 && (
              <div className="flex flex-wrap gap-2 justify-center md:justify-start pt-2">
                {profile.skills.map((skill) => (
                  <span
                    key={skill}
                    className="px-3 py-1 bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300 text-sm font-semibold rounded-full border border-blue-200 dark:border-blue-800/50"
                  >
                    {skill}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="flex flex-col gap-2 shrink-0">
            {isSignedIn && (
              <button
                type="button"
                onClick={openEditor}
                className="px-5 py-2 border-2 border-gray-200 dark:border-gray-700 font-bold rounded-xl hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors"
              >
                Edit Profile
              </button>
            )}
            {isSignedIn && (
              githubData?.connected ? (
                <button
                  type="button"
                  onClick={handleDisconnectGitHub}
                  className="px-5 py-2 text-xs font-semibold text-red-600 dark:text-red-400 border border-red-200 dark:border-red-900/50 rounded-xl hover:bg-red-50 dark:hover:bg-red-950/30 transition-colors"
                >
                  Disconnect GitHub
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleConnectGitHub}
                  disabled={connecting}
                  className="px-5 py-2 text-xs font-bold bg-gray-900 dark:bg-white text-white dark:text-gray-900 rounded-xl hover:opacity-90 transition-opacity disabled:opacity-50"
                >
                  {connecting ? 'Connecting…' : 'Connect GitHub'}
                </button>
              )
            )}
          </div>
        </div>

        {isEditing && (
          <form onSubmit={handleSaveProfile} className="relative z-10 mt-8 pt-6 border-t border-gray-200 dark:border-gray-800 space-y-4">
            <h3 className="text-lg font-bold">Edit Profile</h3>
            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-gray-500 mb-1">
                Username
              </label>
              <input
                type="text"
                value={editUsername}
                onChange={(e) => setEditUsername(e.target.value)}
                placeholder="Username"
                className="w-full px-4 py-2.5 rounded-xl border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-sm focus:ring-2 focus:ring-blue-500 outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-gray-500 mb-1">
                Bio
              </label>
              <textarea
                rows={3}
                value={editBio}
                onChange={(e) => setEditBio(e.target.value)}
                placeholder="Tell collaborators about yourself"
                className="w-full px-4 py-2.5 rounded-xl border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-sm focus:ring-2 focus:ring-blue-500 outline-none resize-none"
              />
            </div>
            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-gray-500 mb-1">
                Skills (comma-separated)
              </label>
              <input
                type="text"
                value={editSkills}
                onChange={(e) => setEditSkills(e.target.value)}
                placeholder="e.g. Python, React, FastAPI"
                className="w-full px-4 py-2.5 rounded-xl border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 text-sm focus:ring-2 focus:ring-blue-500 outline-none"
              />
            </div>
            <div className="flex gap-3">
              <button
                type="submit"
                disabled={saving}
                className="px-6 py-2.5 bg-blue-600 hover:bg-blue-700 text-white font-bold rounded-xl text-sm disabled:opacity-50"
              >
                {saving ? 'Saving…' : 'Save Changes'}
              </button>
              <button
                type="button"
                onClick={() => setIsEditing(false)}
                className="px-6 py-2.5 bg-gray-200 dark:bg-gray-800 font-semibold rounded-xl text-sm hover:bg-gray-300 dark:hover:bg-gray-700"
              >
                Cancel
              </button>
            </div>
          </form>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
        <div className="md:col-span-1 space-y-6">
          <h2 className="text-xl font-bold border-l-4 border-indigo-500 pl-3">Stats Hub</h2>
          <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl p-6 shadow-sm flex flex-col gap-4">
            <div className="flex justify-between items-center border-b border-gray-100 dark:border-gray-800 pb-3">
              <span className="text-gray-600 dark:text-gray-400 font-medium">Public Repos</span>
              <span className="text-2xl font-bold">
                {githubLoading ? '…' : (githubData?.connected ? (githubData.total_repositories ?? ghRepos.length) : '—')}
              </span>
            </div>
            <div className="flex justify-between items-center border-b border-gray-100 dark:border-gray-800 pb-3">
              <span className="text-gray-600 dark:text-gray-400 font-medium">Followers</span>
              <span className="text-2xl font-bold">
                {githubLoading ? '…' : (ghProfile?.followers ?? '—')}
              </span>
            </div>
            <div className="flex justify-between items-center">
              <span className="text-gray-600 dark:text-gray-400 font-medium">Hosted Meetings</span>
              <span className="text-2xl font-bold">
                {isSignedIn ? meetingActivity.length : '—'}
              </span>
            </div>
          </div>

          {ghLanguages.length > 0 && (
            <>
              <h2 className="text-xl font-bold border-l-4 border-purple-500 pl-3">Top Languages</h2>
              <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl p-6 shadow-sm flex flex-wrap gap-2">
                {ghLanguages.map((lang) => (
                  <span
                    key={lang.name || lang.language}
                    className="px-3 py-1 bg-purple-50 dark:bg-purple-900/30 text-purple-700 dark:text-purple-300 text-xs font-semibold rounded-full border border-purple-200 dark:border-purple-800/50"
                  >
                    {lang.name || lang.language}
                    {lang.count ? ` (${lang.count})` : ''}
                  </span>
                ))}
              </div>
            </>
          )}

          <h2 className="text-xl font-bold border-l-4 border-green-500 pl-3 mt-8">Quick Actions</h2>
          <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl p-6 shadow-sm flex flex-col gap-3">
            <Link to="/meetings" className="w-full flex items-center justify-center space-x-2 py-3 px-4 bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-700 hover:to-indigo-700 text-white rounded-xl font-bold transition-all transform hover:scale-105 shadow-md text-sm">
              <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
                <path d="M15 10l4.553-2.276A1 1 0 0121 8.618v6.764a1 1 0 01-1.447.894L15 14M5 18h8a2 2 0 002-2V8a2 2 0 00-2-2H5a2 2 0 00-2 2v8a2 2 0 002 2z" />
              </svg>
              <span>Start Collaboration Meeting</span>
            </Link>
            <Link to="/github-summarizer" className="w-full text-center py-2.5 px-4 bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 text-gray-800 dark:text-gray-200 rounded-xl font-semibold text-sm transition-colors">
              Summarize a GitHub Repo
            </Link>
          </div>
        </div>

        <div className="md:col-span-2 space-y-6">
          <h2 className="text-xl font-bold border-l-4 border-blue-500 pl-3">Recent Activity</h2>

          {githubError && (
            <p className="text-sm text-amber-600 dark:text-amber-400">{githubError}</p>
          )}
          {meetingActivityError && (
            <p className="text-sm text-amber-600 dark:text-amber-400">{meetingActivityError}</p>
          )}

          <div className="space-y-4">
            {ghActivity.map((act, i) => (
              <div key={act.id || `gh-${i}`} className="flex items-start space-x-4 p-5 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl shadow-sm hover:shadow-md transition-shadow">
                <div className="mt-1">
                  <CheckCircleIcon />
                </div>
                <div className="min-w-0">
                  <h4 className="font-semibold">
                    {act.type || act.action || 'GitHub Event'}{' '}
                    {act.repo && (
                      <>
                        <span className="text-gray-400 font-normal">in</span>{' '}
                        <a
                          href={act.url || `https://github.com/${act.repo}`}
                          target="_blank"
                          rel="noreferrer"
                          className="text-blue-600 dark:text-blue-400 hover:underline"
                        >
                          {act.repo}
                        </a>
                      </>
                    )}
                  </h4>
                  {(act.createdAt || act.created_at || act.timestamp) && (
                    <p className="text-sm text-gray-500 mt-1">
                      {formatRelativeTime(act.createdAt || act.created_at || act.timestamp)}
                    </p>
                  )}
                </div>
              </div>
            ))}

            {meetingActivity.map((item) => (
              <div key={item.id} className="flex items-start space-x-4 p-5 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl shadow-sm hover:shadow-md transition-shadow">
                <div className="mt-1">
                  <CheckCircleIcon />
                </div>
                <div className="min-w-0">
                  <h4 className="font-semibold">
                    {item.kind === 'completed' ? 'Completed meeting' : 'Hosted meeting'}:{' '}
                    <span className="text-indigo-600 dark:text-indigo-400">{item.title}</span>
                  </h4>
                  {item.timestamp && (
                    <p className="text-sm text-gray-500 mt-1">{formatRelativeTime(item.timestamp)}</p>
                  )}
                </div>
              </div>
            ))}

            {!githubLoading && ghActivity.length === 0 && meetingActivity.length === 0 && (
              <div className="p-8 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl text-center text-gray-500 text-sm">
                {isSignedIn
                  ? 'No recent activity yet. Connect your GitHub account or host a meeting to see updates here.'
                  : 'Sign in to view your activity feed.'}
              </div>
            )}
          </div>

          {ghRepos.length > 0 && (
            <div className="space-y-4 pt-4">
              <h2 className="text-xl font-bold border-l-4 border-emerald-500 pl-3">Your GitHub Repositories</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {ghRepos.map((repo) => (
                  <a
                    key={repo.id || repo.fullName || repo.name}
                    href={repo.url || repo.htmlUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="p-4 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl shadow-sm hover:border-blue-400 transition-colors space-y-1.5"
                  >
                    <h4 className="font-bold text-gray-900 dark:text-white truncate">{repo.fullName || repo.name}</h4>
                    {repo.description && (
                      <p className="text-xs text-gray-500 dark:text-gray-400 line-clamp-2">{repo.description}</p>
                    )}
                    <div className="flex items-center gap-3 text-xs text-gray-400 pt-1">
                      {repo.language && <span>{repo.language}</span>}
                      {repo.stars !== undefined && <span>★ {Number(repo.stars).toLocaleString()}</span>}
                    </div>
                  </a>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
