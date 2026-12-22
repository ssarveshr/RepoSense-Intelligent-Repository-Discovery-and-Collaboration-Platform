import { fetchFromApi, parseApiError } from '../config/apiBase.js';

export async function createZoomMeeting({ hostName, hostEmail, topic, repoName, collaborators, customZoomUrl }) {
  const res = await fetchFromApi('/api/zoom/create', {
    method: 'POST',
    body: JSON.stringify({
      host_name: hostName,
      host_email: hostEmail,
      topic,
      repo_name: repoName,
      collaborators,
      custom_zoom_url: customZoomUrl,
    }),
  });
  if (!res.ok) {
    throw new Error(await parseApiError(res));
  }
  const data = await res.json();
  return data.meeting;
}

export async function sendZoomInvites({ meetingId, hostEmail, hostName, repoName, collaborators, customMessage }) {
  const res = await fetchFromApi('/api/zoom/invite', {
    method: 'POST',
    body: JSON.stringify({
      meeting_id: meetingId,
      host_email: hostEmail,
      host_name: hostName,
      repo_name: repoName,
      collaborators,
      custom_message: customMessage,
    }),
  });
  if (!res.ok) {
    throw new Error(await parseApiError(res));
  }
  return res.json();
}

export async function configZoomSmtp({ smtpUser, smtpPassword, smtpHost, smtpPort }) {
  const res = await fetchFromApi('/api/zoom/config-smtp', {
    method: 'POST',
    body: JSON.stringify({
      smtp_user: smtpUser,
      smtp_password: smtpPassword,
      smtp_host: smtpHost,
      smtp_port: smtpPort,
    }),
  });
  if (!res.ok) {
    throw new Error(await parseApiError(res));
  }
  return res.json();
}

