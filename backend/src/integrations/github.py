from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import re
from urllib.parse import urlparse

from src.integrations.github_errors import (
    build_diagnostic_payload,
    classify_forbidden,
    scopes_include_repo,
)
from src.utils.github_diagnostics import log_github_api_denied, log_github_precheck_denied


class GitHubApiError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str | None = None):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class GitHubAnalyzer:
    def __init__(
        self,
        github_token: str | None = None,
        *,
        github_login: str | None = None,
        granted_scopes: list[str] | None = None,
    ):
        self.github_api_base = "https://api.github.com"
        self.raw_github_base = "https://raw.githubusercontent.com"
        self.github_login = github_login
        self.granted_scopes = granted_scopes or []
        self.headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "RepoSense-Analyzer",
        }
        if github_token:
            self.headers["Authorization"] = f"Bearer {github_token}"
    
    def extract_repo_info(self, github_url):
        """Extract owner and repo from GitHub URL"""
        # Handle various GitHub URL formats
        patterns = [
            r'github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$',
            r'github\.com/([^/]+)/([^/]+?)/?$',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, github_url)
            if match:
                return match.group(1), match.group(2).rstrip('/')
        
        raise ValueError("Invalid GitHub repository URL")
    
    def analyze_github_repo(self, github_url, progress_callback=None):
        """Analyze a GitHub repository without cloning by inspecting actual codebase files"""
        def emit(percent, stage, detail=""):
            if callable(progress_callback):
                try:
                    progress_callback(
                        {
                            "percent": max(0, min(100, int(percent))),
                            "stage": stage,
                            "detail": detail,
                            "current_chunk": 0,
                            "total_chunks": 0,
                        }
                    )
                except Exception:
                    pass

        try:
            owner, repo = self.extract_repo_info(github_url)
        except ValueError as e:
            raise e
        
        result = {
            'name': repo,
            'owner': owner,
            'description': '',
            'purpose': '',
            'tech_stack': [],
            'how_to_run': '',
            'architecture': '',
            'key_components': [],
            'dependencies': [],
            'license': '',
            'stars': 0,
            'language': '',
            'readme_content': '',
            'file_tree': [],
            'config_files': {},
            'key_source_files': {}
        }
        
        # Step 1: Get repository metadata
        emit(4, "Fetching repository metadata...", f"{owner}/{repo}")
        repo_metadata = self._get_repo_metadata(owner, repo)
        result.update(repo_metadata)
        default_branch = repo_metadata.get('default_branch', 'main')
        
        # Step 2: Get README
        emit(7, "Fetching README and file tree...", f"{owner}/{repo}")
        readme_content = self._get_readme(owner, repo, branch=default_branch)
        result['readme_content'] = readme_content
        
        # Step 3: Get recursive file tree
        file_tree = self._get_file_tree(owner, repo, branch=default_branch)
        result['file_tree'] = file_tree
        
        # Step 4: Fetch important config files
        emit(10, "Fetching configuration files...", f"{len(file_tree)} entries found")
        config_files = self._fetch_config_files(owner, repo, file_tree, branch=default_branch)
        result['config_files'] = config_files
        
        # Step 5: Fetch key source code files in parallel for fast deep file analysis
        key_source_files = self._fetch_key_source_files(
            owner,
            repo,
            file_tree,
            branch=default_branch,
            progress_callback=emit,
        )
        result['key_source_files'] = key_source_files
        
        # Step 6: Extract tech stack from configs and source files
        emit(17, "Extracting tech stack and dependencies...", f"{len(key_source_files)} files fetched")
        result['tech_stack'] = self._extract_tech_stack_from_configs(config_files, key_source_files)
        
        # Step 7: Extract dependencies
        result['dependencies'] = self._extract_dependencies_from_configs(config_files)
        
        return result
    
    def _get_repo_metadata(self, owner, repo):
        """Get repository metadata from GitHub API"""
        try:
            url = f"{self.github_api_base}/repos/{owner}/{repo}"
            response = requests.get(url, headers=self.headers, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                return {
                    'name': data.get('name', repo),
                    'description': data.get('description', 'No description provided'),
                    'stars': data.get('stargazers_count', 0),
                    'language': data.get('language', 'Unknown'),
                    'license': data.get('license', {}).get('spdx_id', 'Not specified') if data.get('license') else 'Not specified',
                    'default_branch': data.get('default_branch', 'main'),
                    'topics': data.get('topics', [])
                }
            elif response.status_code == 404:
                raise ValueError(f"Repository not found: {owner}/{repo}")
            elif response.status_code == 403:
                raise ValueError("GitHub API rate limit exceeded. Please try again later.")
            else:
                raise ValueError(f"Failed to fetch repository metadata: {response.status_code}")
        except requests.exceptions.Timeout:
            raise ValueError("Request timed out. Please check your internet connection.")
        except requests.exceptions.RequestException as e:
            raise ValueError(f"Network error: {str(e)}")
    
    def _get_readme(self, owner, repo, branch='main'):
        """Get README content from raw GitHub"""
        branches = [branch] + [b for b in ['main', 'master', 'develop'] if b != branch]
        readme_files = ['README.md', 'README.rst', 'README.txt', 'readme.md']
        
        for b in branches:
            for readme_file in readme_files:
                try:
                    url = f"{self.raw_github_base}/{owner}/{repo}/{b}/{readme_file}"
                    response = requests.get(url, timeout=10)
                    
                    if response.status_code == 200:
                        return response.text[:5000]
                except:
                    continue
        
        return "No README found"
    
    def _get_file_tree(self, owner, repo, branch='main'):
        """Get recursive file tree from GitHub API"""
        branches = [branch] + [b for b in ['main', 'master', 'develop'] if b != branch]
        
        for b in branches:
            try:
                # Try recursive first
                url = f"{self.github_api_base}/repos/{owner}/{repo}/git/trees/{b}?recursive=1"
                response = requests.get(url, headers=self.headers, timeout=10)
                
                if response.status_code == 200:
                    data = response.json()
                    tree = data.get('tree', [])
                    # Return path, type, and size (limit to 500 items to cover deep repos)
                    return [{'name': item['path'], 'type': item['type'], 'size': item.get('size', 0)} for item in tree[:500]]
                
                # Fallback to non-recursive if recursive fails
                url_fallback = f"{self.github_api_base}/repos/{owner}/{repo}/git/trees/{b}"
                resp_fb = requests.get(url_fallback, headers=self.headers, timeout=10)
                if resp_fb.status_code == 200:
                    tree = resp_fb.json().get('tree', [])
                    return [{'name': item['path'], 'type': item['type'], 'size': item.get('size', 0)} for item in tree[:100]]
            except:
                continue
        
        return []
    
    def _fetch_config_files(self, owner, repo, file_tree, branch='main'):
        """Fetch important configuration files"""
        config_files = {}
        
        important_files = [
            'package.json',
            'requirements.txt',
            'pyproject.toml',
            'Pipfile',
            'setup.py',
            'pom.xml',
            'build.gradle',
            'Cargo.toml',
            'go.mod',
            'Gemfile',
            'composer.json',
            'Dockerfile',
            'docker-compose.yml',
            '.env.example',
            'schema.prisma',
            '.gitignore'
        ]
        
        tree_files = [item['name'] for item in file_tree if item['type'] == 'blob']
        files_to_fetch = [f for f in important_files if f in tree_files]
        
        if not files_to_fetch:
            return config_files

        def _fetch_one(filename):
            url = f"{self.raw_github_base}/{owner}/{repo}/{branch}/{filename}"
            try:
                response = requests.get(url, timeout=6)
                if response.status_code == 200:
                    return filename, response.text[:5000]
            except Exception:
                pass
            return filename, None

        with ThreadPoolExecutor(max_workers=min(8, len(files_to_fetch))) as executor:
            for filename, content in executor.map(_fetch_one, files_to_fetch):
                if content is not None:
                    config_files[filename] = content

        return config_files

    def _fetch_key_source_files(self, owner, repo, file_tree, branch='main', progress_callback=None):
        """Fetch raw content for application source code files concurrently."""
        key_source_files = {}
        
        # Recognized source file extensions
        valid_extensions = (
            '.py', '.js', '.ts', '.jsx', '.tsx', '.go', '.rs', '.java', '.c', '.cpp',
            '.h', '.hpp', '.cs', '.php', '.rb', '.sql', '.prisma', '.html', '.css',
            '.json', '.yaml', '.yml', '.toml', '.sh', '.ps1', '.bat', '.env.example'
        )
        
        # Ignored path patterns (build outputs, vendor libs, lockfiles, images, binaries)
        ignored_patterns = [
            'node_modules/', 'dist/', 'build/', 'vendor/', '.git/', '__pycache__/',
            '.next/', 'coverage/', 'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml',
            '.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', '.pdf', '.zip', '.tar'
        ]
        
        tree_blobs = [item for item in file_tree if item.get('type') == 'blob']
        candidate_paths = []
        
        for item in tree_blobs:
            path = item['name']
            path_lower = path.lower()
            
            if any(x in path_lower for x in ignored_patterns):
                continue
                
            if path_lower.endswith(valid_extensions) or '/' not in path:
                candidate_paths.append(path)
        
        # Fetch up to 50 source code files from the repository
        selected_paths = candidate_paths[:50]
        total = len(selected_paths)
        if total == 0:
            return key_source_files

        def _fetch_source(filepath):
            url = f"{self.raw_github_base}/{owner}/{repo}/{branch}/{filepath}"
            try:
                response = requests.get(url, timeout=6)
                if response.status_code == 200:
                    return filepath, response.text[:8000]
            except Exception:
                pass
            return filepath, None

        completed = 0
        with ThreadPoolExecutor(max_workers=min(10, total)) as executor:
            futures = {executor.submit(_fetch_source, fp): fp for fp in selected_paths}
            for future in as_completed(futures):
                completed += 1
                filepath, content = future.result()
                if content is not None:
                    key_source_files[filepath] = content
                if callable(progress_callback) and (completed == 1 or completed == total or completed % 5 == 0):
                    pct = 11 + int((completed / total) * 6)
                    progress_callback(
                        pct,
                        f"Fetching source files ({completed}/{total})...",
                        filepath,
                    )

        return key_source_files

    def fetch_code_files_for_audit(self, owner, repo, file_tree, branch='main', max_files=40):
        """Fetch real executable source code files prioritized for bug & security auditing."""
        code_extensions = (
            '.py', '.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs',
            '.java', '.go', '.rs', '.php', '.rb', '.cs', '.c', '.cpp',
        )
        ignored_segments = (
            'node_modules/', 'dist/', 'build/', 'vendor/', '.git/', '__pycache__/',
            '.next/', 'coverage/', 'venv/', '.venv/', 'env/', 'migrations/',
            'docs/', 'examples/', 'fixtures/', '__tests__/', 'test/', 'tests/',
        )
        ignored_suffixes = (
            '.min.js', '.min.css', '.d.ts', '.map',
            '.test.js', '.test.jsx', '.test.ts', '.test.tsx',
            '.spec.js', '.spec.jsx', '.spec.ts', '.spec.tsx',
            '_test.py', '_test.go',
        )
        priority_prefixes = (
            'src/', 'app/', 'backend/src/', 'backend/', 'frontend/src/',
            'server/', 'api/', 'lib/', 'services/', 'routes/', 'controllers/',
            'models/', 'components/', 'pages/', 'utils/',
        )

        candidates = []
        for item in file_tree:
            if item.get('type') != 'blob':
                continue
            path = item.get('name', '')
            path_lower = path.lower()
            basename = path_lower.rsplit('/', 1)[-1]
            size = item.get('size', 0) or 0

            if size > 150000:
                continue
            if any(seg in path_lower for seg in ignored_segments):
                continue
            if any(path_lower.endswith(sfx) for sfx in ignored_suffixes):
                continue
            if basename.startswith('test_'):
                continue
            if not path_lower.endswith(code_extensions):
                continue

            # Prioritize application source code over root config/scripts
            score = 0
            if any(path_lower.startswith(prefix) for prefix in priority_prefixes):
                score += 3
            if path_lower.endswith(('.py', '.js', '.jsx', '.ts', '.tsx')):
                score += 2
            if any(name in basename for name in ('main', 'app', 'index', 'server', 'api', 'route', 'service', 'auth', 'db', 'util', 'config')):
                score += 1
            candidates.append((score, path))

        candidates.sort(key=lambda pair: (-pair[0], pair[1]))
        selected_paths = [path for _, path in candidates[:max_files]]

        code_files = {}
        fetch_headers = {"User-Agent": "RepoSense-Analyzer"}
        if "Authorization" in self.headers:
            fetch_headers["Authorization"] = self.headers["Authorization"]

        if not selected_paths:
            return code_files

        def _fetch_audit_file(filepath):
            url = f"{self.raw_github_base}/{owner}/{repo}/{branch}/{filepath}"
            try:
                response = requests.get(url, headers=fetch_headers, timeout=6)
                if response.status_code == 200:
                    return filepath, response.text[:25000]
            except Exception:
                pass
            return filepath, None

        with ThreadPoolExecutor(max_workers=min(10, len(selected_paths))) as executor:
            for filepath, content in executor.map(_fetch_audit_file, selected_paths):
                if content is not None:
                    code_files[filepath] = content

        return code_files

    def get_file_content(self, owner, repo, filepath, branch='main', max_chars=200000):
        """Fetch raw content of a single file from a GitHub repository."""
        safe_path = filepath.lstrip('/')
        if '..' in safe_path.split('/'):
            raise ValueError("Invalid file path.")
        fetch_headers = {"User-Agent": "RepoSense-Analyzer"}
        if "Authorization" in self.headers:
            fetch_headers["Authorization"] = self.headers["Authorization"]
        url = f"{self.raw_github_base}/{owner}/{repo}/{branch}/{safe_path}"
        response = requests.get(url, headers=fetch_headers, timeout=15)
        if response.status_code == 404:
            raise ValueError(f"File not found: {safe_path}")
        if response.status_code != 200:
            raise ValueError(f"Failed to fetch file ({response.status_code}).")
        return response.text[:max_chars]
    
    def _extract_tech_stack_from_configs(self, config_files, key_source_files=None):
        """Extract tech stack from configuration and source files"""
        import json
        tech_stack = []
        key_source_files = key_source_files or {}
        
        for filename, content in config_files.items():
            if filename == 'package.json':
                try:
                    data = json.loads(content)
                    tech_stack.append('Node.js')
                    
                    deps = {**data.get('dependencies', {}), **data.get('devDependencies', {})}
                    if any('react' in dep.lower() for dep in deps.keys()):
                        tech_stack.append('React')
                    if any('vue' in dep.lower() for dep in deps.keys()):
                        tech_stack.append('Vue.js')
                    if any('angular' in dep.lower() for dep in deps.keys()):
                        tech_stack.append('Angular')
                    if any('next' in dep.lower() for dep in deps.keys()):
                        tech_stack.append('Next.js')
                    if any('typescript' in deps.keys() or '@types/' in str(deps.keys())):
                        tech_stack.append('TypeScript')
                    if any('tailwind' in dep.lower() for dep in deps.keys()):
                        tech_stack.append('Tailwind CSS')
                    if any('express' in dep.lower() for dep in deps.keys()):
                        tech_stack.append('Express.js')
                    if any('django' in dep.lower() for dep in deps.keys()):
                        tech_stack.append('Django')
                except:
                    pass
            elif filename in ['requirements.txt', 'Pipfile', 'pyproject.toml']:
                tech_stack.append('Python')
                if 'django' in content.lower(): tech_stack.append('Django')
                if 'flask' in content.lower(): tech_stack.append('Flask')
                if 'fastapi' in content.lower(): tech_stack.append('FastAPI')
                if 'sqlalchemy' in content.lower(): tech_stack.append('SQLAlchemy')
            elif filename == 'pom.xml':
                tech_stack.append('Java'); tech_stack.append('Maven')
            elif filename == 'build.gradle':
                tech_stack.append('Java'); tech_stack.append('Gradle')
            elif filename == 'Cargo.toml': tech_stack.append('Rust')
            elif filename == 'go.mod': tech_stack.append('Go')
            elif filename == 'Gemfile': tech_stack.append('Ruby')
            elif filename == 'composer.json': tech_stack.append('PHP')
            elif filename in ['Dockerfile', 'docker-compose.yml']: tech_stack.append('Docker')
        
        # Scan source files for additional framework hints
        source_text = " ".join(key_source_files.values()).lower()
        if 'fastapi' in source_text and 'FastAPI' not in tech_stack: tech_stack.append('FastAPI')
        if 'flask' in source_text and 'Flask' not in tech_stack: tech_stack.append('Flask')
        if 'express' in source_text and 'Express.js' not in tech_stack: tech_stack.append('Express.js')
        if ('react' in source_text or 'useState' in source_text) and 'React' not in tech_stack: tech_stack.append('React')
        if 'prisma' in source_text and 'Prisma' not in tech_stack: tech_stack.append('Prisma ORM')
        if 'tailwindcss' in source_text and 'Tailwind CSS' not in tech_stack: tech_stack.append('Tailwind CSS')

        return list(set(tech_stack))
    
    def _extract_dependencies_from_configs(self, config_files):
        """Extract dependencies from configuration files"""
        import json
        dependencies = []
        
        for filename, content in config_files.items():
            if filename == 'package.json':
                try:
                    data = json.loads(content)
                    deps = data.get('dependencies', {})
                    dep_list = [f"{name}: {version}" for name, version in deps.items()]
                    dependencies.extend(dep_list[:15])
                except:
                    pass
            elif filename == 'requirements.txt':
                lines = content.split('\n')
                for line in lines[:15]:
                    line = line.strip()
                    if line and not line.startswith('#'):
                        dependencies.append(line)
        
        return dependencies

    def _permission_label(self, permissions: dict | None) -> str:
        if not permissions:
            return "Collaborator"
        if permissions.get("admin"):
            return "Admin"
        if permissions.get("maintain"):
            return "Maintainer"
        if permissions.get("push"):
            return "Write"
        if permissions.get("triage"):
            return "Triage"
        if permissions.get("pull"):
            return "Read"
        return "Collaborator"

    def _fetch_user_public_email(self, login: str) -> str | None:
        """Best-effort public email lookup; GitHub rarely exposes private emails."""
        try:
            url = f"{self.github_api_base}/users/{login}"
            response = requests.get(url, headers=self.headers, timeout=10)
            if response.status_code != 200:
                return None
            data = response.json()
            email = data.get("email")
            if email and isinstance(email, str) and "@" in email:
                return email.strip()
        except requests.exceptions.RequestException:
            return None
        return None

    def list_collaborators(self, github_url: str) -> list[dict]:
        """List repository collaborators with optional public email when available."""
        owner, repo = self.extract_repo_info(github_url)
        url = f"{self.github_api_base}/repos/{owner}/{repo}/collaborators"
        params = {"per_page": 100, "affiliation": "direct"}

        collaborators: list[dict] = []
        page = 1

        while True:
            response = requests.get(
                url,
                headers={**self.headers, "Accept": "application/vnd.github.v3+json"},
                params={**params, "page": page},
                timeout=15,
            )

            if response.status_code == 401:
                raise ValueError(
                    "GitHub authentication failed. Verify GITHUB_TOKEN on the server."
                )
            if response.status_code == 404:
                raise ValueError(
                    f"Repository not found or inaccessible: {owner}/{repo}. "
                    "It may be private, deleted, or your token may lack access."
                )
            if response.status_code == 403:
                remaining = response.headers.get("X-RateLimit-Remaining")
                if remaining == "0":
                    reset = response.headers.get("X-RateLimit-Reset")
                    raise ValueError(
                        "GitHub API rate limit exceeded. Configure GITHUB_TOKEN on the server or retry later."
                        + (f" Resets at epoch {reset}." if reset else "")
                    )
                raise ValueError(
                    "GitHub API access denied. The token may lack permission for this repository, "
                    "or collaborator listing requires authentication for this repo."
                )
            if response.status_code != 200:
                raise ValueError(f"Failed to fetch collaborators: HTTP {response.status_code}")

            batch = response.json()
            if not batch:
                break

            for item in batch:
                login = item.get("login") or ""
                if not login:
                    continue
                permissions = item.get("permissions") or {}
                email = self._fetch_user_public_email(login)
                collaborators.append(
                    {
                        "github_login": login,
                        "name": item.get("name") or login,
                        "avatar_url": item.get("avatar_url"),
                        "role": self._permission_label(permissions),
                        "email": email,
                        "email_source": "github" if email else None,
                    }
                )

            if len(batch) < 100:
                break
            page += 1

        return collaborators

    def _map_repository(self, payload: dict) -> dict:
        owner = payload.get("owner") or {}
        permissions = payload.get("permissions") or {}
        permission_level = "read"
        if permissions.get("admin"):
            permission_level = "admin"
        elif permissions.get("maintain"):
            permission_level = "maintain"
        elif permissions.get("push"):
            permission_level = "write"
        elif permissions.get("triage"):
            permission_level = "triage"
        return {
            "name": payload.get("name"),
            "full_name": payload.get("full_name"),
            "owner": owner.get("login"),
            "ownerType": owner.get("type"),
            "url": payload.get("html_url"),
            "private": payload.get("private", False),
            "visibility": "private" if payload.get("private") else "public",
            "permissionLevel": permission_level,
            "permissions": permissions,
        }

    def _raise_github_error(
        self,
        response: requests.Response,
        *,
        operation: str,
        owner: str,
        repo: str,
        repository: dict | None = None,
    ) -> None:
        if response.status_code == 401:
            raise GitHubApiError(
                "GitHub authentication is required. Please connect your GitHub account.",
                401,
                code="GITHUB_CONNECTION_EXPIRED",
            )
        if response.status_code == 404:
            raise GitHubApiError(
                f"Repository not found or inaccessible: {owner}/{repo}.",
                404,
                code="GITHUB_NOT_FOUND",
            )
        if response.status_code == 403:
            remaining = response.headers.get("X-RateLimit-Remaining")
            if remaining == "0":
                raise GitHubApiError(
                    "GitHub API rate limit reached. Please try again later.",
                    429,
                    code="GITHUB_RATE_LIMIT",
                )
            repo_permissions = (repository or {}).get("permissions")
            code, message = classify_forbidden(
                response,
                operation=operation,
                owner=owner,
                repo=repo,
                granted_scopes=self.granted_scopes,
                repository_owner_type=(repository or {}).get("ownerType"),
                repository_permissions=repo_permissions,
            )
            log_github_api_denied(
                build_diagnostic_payload(
                    operation=operation,
                    repository=f"{owner}/{repo}",
                    github_login=self.github_login,
                    response=response,
                    granted_scopes=self.granted_scopes,
                    repository_owner_type=(repository or {}).get("ownerType"),
                    repository_visibility=(repository or {}).get("visibility"),
                    repository_permission=(repository or {}).get("permissionLevel"),
                )
            )
            raise GitHubApiError(message, 403, code=code)
        raise GitHubApiError(
            f"GitHub API request failed with status {response.status_code}.",
            response.status_code,
            code="GITHUB_API_ERROR",
        )

    def _ensure_can_list_collaborators(self, repository: dict, *, owner: str, repo: str) -> None:
        if not scopes_include_repo(self.granted_scopes):
            log_github_precheck_denied(
                clerk_user_id=None,
                github_login=self.github_login,
                repository=f"{owner}/{repo}",
                denial_code="GITHUB_SCOPE_REQUIRED",
                denial_message="Additional GitHub permissions are required. Please reconnect GitHub.",
                oauth_scopes=self.granted_scopes,
                repository_owner_type=repository.get("ownerType"),
                repository_visibility=repository.get("visibility"),
                repository_permission=repository.get("permissionLevel"),
            )
            raise GitHubApiError(
                "Additional GitHub permissions are required. Please reconnect GitHub.",
                403,
                code="GITHUB_SCOPE_REQUIRED",
            )

    def get_repository(self, owner: str, repo: str) -> dict:
        url = f"{self.github_api_base}/repos/{owner}/{repo}"
        response = requests.get(url, headers=self.headers, timeout=15)
        if response.status_code != 200:
            self._raise_github_error(response, operation="repository", owner=owner, repo=repo)
        return self._map_repository(response.json())

    def list_collaborators_for_repo(self, owner: str, repo: str) -> list[dict]:
        repository = self.get_repository(owner, repo)
        self._ensure_can_list_collaborators(repository, owner=owner, repo=repo)

        url = f"{self.github_api_base}/repos/{owner}/{repo}/collaborators"
        params = {"per_page": 100, "affiliation": "direct"}
        collaborators: list[dict] = []
        page = 1

        while True:
            response = requests.get(
                url,
                headers=self.headers,
                params={**params, "page": page},
                timeout=15,
            )
            if response.status_code != 200:
                self._raise_github_error(
                    response,
                    operation="collaborators",
                    owner=owner,
                    repo=repo,
                    repository=repository,
                )

            batch = response.json()
            if not batch:
                break

            for item in batch:
                login = item.get("login") or ""
                if not login:
                    continue
                permissions = item.get("permissions") or {}
                email = self._fetch_user_public_email(login)
                collaborators.append(
                    {
                        "id": str(item.get("id")) if item.get("id") is not None else None,
                        "login": login,
                        "name": item.get("name") or login,
                        "avatar_url": item.get("avatar_url"),
                        "url": item.get("html_url"),
                        "permission": self._permission_label(permissions),
                        "email": email,
                        "email_source": "github" if email else None,
                    }
                )

            if len(batch) < 100:
                break
            page += 1

        return collaborators

    def list_authenticated_user_repositories(self, *, page: int = 1, per_page: int = 30) -> tuple[list[dict], bool]:
        url = f"{self.github_api_base}/user/repos"
        response = requests.get(
            url,
            headers=self.headers,
            params={"page": page, "per_page": per_page, "sort": "updated"},
            timeout=15,
        )
        if response.status_code != 200:
            self._raise_github_error(response, operation="repositories", owner="user", repo="repos")
        payload = response.json()
        repositories = [
            {
                "name": item.get("name"),
                "full_name": item.get("full_name"),
                "owner": (item.get("owner") or {}).get("login"),
                "description": item.get("description"),
                "url": item.get("html_url"),
                "language": item.get("language"),
                "stars": item.get("stargazers_count", 0),
                "private": item.get("private", False),
                "updated_at": item.get("updated_at"),
            }
            for item in payload
        ]
        return repositories, len(payload) >= per_page

    def get_user_profile(self, login: str) -> dict:
        response = requests.get(f"{self.github_api_base}/users/{login}", headers=self.headers, timeout=15)
        if response.status_code != 200:
            self._raise_github_error(response, operation="profile", owner=login, repo="profile")
        data = response.json()
        return {
            "login": data.get("login"),
            "name": data.get("name"),
            "avatarUrl": data.get("avatar_url"),
            "profileUrl": data.get("html_url"),
            "bio": data.get("bio"),
            "publicRepos": data.get("public_repos", 0),
        }

    def list_user_repositories(self, login: str, *, limit: int = 8) -> list[dict]:
        response = requests.get(
            f"{self.github_api_base}/users/{login}/repos",
            headers=self.headers,
            params={"per_page": limit, "sort": "updated"},
            timeout=15,
        )
        if response.status_code != 200:
            self._raise_github_error(response, operation="repositories", owner=login, repo="repos")
        return [
            {
                "name": item.get("name"),
                "full_name": item.get("full_name"),
                "owner": (item.get("owner") or {}).get("login"),
                "description": item.get("description"),
                "url": item.get("html_url"),
                "language": item.get("language"),
                "stars": item.get("stargazers_count", 0),
                "private": item.get("private", False),
                "updated_at": item.get("updated_at"),
            }
            for item in response.json()
        ]

    def list_user_public_events(self, login: str, *, limit: int = 10) -> list[dict]:
        response = requests.get(
            f"{self.github_api_base}/users/{login}/events/public",
            headers=self.headers,
            params={"per_page": limit},
            timeout=15,
        )
        if response.status_code != 200:
            self._raise_github_error(response, operation="activity", owner=login, repo="events")
        events = []
        for item in response.json():
            event_type = item.get("type") or "Event"
            repo_name = (item.get("repo") or {}).get("name") or "repository"
            summary = event_type.replace("Event", "")
            if event_type == "PushEvent":
                commits = (item.get("payload") or {}).get("commits") or []
                summary = f"Pushed {len(commits)} commit(s) to {repo_name}"
            else:
                summary = f"{summary} on {repo_name}"
            events.append(
                {
                    "id": str(item.get("id")),
                    "type": event_type,
                    "repo": repo_name,
                    "created_at": item.get("created_at"),
                    "summary": summary,
                }
            )
        return events

    def summarize_languages_from_repositories(self, repositories: list[dict]) -> list[dict]:
        counts: dict[str, int] = {}
        for repo in repositories:
            language = repo.get("language")
            if language:
                counts[language] = counts.get(language, 0) + 1
        return [{"name": name, "count": count} for name, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]
