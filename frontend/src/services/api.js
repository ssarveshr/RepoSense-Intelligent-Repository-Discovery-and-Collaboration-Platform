import { fetchFromApi, parseApiError } from '../config/apiBase.js';

export const fetchTrending = async () => {
  const response = await fetchFromApi('/trending');
  if (!response.ok) throw new Error('Network response was not ok');
  return response.json();
};

export const searchRepositories = async (query) => {
  const response = await fetchFromApi(`/search?q=${encodeURIComponent(query)}`);
  if (!response.ok) throw new Error('Network response was not ok');
  return response.json();
};

export const summarizeRepo = async (githubUrl, jobId) => {
  const payload = { github_url: githubUrl };
  if (jobId) payload.job_id = jobId;
  const response = await fetchFromApi('/summarize-github', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error(await parseApiError(response));
  return response.json();
};

export const fetchSummarizeProgress = async (jobId) => {
  const response = await fetchFromApi(`/summarize-github/progress/${encodeURIComponent(jobId)}`);
  if (!response.ok) throw new Error(await parseApiError(response));
  return response.json();
};

export const fetchRepositoryDetails = async (repoId) => {
  const response = await fetchFromApi(`/api/repositories/${encodeURIComponent(repoId)}`);
  if (!response.ok) throw new Error(await parseApiError(response));
  return response.json();
};

export const fetchRepositoryIssues = async (owner, repo, { state = 'open', sort = 'created', perPage = 15 } = {}) => {
  const params = new URLSearchParams({
    state,
    sort,
    per_page: String(perPage),
  });
  const response = await fetchFromApi(
    `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/issues?${params}`,
  );
  if (!response.ok) throw new Error(await parseApiError(response));
  return response.json();
};
