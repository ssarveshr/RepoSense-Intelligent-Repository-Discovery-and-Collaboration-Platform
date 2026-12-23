import { useState } from 'react';
import { useClerk } from '@clerk/clerk-react';
import ProfileSkeleton from '../components/profile/ProfileSkeleton';
import ProfileSidebar from '../components/profile/ProfileSidebar';
import ProfileGitHubSection from '../components/profile/ProfileGitHubSection';
import EditProfileDialog from '../components/profile/EditProfileDialog';
import { useProfile } from '../hooks/useProfile';
import { useGitHubProfile } from '../hooks/useGitHubProfile';
import { useGitHubConnection } from '../hooks/useGitHubConnection';
import { useProfileAuth } from '../providers/profileAuthContext.js';

function ProfileSignOutButton() {
  const { signOut } = useClerk();

  return (
    <button
      type="button"
      onClick={() => signOut({ redirectUrl: '/' })}
      className="cursor-pointer w-full px-4 py-1.5 text-sm font-semibold rounded-md text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
    >
      Sign out
    </button>
  );
}

export default function Profile() {
  const { user, usernameSetupState } = useProfileAuth();
  const { profile, loading, error, saveProfile, reloadProfile } = useProfile();
  const {
    data: githubProfile,
    loading: githubProfileLoading,
    error: githubProfileError,
    reload: reloadGitHubProfile,
  } = useGitHubProfile();
  const {
    connection: githubConnection,
    connectGitHub,
    disconnect: disconnectGitHub,
    isConnected: isGitHubConnected,
    loading: githubConnectionLoading,
    error: githubConnectionError,
    reloadConnection: reloadGitHubConnection,
  } = useGitHubConnection();
  const [editOpen, setEditOpen] = useState(false);

  const githubSectionLoading =
    (githubProfileLoading || githubConnectionLoading) &&
    !githubProfile &&
    !githubConnection &&
    !githubProfileError &&
    !githubConnectionError;

  if (loading) {
    return (
      <div className="max-w-6xl mx-auto px-4">
        <ProfileSkeleton />
      </div>
    );
  }

  if (error) {
    return (
      <div className="max-w-6xl mx-auto px-4">
        <div className="rounded-lg border border-red-200 dark:border-red-900/50 bg-red-50 dark:bg-red-950/20 p-8 text-center">
          <p className="font-semibold text-red-800 dark:text-red-200">Couldn&apos;t load your profile.</p>
          {typeof error === 'string' && error.startsWith('Unable to reach the RepoSense API') ? (
            <p className="mt-2 text-sm text-red-700 dark:text-red-300">{error}</p>
          ) : null}
          <button
            type="button"
            onClick={reloadProfile}
            className="mt-4 text-sm font-semibold text-red-700 dark:text-red-300 hover:underline"
          >
            Try again
          </button>
          <div className="mt-4 flex justify-center">
            <ProfileSignOutButton />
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
    );
  }

  return (
    <div className="max-w-6xl mx-auto px-4 motion-reduce:animate-none">
      <div className="grid grid-cols-1 lg:grid-cols-[280px_minmax(0,1fr)] gap-8 lg:gap-10 items-start">
        <div className="space-y-3">
          <ProfileSidebar
            profile={profile}
            user={user}
            usernameSetupState={usernameSetupState}
            onEditProfile={() => setEditOpen(true)}
          />
          <ProfileSignOutButton />
        </div>

        <div className="space-y-6 min-w-0">
          <ProfileGitHubSection
            data={githubProfile}
            loading={githubSectionLoading}
            error={githubProfileError}
            connectionError={githubConnectionError}
            onRetry={reloadGitHubProfile}
            onConnectGitHub={connectGitHub}
            onDisconnectGitHub={disconnectGitHub}
            isOAuthConnected={isGitHubConnected}
            connection={githubConnection}
            onReloadConnection={reloadGitHubConnection}
          />
        </div>
      </div>

      <EditProfileDialog
        open={editOpen}
        onClose={() => setEditOpen(false)}
        profile={profile}
        onSave={saveProfile}
      />
    </div>
  );
}
