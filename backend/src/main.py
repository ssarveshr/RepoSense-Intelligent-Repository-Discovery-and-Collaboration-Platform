from contextlib import asynccontextmanager
import asyncio
import threading
import time
from typing import Optional

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from src.api.deps.rate_limit import limiter
from src.api.routes.collaboration import router as collaboration_router
from src.api.routes.github import router as github_router
from src.api.routes.meetings import router as meetings_router
from src.api.routes.profile import router as profile_router
from src.config.settings import (
    get_allowed_cors_origins,
    normalize_cors_origin,
    settings,
    validate_production_configuration,
)
from src.db import init_db, async_session_factory
from src.services.meeting_service import MeetingService
from src.services.search_service import engine
from src.services.summarizer_service import RepoSummarizer
from src.services.agent_service import agent_service
from src.integrations.github import GitHubAnalyzer


async def _empty_meeting_cleanup_loop() -> None:
    while True:
        await asyncio.sleep(15)
        try:
            async with async_session_factory() as session:
                service = MeetingService(session)
                await service.cleanup_empty_meetings()
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            # Best-effort background cleanup; do not crash the API process.
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_production_configuration()
    await init_db()
    cleanup_task = asyncio.create_task(_empty_meeting_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="RepoSense AI API",
    description="Intelligent Repository Discovery & Semantic Search API",
    lifespan=lifespan,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

class ConfigurableCORSMiddleware(CORSMiddleware):
    """Allow origins from current env/.env instead of the import-time snapshot."""

    def is_allowed_origin(self, origin: str) -> bool:
        return normalize_cors_origin(origin) in set(get_allowed_cors_origins())


# Enable CORS (Cross-Origin Resource Sharing)
app.add_middleware(
    ConfigurableCORSMiddleware,
    allow_origins=get_allowed_cors_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "*"],
)

app.include_router(meetings_router)
app.include_router(collaboration_router)
app.include_router(profile_router)
app.include_router(github_router)

@app.get("/")
async def health_check():
    return {
        "status": "online",
        "message": "RepoSense AI Engine is running",
        "capabilities": ["Semantic Search", "Hybrid Ranking", "GitHub Discovery"]
    }

import requests

@app.get("/search")
async def search_repositories(q: str = Query(..., min_length=1)):
    """
    Live GitHub Search + AI Reranking.
    Fetches the best matches from GitHub and then uses Sentence-Transformers
    to sort them by actual semantic meaning.
    """
    try:
        # 1. Fetch from GitHub Search API (Top 30 results)
        github_url = f"https://api.github.com/search/repositories?q={q}&sort=stars&order=desc"
        response = requests.get(github_url, headers={'Accept': 'application/vnd.github.v3+json'})
        
        if response.status_code != 200:
            return {"error": "GitHub API error", "results": []}

        items = response.json().get('items', [])
        
        # 2. Format for our engine
        candidates = []
        for item in items[:30]:
            candidates.append({
                "id": item['id'],
                "name": item['name'],
                "full_name": item.get('full_name', item['name']),
                "owner": (item.get('owner') or {}).get('login', ''),
                "description": item['description'] or "No description provided.",
                "url": item['html_url'],
                "clone_url": item.get('clone_url', f"{item['html_url']}.git"),
                "stars": item['stargazers_count'],
                "forks": item.get('forks_count', 0),
                "open_issues_count": item.get('open_issues_count', 0),
                "language": item.get('language'),
                "topics": item.get('topics', []),
                "license": (item.get('license') or {}).get('spdx_id') or (item.get('license') or {}).get('name'),
                "category": item.get('language') or 'General',
            })

        # 3. AI Reranking
        # This is where the magic happens: sorting by meaning, not just stars
        results = engine.rank_results(q, candidates, limit=10)
        
        return {
            "query": q,
            "count": len(results),
            "results": results,
            "source": "live_github"
        }
    except Exception as e:
        return {"error": str(e), "results": []}

@app.get("/trending")
async def get_trending_repos():
    """Returns top trending repos globally across all of GitHub."""
    try:
        url = "https://api.github.com/search/repositories?q=stars:>50000&sort=stars&order=desc"
        response = requests.get(url)
        items = response.json().get('items', [])
        
        results = []
        for item in items[:6]:
            results.append({
                "id": item['id'],
                "name": item['name'],
                "full_name": item.get('full_name', item['name']),
                "owner": (item.get('owner') or {}).get('login', ''),
                "description": item['description'],
                "url": item['html_url'],
                "clone_url": item.get('clone_url', f"{item['html_url']}.git"),
                "stars": item['stargazers_count'],
                "forks": item.get('forks_count', 0),
                "open_issues_count": item.get('open_issues_count', 0),
                "language": item.get('language'),
                "topics": item.get('topics', []),
                "license": (item.get('license') or {}).get('spdx_id') or (item.get('license') or {}).get('name'),
                "category": item.get('language') or "Trending"
            })
        return results
    except Exception as e:
        return []

@app.get("/categories/{category_name}")
async def get_by_category(category_name: str):
    """Fetches live results based on a category/topic."""
    return await search_repositories(category_name)


def _parse_github_link_last_page(link_header: str | None) -> int | None:
    if not link_header:
        return None
    for part in link_header.split(","):
        if 'rel="last"' in part:
            start = part.find("page=")
            if start != -1:
                num_str = part[start + 5:].split("&")[0].split(">")[0]
                if num_str.isdigit():
                    return int(num_str)
    return None


@app.get("/api/repositories/{repo_id}")
async def get_repository_by_id(repo_id: int):
    """Fetches live repository metadata from GitHub by numeric repository ID."""
    headers = {"Accept": "application/vnd.github.v3+json"}
    token = settings.github_token if hasattr(settings, "github_token") else None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        resp = requests.get(
            f"https://api.github.com/repositories/{repo_id}",
            headers=headers,
            timeout=15,
        )
        if resp.status_code == 404:
            return {"status": "error", "message": "Repository not found on GitHub."}
        if resp.status_code != 200:
            return {"status": "error", "message": f"GitHub API error ({resp.status_code})."}
        item = resp.json()
        return {
            "status": "success",
            "repository": {
                "id": item["id"],
                "name": item["name"],
                "full_name": item.get("full_name", item["name"]),
                "owner": (item.get("owner") or {}).get("login", ""),
                "description": item.get("description") or "",
                "url": item.get("html_url", ""),
                "clone_url": item.get("clone_url", f"{item.get('html_url', '')}.git"),
                "stars": item.get("stargazers_count", 0),
                "forks": item.get("forks_count", 0),
                "open_issues_count": item.get("open_issues_count", 0),
                "watchers": item.get("subscribers_count", item.get("watchers_count", 0)),
                "language": item.get("language"),
                "topics": item.get("topics", []),
                "license": (item.get("license") or {}).get("spdx_id") or (item.get("license") or {}).get("name"),
                "default_branch": item.get("default_branch", "main"),
                "homepage": item.get("homepage") or "",
                "updated_at": item.get("updated_at"),
                "category": item.get("language") or "General",
            },
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/repositories/{owner}/{repo}/issues")
async def get_repository_issues(
    owner: str,
    repo: str,
    state: str = Query("open"),
    sort: str = Query("created"),
    per_page: int = Query(15, ge=1, le=50),
):
    """Fetches live issues and community statistics from GitHub for a repository."""
    if state not in {"open", "closed", "all"}:
        state = "open"
    if sort not in {"created", "updated", "comments"}:
        sort = "created"

    headers = {"Accept": "application/vnd.github.v3+json"}
    token = settings.github_token if hasattr(settings, "github_token") else None
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        issues_resp = requests.get(
            f"https://api.github.com/repos/{owner}/{repo}/issues",
            params={"state": state, "sort": sort, "direction": "desc", "per_page": per_page},
            headers=headers,
            timeout=15,
        )
        if issues_resp.status_code != 200:
            return {"status": "error", "message": f"GitHub API error ({issues_resp.status_code}).", "issues": []}

        raw_issues = issues_resp.json()
        issues = [
            {
                "id": issue["id"],
                "number": issue["number"],
                "title": issue["title"],
                "state": issue["state"],
                "is_pr": "pull_request" in issue,
                "author": (issue.get("user") or {}).get("login", ""),
                "author_avatar": (issue.get("user") or {}).get("avatar_url", ""),
                "comments": issue.get("comments", 0),
                "labels": [label.get("name", "") for label in issue.get("labels", []) if label.get("name")],
                "created_at": issue.get("created_at"),
                "updated_at": issue.get("updated_at"),
                "url": issue.get("html_url", ""),
            }
            for issue in raw_issues
        ]

        open_count = None
        closed_count = None
        contributors_count = None

        try:
            open_resp = requests.get(
                f"https://api.github.com/search/issues",
                params={"q": f"repo:{owner}/{repo} is:issue is:open", "per_page": 1},
                headers=headers,
                timeout=10,
            )
            if open_resp.status_code == 200:
                open_count = open_resp.json().get("total_count")
        except Exception:
            pass

        try:
            closed_resp = requests.get(
                f"https://api.github.com/search/issues",
                params={"q": f"repo:{owner}/{repo} is:issue is:closed", "per_page": 1},
                headers=headers,
                timeout=10,
            )
            if closed_resp.status_code == 200:
                closed_count = closed_resp.json().get("total_count")
        except Exception:
            pass

        try:
            contrib_resp = requests.get(
                f"https://api.github.com/repos/{owner}/{repo}/contributors",
                params={"per_page": 1, "anon": "true"},
                headers=headers,
                timeout=10,
            )
            if contrib_resp.status_code == 200:
                last_page = _parse_github_link_last_page(contrib_resp.headers.get("Link"))
                contributors_count = last_page if last_page is not None else len(contrib_resp.json())
        except Exception:
            pass

        return {
            "status": "success",
            "issues": issues,
            "stats": {
                "contributors": contributors_count,
                "open_issues": open_count,
                "closed_issues": closed_count,
            },
        }
    except Exception as e:
        return {"status": "error", "message": str(e), "issues": []}

# Request model for GitHub summarization
class GitHubSummarizeRequest(BaseModel):
    github_url: str
    job_id: Optional[str] = None


_SUMMARIZE_JOBS: dict[str, dict] = {}
_SUMMARIZE_JOBS_LOCK = threading.Lock()


def _set_summarize_progress(job_id: Optional[str], **updates) -> None:
    if not job_id:
        return
    with _SUMMARIZE_JOBS_LOCK:
        # Keep memory bounded if many jobs run over a long session.
        if len(_SUMMARIZE_JOBS) > 100:
            oldest_key = min(_SUMMARIZE_JOBS, key=lambda k: _SUMMARIZE_JOBS[k].get("updated_at", 0))
            _SUMMARIZE_JOBS.pop(oldest_key, None)
        entry = _SUMMARIZE_JOBS.setdefault(
            job_id,
            {
                "status": "running",
                "percent": 0,
                "stage": "Starting analysis...",
                "detail": "",
                "current_chunk": 0,
                "total_chunks": 0,
            },
        )
        entry.update(updates)
        entry["updated_at"] = time.time()


def _run_summarize_job(github_url: str, job_id: Optional[str]) -> dict:
    github_analyzer = GitHubAnalyzer()
    summarizer = RepoSummarizer()

    def on_progress(info: dict) -> None:
        _set_summarize_progress(job_id, status="running", **info)

    _set_summarize_progress(job_id, status="running", percent=3, stage="Fetching repository structure...")
    analysis_data = github_analyzer.analyze_github_repo(github_url, progress_callback=on_progress)

    file_count = len(analysis_data.get("key_source_files", {}))
    _set_summarize_progress(
        job_id,
        status="running",
        percent=18,
        stage="Inspecting important source files...",
        detail=f"{file_count} files fetched",
    )

    summary = summarizer.generate_summary(analysis_data, progress_callback=on_progress)

    summary['name'] = analysis_data.get('name', '')
    summary['description'] = analysis_data.get('description', '')
    summary['stars'] = analysis_data.get('stars', 0)
    summary['language'] = analysis_data.get('language', '')

    _set_summarize_progress(job_id, status="complete", percent=100, stage="Summary ready")

    return {
        "status": "success",
        "summary": summary,
        "raw_analysis": {
            "file_tree": analysis_data.get('file_tree', []),
            "tech_stack": analysis_data.get('tech_stack', []),
            "dependencies": analysis_data.get('dependencies', [])
        }
    }


@app.get("/summarize-github/progress/{job_id}")
async def get_summarize_progress(job_id: str):
    """Return live progress for an in-flight or completed summarization job."""
    with _SUMMARIZE_JOBS_LOCK:
        entry = _SUMMARIZE_JOBS.get(job_id)
        if not entry:
            return {
                "status": "pending",
                "percent": 2,
                "stage": "Starting analysis...",
                "detail": "",
                "current_chunk": 0,
                "total_chunks": 0,
            }
        return {k: v for k, v in entry.items() if k != "updated_at"}


@app.post("/summarize-github")
async def summarize_github_repo(request: GitHubSummarizeRequest):
    """
    Analyze a GitHub repository URL and generate an AI-powered summary WITHOUT cloning.
    """
    job_id = (request.job_id or "").strip() or None
    if job_id:
        _set_summarize_progress(job_id, status="running", percent=2, stage="Initializing analyzer...")
    try:
        return await asyncio.to_thread(_run_summarize_job, request.github_url, job_id)
    except ValueError as e:
        _set_summarize_progress(job_id, status="error", stage="Failed", detail=str(e))
        return {"status": "error", "message": str(e)}
    except Exception as e:
        _set_summarize_progress(job_id, status="error", stage="Failed", detail=str(e))
        return {"status": "error", "message": str(e)}

# --- AI Agent Endpoints ---

class CodeRunRequest(BaseModel):
    code: str
    language: str = "python"

class CodeModifyRequest(BaseModel):
    code: str
    prompt: str = ""
    action: str = "refactor"
    language: str = "python"
    filename: str = ""

class CodeExplainRequest(BaseModel):
    code: str
    language: str = "python"

class RepoScanRequest(BaseModel):
    github_url: str

class RepoFileRequest(BaseModel):
    github_url: str
    path: str
    branch: str | None = None

class FileAuditRequest(BaseModel):
    code: str
    filename: str = "scratch.py"
    language: str = "python"
    deep: bool = False

class WorkspaceFileWriteRequest(BaseModel):
    session_id: str = "default"
    path: str
    content: str = ""

class WorkspaceCloneRequest(BaseModel):
    session_id: str = "default"
    github_url: str
    branch: str | None = None

class WorkspaceDeleteRequest(BaseModel):
    session_id: str = "default"
    path: str

class WorkspaceSearchRequest(BaseModel):
    session_id: str = "default"
    query: str
    max_results: int = 50

class TerminalExecRequest(BaseModel):
    session_id: str = "default"
    command: str
    cwd: str | None = None

@app.post("/api/agent/run")
async def run_agent_code(request: CodeRunRequest):
    """
    Executes Python or JavaScript code snippets safely and returns terminal output, duration, and exit status.
    """
    return await asyncio.to_thread(agent_service.run_code, request.code, request.language)

@app.post("/api/agent/modify")
async def modify_agent_code(request: CodeModifyRequest):
    """
    AI Agent endpoint for file-aware code modifications, bug fixes, diff generation, and post-edit bug auditing.
    """
    return await asyncio.to_thread(
        agent_service.modify_code,
        request.code,
        request.prompt,
        request.action,
        request.language,
        filename=request.filename,
    )

@app.post("/api/agent/explain")
async def explain_agent_code(request: CodeExplainRequest):
    """
    AI Agent endpoint for explaining code architecture, complexity analysis, and recommendations.
    """
    return await asyncio.to_thread(agent_service.explain_code, request.code, request.language)

@app.post("/api/agent/scan-repo")
async def scan_repository_bugs(request: RepoScanRequest):
    """
    AI Agent endpoint to audit any chosen repository for logical, syntactical, runtime, and security bugs.
    """
    return await asyncio.to_thread(agent_service.scan_repo_bugs, request.github_url)

@app.post("/api/agent/repo-tree")
async def get_agent_repo_tree(request: RepoScanRequest):
    """Returns the real file tree of a GitHub repository for the IDE file explorer."""
    return await asyncio.to_thread(agent_service.get_repo_tree, request.github_url)

@app.post("/api/agent/repo-file")
async def get_agent_repo_file(request: RepoFileRequest):
    """Fetches a real source file from a GitHub repository for editing and auditing."""
    return await asyncio.to_thread(agent_service.get_repo_file, request.github_url, request.path, request.branch)

@app.post("/api/agent/audit-file")
async def audit_agent_file(request: FileAuditRequest):
    """Audits a single open code file for syntax errors, logic bugs, runtime issues, and security vulnerabilities."""
    return await asyncio.to_thread(
        agent_service.audit_single_file,
        request.code,
        request.filename,
        request.language,
        deep=request.deep,
    )

@app.post("/api/agent/workspace/write")
async def write_agent_workspace_file(request: WorkspaceFileWriteRequest):
    """Writes an IDE buffer to the session workspace directory so terminal commands run against it."""
    return await asyncio.to_thread(agent_service.sync_workspace_file, request.session_id, request.path, request.content)

@app.post("/api/agent/workspace/clone")
async def clone_agent_workspace_repo(request: WorkspaceCloneRequest):
    """Shallow-clones or pulls a GitHub repository into the IDE session workspace."""
    return await asyncio.to_thread(
        agent_service.clone_repo_to_workspace,
        request.session_id,
        request.github_url,
        request.branch,
    )

@app.post("/api/agent/workspace/delete")
async def delete_agent_workspace_file(request: WorkspaceDeleteRequest):
    """Deletes a file inside the IDE session workspace."""
    return await asyncio.to_thread(agent_service.delete_workspace_file, request.session_id, request.path)

@app.post("/api/agent/workspace/search")
async def search_agent_workspace(request: WorkspaceSearchRequest):
    """Fast text search across all files in the IDE session workspace."""
    return await asyncio.to_thread(
        agent_service.search_workspace,
        request.session_id,
        request.query,
        request.max_results,
    )

@app.post("/api/agent/terminal/exec")
async def exec_agent_terminal_command(request: TerminalExecRequest):
    """Executes a shell command in the IDE session workspace directory."""
    return await asyncio.to_thread(agent_service.exec_terminal_command, request.session_id, request.command, request.cwd)


if __name__ == "__main__":
    import uvicorn
    print("RepoSense API is starting on http://localhost:8000")
    uvicorn.run("src.main:app", host="0.0.0.0", port=8000, reload=True)


