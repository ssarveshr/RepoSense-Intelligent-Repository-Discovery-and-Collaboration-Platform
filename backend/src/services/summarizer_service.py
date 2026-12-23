import requests
import json
import re
import os
import hashlib

class RepoSummarizer:
    def __init__(
        self,
        ollama_url=None,
        output_file="summary_output.json",
        ollama_raw_output_file="ollama_output.txt",
        cache_dir=".summarizer_cache",
    ):
        self.ollama_url = ollama_url or os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
        self.model = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:3b")
        self.output_file = output_file
        self.ollama_raw_output_file = ollama_raw_output_file

        # Chunk-level cache: unchanged code chunks are not sent to Ollama again.
        # Final-summary cache: an unchanged repository can skip the final LLM call too.
        self.cache_dir = cache_dir
        self.chunk_cache_dir = os.path.join(cache_dir, "chunks")
        self.final_cache_dir = os.path.join(cache_dir, "final")
        os.makedirs(self.chunk_cache_dir, exist_ok=True)
        os.makedirs(self.final_cache_dir, exist_ok=True)

        # Keep individual chunk prompts comfortably below the 2048-token context used below.
        self.chunk_size = 3500
        self.max_chunk_chars_for_final = 4500
        # Files that do not contribute significantly to understanding
        # application behavior or architecture.
        self.ignored_extensions = {
            # Styling
            ".css",
            ".scss",
            ".sass",
            ".less",
            ".styl",
            ".stylus",
            ".pcss",
            ".postcss",

            # Images / binary assets
            ".png",
            ".jpg",
            ".jpeg",
            ".gif",
            ".webp",
            ".ico",
            ".bmp",
            ".tif",
            ".tiff",
            ".svg",

            # Fonts
            ".woff",
            ".woff2",
            ".ttf",
            ".otf",
            ".eot",

            # Source maps / logs / temporary files
            ".map",
            ".log",
            ".tmp",
            ".bak",
            ".swp",
        }

        self.ignored_directories = {
            # Styling
            "css",
            "scss",
            "sass",
            "less",
            "styles",
            "style",

            # Dependencies / generated dependencies
            "node_modules",

            # Python cache
            "__pycache__",

            # Build / generated output
            "dist",
            "build",
            "out",
            ".next",

            # Test / coverage output
            "coverage",
            "htmlcov",

            # IDE metadata
            ".idea",
            ".vscode",

            # Git internals
            ".git",
        }

        self.ignored_filenames = {
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "pnpm-lock.yml",
        }

    def _filter_unnecessary_files(self, source_files):
        """Remove styling, assets, generated files and other low-value files."""
        filtered = {}

        for path, code in source_files.items():
            normalized = str(path).replace("\\", "/")
            parts = [part.lower() for part in normalized.split("/") if part]

            if not parts:
                continue

            filename = parts[-1]
            extension = os.path.splitext(filename)[1].lower()

            # Ignore unnecessary file types
            if extension in self.ignored_extensions:
                continue

            # Ignore known generated/dependency files
            if filename in self.ignored_filenames:
                continue

            # Ignore files inside unnecessary directories
            if any(directory in self.ignored_directories for directory in parts[:-1]):
                continue

            # Ignore minified files
            if filename.endswith(".min.js") or filename.endswith(".min.css"):
                continue

            filtered[path] = code

        return filtered
    def generate_summary(self, analysis_data, progress_callback=None):
        """
        Generates a structured summary of the repository.

        Large repositories are processed in two stages:
        1. Split source code into bounded chunks and summarize each chunk.
        2. Send only the compact chunk summaries to the final model.

        Chunk summaries are cached by content hash, so unchanged chunks are
        not reprocessed on later runs.
        """
        def emit(percent, stage, detail="", current_chunk=0, total_chunks=0):
            if callable(progress_callback):
                try:
                    progress_callback(
                        {
                            "percent": max(0, min(100, int(percent))),
                            "stage": stage,
                            "detail": detail,
                            "current_chunk": current_chunk,
                            "total_chunks": total_chunks,
                        }
                    )
                except Exception:
                    pass

        try:
            # Fast path: the complete repository has not changed.
            emit(18, "Checking summary cache...")
            final_cache_key = self._make_final_cache_key(analysis_data)
            cached_final = self._load_final_cache(final_cache_key)
            if cached_final is not None:
                print("[CACHE] Final repository summary hit.")
                emit(100, "Loaded cached summary")
                self.save_output(cached_final)
                return cached_final

            source_files = self._filter_unnecessary_files(
                analysis_data.get("key_source_files", {})
            )
            analysis_data = dict(analysis_data)
            analysis_data["key_source_files"] = source_files
            # Keep the original single-call path for small repositories.
            # This avoids adding extra LLM calls when chunking is unnecessary.
            total_source_chars = sum(len(code or "") for code in source_files.values())
            if total_source_chars <= self.chunk_size:
                chunk_summaries = []
                emit(45, "AI model is analyzing repository...", f"{len(source_files)} files")
                prompt = self._build_prompt(analysis_data)
                response_text = self._ollama_generate(prompt, num_ctx=2048, num_predict=1024)
            else:
                print(
                    f"[CHUNK] Repository source is {total_source_chars:,} chars; "
                    f"processing in chunks of {self.chunk_size:,} chars."
                )
                chunk_summaries = self._summarize_source_chunks(
                    source_files,
                    progress_callback=progress_callback,
                )

                # Final prompt contains compact summaries instead of the full source.
                emit(85, "Synthesizing final AI summary...", f"{len(chunk_summaries)} chunks analyzed")
                prompt = self._build_chunk_synthesis_prompt(analysis_data, chunk_summaries)
                response_text = self._ollama_generate(prompt, num_ctx=2048, num_predict=1024)

            if response_text:
                # Preserve the COMPLETE final Ollama response exactly as returned.
                self.save_ollama_output(response_text)

                try:
                    parsed_llm = json.loads(response_text)
                except json.JSONDecodeError:
                    parsed_llm = self._extract_json(response_text)

                if (
                    isinstance(parsed_llm, dict)
                    and parsed_llm.get("what_it_does")
                    and parsed_llm.get("what_it_does") != "Analysis complete."
                ):
                    emit(95, "Merging repository metadata...")
                    summary = self._merge_deterministic_analysis(
                        parsed_llm, analysis_data, chunk_summaries=chunk_summaries
                    )
                    self._save_final_cache(final_cache_key, summary)
                    self.save_output(summary)
                    emit(100, "Summary ready")
                    return summary

        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            print(
                f"[INFO] Ollama LLM unavailable ({type(e).__name__}). "
                "Performing deep repository content analysis."
            )
            emit(90, "AI model unavailable — running deep content analysis...")
        except Exception as e:
            print(f"[WARN] Error invoking Ollama: {str(e)}. Falling back to content analysis.")
            emit(90, "Finalizing repository content analysis...")

        summary = self._generate_intelligent_summary(analysis_data)
        self.save_output(summary)
        emit(100, "Summary ready")
        return summary

    def _ollama_generate(self, prompt, num_ctx=2048, num_predict=1024):
        """Send one prompt to Ollama and return its raw response text."""
        def _post(ctx_size):
            return requests.post(
                f"{self.ollama_url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "options": {
                        "temperature": 0.1,
                        "num_ctx": ctx_size,
                        "num_predict": num_predict,
                        "use_mmap": True,
                    },
                },
                timeout=1000,
            )

        response = _post(num_ctx)
        if response.status_code == 500 and num_ctx > 2048:
            response = _post(2048)

        if response.status_code != 200:
            detail = ""
            try:
                detail = response.json().get("error", "")
            except Exception:
                detail = response.text[:300]
            raise RuntimeError(
                f"Ollama returned HTTP {response.status_code}"
                + (f": {detail}" if detail else "")
            )

        return response.json().get("response", "").strip()

    def _cache_hash(self, value):
        """Return a stable SHA-256 key for cache entries."""
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _make_chunk_cache_key(self, path, chunk):
        # Include model and prompt version so cache entries are invalidated when
        # the model or chunk-analysis instructions change.
        cache_input = (
            "chunk-v3\n"
            f"model={self.model}\n"
            f"path={path}\n"
            f"chunk={chunk}"
        )
        return self._cache_hash(cache_input)

    def _make_final_cache_key(self, analysis_data):
        """Hash the source/structure inputs that affect the LLM summary."""
        source_files = analysis_data.get("key_source_files", {})
        payload = {
            "version": "final-v3",
            "model": self.model,
            "name": analysis_data.get("name", ""),
            "file_tree": analysis_data.get("file_tree", []),
            "tech_stack": analysis_data.get("tech_stack", []),
            "dependencies": analysis_data.get("dependencies", []),
            "source_files": sorted(source_files.items()),
        }
        return self._cache_hash(json.dumps(payload, sort_keys=True, ensure_ascii=False))

    def _load_final_cache(self, key):
        path = os.path.join(self.final_cache_dir, f"{key}.json")
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None

    def _save_final_cache(self, key, summary):
        path = os.path.join(self.final_cache_dir, f"{key}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)

    def _split_code_into_chunks(self, code):
        """Split code into bounded pieces without arbitrarily dropping source."""
        lines = code.splitlines()
        chunks = []
        current = []
        current_chars = 0

        for line in lines:
            line_chars = len(line) + 1
            if current and current_chars + line_chars > self.chunk_size:
                chunks.append("\n".join(current))
                current = []
                current_chars = 0

            current.append(line)
            current_chars += line_chars

        if current:
            chunks.append("\n".join(current))

        return chunks

    def _build_chunk_prompt(self, path, chunk_number, total_chunks, chunk):
        """Prompt used for a single source chunk."""
        return f"""
You are analyzing one chunk of source code from a software repository.

File: {path}
Chunk: {chunk_number}/{total_chunks}

Analyze ONLY what this code directly supports. Do not guess the project purpose
from the programming language or framework. Identify:
- what this chunk does
- important classes/functions
- inputs and outputs
- APIs, database operations, external services, or UI behavior
- important data flow
- how it may connect to other code

Be concise. Return ONLY valid JSON:

{{
  "file": "{path}",
  "chunk": {chunk_number},
  "summary": "2-5 sentence summary of this chunk",
  "components": ["important component/function/class"],
  "evidence": ["specific behavior supported by the code"]
}}

SOURCE CODE:
{chunk}
""".strip()

    def _summarize_source_chunks(self, source_files, progress_callback=None):
        """Summarize each chunk, reusing cached results for unchanged chunks."""
        summaries = []
        work_items = []

        for path, code in source_files.items():
            if not code:
                continue

            # Match the same comment filtering used by the original prompt.
            cleaned = code
            if path.lower().endswith(".py"):
                cleaned = re.sub(r"(?m)^\\s*#.*$", "", cleaned)
            elif path.lower().endswith(
                (".js", ".jsx", ".ts", ".tsx", ".java", ".c", ".cpp",
                 ".h", ".hpp", ".go", ".rs", ".cs", ".kt", ".swift")
            ):
                cleaned = re.sub(r"(?m)^\\s*//.*$", "", cleaned)

            cleaned = cleaned.strip()
            if not cleaned:
                continue

            chunks = self._split_code_into_chunks(cleaned)
            total_in_file = len(chunks)
            for index, chunk in enumerate(chunks, start=1):
                work_items.append((path, index, total_in_file, chunk))

        total_work = len(work_items)
        for completed, (path, index, total_in_file, chunk) in enumerate(work_items, start=1):
            cache_key = self._make_chunk_cache_key(path, chunk)
            cache_path = os.path.join(self.chunk_cache_dir, f"{cache_key}.json")

            cached = None
            if os.path.exists(cache_path):
                try:
                    with open(cache_path, "r", encoding="utf-8") as f:
                        cached = json.load(f)
                except (OSError, json.JSONDecodeError):
                    cached = None

            pct = 25 + int(((completed - 1) / max(1, total_work)) * 55)
            if callable(progress_callback):
                try:
                    progress_callback(
                        {
                            "percent": pct,
                            "stage": (
                                f"Loaded cached chunk {completed}/{total_work}"
                                if cached
                                else f"AI analyzing chunk {completed}/{total_work}"
                            ),
                            "detail": f"{path} ({index}/{total_in_file})",
                            "current_chunk": completed,
                            "total_chunks": total_work,
                        }
                    )
                except Exception:
                    pass

            if cached:
                print(f"[CACHE] Chunk hit: {path} ({index}/{total_in_file})")
                chunk_result = cached
            else:
                print(f"[LLM] Chunk: {path} ({index}/{total_in_file})")
                chunk_prompt = self._build_chunk_prompt(
                    path, index, total_in_file, chunk
                )
                raw = self._ollama_generate(
                    chunk_prompt, num_ctx=2048, num_predict=640
                )
                try:
                    chunk_result = json.loads(raw)
                except json.JSONDecodeError:
                    chunk_result = self._extract_json(raw)

                if not isinstance(chunk_result, dict):
                    chunk_result = {
                        "file": path,
                        "chunk": index,
                        "summary": raw[:1500],
                        "components": [],
                        "evidence": [],
                    }

                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(chunk_result, f, indent=2, ensure_ascii=False)

            summaries.append(chunk_result)

            done_pct = 25 + int((completed / max(1, total_work)) * 55)
            if callable(progress_callback):
                try:
                    progress_callback(
                        {
                            "percent": done_pct,
                            "stage": f"Analyzed chunk {completed}/{total_work}",
                            "detail": f"{path} ({index}/{total_in_file})",
                            "current_chunk": completed,
                            "total_chunks": total_work,
                        }
                    )
                except Exception:
                    pass

        return summaries

    def _build_chunk_synthesis_prompt(self, analysis_data, chunk_summaries):
        """Build the final prompt from compact cached chunk summaries."""
        file_tree = analysis_data.get("file_tree", [])
        tech_stack, dependencies = self._detect_tech_stack_and_dependencies(analysis_data)

        tree_text = "\n".join(
            f"{item.get('type', 'file')}: {item.get('name', '')}"
            for item in file_tree
        )

        evidence = []
        for item in chunk_summaries:
            evidence.append(
                f"--- {item.get('file', 'unknown')} / chunk {item.get('chunk', '?')} ---\n"
                f"Summary: {item.get('summary', '')}\n"
                f"Components: {json.dumps(item.get('components', []), ensure_ascii=False)}\n"
                f"Evidence: {json.dumps(item.get('evidence', []), ensure_ascii=False)}"
            )

        evidence_text = "\n".join(evidence)
        if len(evidence_text) > self.max_chunk_chars_for_final:
            evidence_text = evidence_text[:self.max_chunk_chars_for_final] + "\n[CHUNK SUMMARIES TRUNCATED]"

        return f"""
You are a senior software architect analyzing a repository from source-code evidence.
Use ONLY the supplied evidence. Explain specifically what the code does, its data flow,
functions/structs/classes, file I/O or APIs, and system architecture.

REPOSITORY STRUCTURE:
{tree_text[:2000]}

DETECTED TECHNOLOGIES:
{json.dumps(tech_stack)}

DETECTED DEPENDENCIES / HEADERS:
{json.dumps(dependencies[:20])}

CHUNK-LEVEL SOURCE EVIDENCE:
{evidence_text}

Return ONLY valid JSON with this exact structure:
{{
  "what_it_does": "Detailed 3-5 sentence explanation of what the code does, inputs, outputs, and storage/APIs.",
  "project_type": "Best inferred application type",
  "confidence": "High/Medium/Low",
  "confidence_reason": "Strongest code evidence behind the conclusion",
  "architecture": "Detailed system architecture: entry point, layers/modules, key functions/data structures, data flow, and storage/I/O.",
  "tech_stack": ["Exact programming languages, frameworks, libraries, or standard headers used"],
  "core_features": ["Specific feature with brief detail from the code"],
  "core_workflow": ["Step 1: exact input/action", "Step 2: processing", "Step 3: output/storage"],
  "key_components": ["file/module: exact functions and responsibility"],
  "how_to_run": "Concrete compile/install/run commands inferred from the language and entry point",
  "difficulty": "Beginner/Intermediate/Advanced",
  "best_for": "Specific target users or developers"
}}

Do not include any text outside the JSON.
""".strip()

    def save_ollama_output(self, response_text, output_file=None):
        """Save Ollama's raw response exactly as returned by the API."""
        output_path = output_file or self.ollama_raw_output_file
        output_dir = os.path.dirname(os.path.abspath(output_path))
        os.makedirs(output_dir, exist_ok=True)

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(response_text)

        print(f"[INFO] Complete Ollama output saved to: {output_path}")
        return output_path

    def save_output(self, summary, output_file=None):
        """Save the generated summary to a JSON file."""
        output_path = output_file or self.output_file
        output_dir = os.path.dirname(os.path.abspath(output_path))
        os.makedirs(output_dir, exist_ok=True)

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)

        print(f"[INFO] Summary saved to: {output_path}")
        return output_path

    def _generate_intelligent_summary(self, analysis_data):
        """
        Analyzes actual repository source code files, config files, README, and directory structure
        to generate a deep architectural and code file analysis.
        """
        repo_name = analysis_data.get('name', 'This project')
        description = ''
        readme = ''
        file_tree = analysis_data.get('file_tree', [])
        config_files = analysis_data.get('config_files', {})
        key_source_files = analysis_data.get('key_source_files', {})
        tech_stack = list(set(analysis_data.get('tech_stack', [])))
        topics = analysis_data.get('topics', [])
        language = analysis_data.get('language', '')
        dependencies = analysis_data.get('dependencies', [])

        if language and language != 'Unknown' and language not in tech_stack:
            tech_stack.insert(0, language)

        # --- 1. Deep Project File Analysis ---
        project_file_analysis = self._extract_project_file_analysis(key_source_files, config_files)

        # --- 2. API Endpoints Detection ---
        api_endpoints = self._extract_api_endpoints(key_source_files)

        # --- 3. Environment Variables Extraction ---
        env_vars = self._extract_env_vars(key_source_files, config_files)

        # --- 4. Purpose Analysis -> what_it_does ---
        readme_intro = analysis_data.get('readme_intro', '')
        pkg_desc = analysis_data.get('package_description', {}).get('description', '')

        purpose_parts = []
        if readme_intro:
            purpose_parts.append(readme_intro)
        elif pkg_desc:
            purpose_parts.append(pkg_desc)
        elif description and description != 'No description provided':
            purpose_parts.append(description.strip())

        if topics:
            purpose_parts.append(f"Key topics & focus areas: {', '.join(topics[:6])}.")

        if purpose_parts:
            what_it_does = " ".join(purpose_parts[:2]).strip()
            if len(what_it_does) > 600:
                what_it_does = what_it_does[:597] + "..."
            if len(what_it_does) < 5 or what_it_does == "-":
                what_it_does = f"{repo_name} is a software project built with {', '.join(tech_stack[:3]) if tech_stack else 'modern technologies'}."
        else:
            what_it_does = f"{repo_name} is a software project built with {', '.join(tech_stack[:3]) if tech_stack else 'modern technologies'}."

        # --- 4.5 Core Features Analysis ---
        route_paths = analysis_data.get('route_paths', [])
        ui_strings = analysis_data.get('ui_strings', [])
        docstrings = analysis_data.get('docstrings', [])

        keyword_map = {
            'auth': 'Manages user authentication and authorization',
            'login': 'Handles user login',
            'upload': 'Supports file uploads and management',
            'predict': 'Runs predictive models or machine learning inference',
            'match': 'Matches data entities based on criteria',
            'checkout': 'Processes e-commerce checkout and payments',
            'cart': 'Manages shopping cart functionality',
            'booking': 'Handles reservations and bookings',
            'search': 'Provides search capabilities',
            'profile': 'Manages user profiles',
            'dashboard': 'Provides a central data dashboard',
            'generate': 'Generates reports, invoices, or content'
        }

        core_features = set()

        for route in route_paths:
            for kw, phrase in keyword_map.items():
                if kw in route.lower():
                    core_features.add(phrase)

        for text in ui_strings + docstrings:
            for kw, phrase in keyword_map.items():
                if kw in text.lower():
                    core_features.add(phrase)

        # Add basic feature if none found
        if not core_features:
            if api_endpoints:
                core_features.add("Provides REST API endpoints for data integration")
            if 'React' in tech_stack or 'Vue' in tech_stack:
                core_features.add("Provides an interactive web user interface")
            if not core_features:
                core_features.add("Core application logic and processing")

        core_features = list(core_features)[:6]

        # --- 5. How To Run Analysis ---
        how_to_run = self._extract_run_instructions(readme, config_files, tech_stack, key_source_files)

        # --- 6. Architecture Analysis ---
        architecture = self._analyze_architecture(file_tree, config_files, tech_stack, key_source_files)

        # --- 7. Key Components Analysis ---
        key_components = self._analyze_key_components(file_tree, repo_name, project_file_analysis)

        # --- 8. Difficulty & Audience ---
        difficulty = self._assess_difficulty(file_tree, tech_stack, dependencies)
        best_for = self._determine_best_for(repo_name, tech_stack, topics, what_it_does)
        contributing_guide = self._extract_contributing_guide(readme, file_tree)

        return {
            "what_it_does": what_it_does,
            "core_features": core_features,
            "technical_details": {
                "tech_stack": tech_stack if tech_stack else ["Software Development"],
                "architecture": architecture,
                "dependencies": dependencies[:12] if dependencies else ["Core package modules"],
                "api_endpoints": api_endpoints,
                "env_vars": env_vars
            },
            "how_to_run": how_to_run,
            "key_components": key_components,
            "project_file_analysis": project_file_analysis,
            "license": analysis_data.get('license', 'Not specified'),
            "difficulty": difficulty,
            "best_for": best_for,
            "contributing_guide": contributing_guide
        }

    def _detect_tech_stack_and_dependencies(self, analysis_data):
        """Infer real languages, libraries, headers, and imports from files and metadata."""
        key_source_files = analysis_data.get("key_source_files", {}) or {}
        config_files = analysis_data.get("config_files", {}) or {}
        combined = {**config_files, **key_source_files}

        tech_stack = []
        seen_tech = set()

        def add_tech(item):
            clean = str(item or "").strip()
            if not clean or clean.lower() in {"unknown", "software development", "none"}:
                return
            if clean.lower() not in seen_tech:
                seen_tech.add(clean.lower())
                tech_stack.append(clean)

        # 1. Existing analyzer detections + GitHub primary language
        for t in analysis_data.get("tech_stack", []) or []:
            add_tech(t)
        add_tech(analysis_data.get("language", ""))

        # 2. Language detection by file extension
        ext_map = {
            ".c": "C",
            ".h": "C Header",
            ".cpp": "C++",
            ".cc": "C++",
            ".cxx": "C++",
            ".hpp": "C++",
            ".py": "Python",
            ".js": "JavaScript",
            ".mjs": "JavaScript",
            ".cjs": "JavaScript",
            ".jsx": "React (JSX)",
            ".ts": "TypeScript",
            ".tsx": "React (TSX)",
            ".java": "Java",
            ".go": "Go",
            ".rs": "Rust",
            ".php": "PHP",
            ".rb": "Ruby",
            ".cs": "C#",
            ".sql": "SQL",
            ".html": "HTML",
            ".sh": "Shell Script",
            ".ps1": "PowerShell",
            ".bat": "Windows Batch",
        }
        for path in combined:
            ext = os.path.splitext(path.lower())[1]
            if ext in ext_map:
                add_tech(ext_map[ext])

        # 3. Code-level imports / headers / dependencies
        dependencies = []
        seen_dep = set()

        def add_dep(item):
            clean = str(item or "").strip()
            if not clean or clean.lower() in {"core package modules", "none"}:
                return
            if clean.lower() not in seen_dep:
                seen_dep.add(clean.lower())
                dependencies.append(clean)

        for d in analysis_data.get("dependencies", []) or []:
            add_dep(d)

        c_header_labels = {
            "stdio.h": "C Standard Library (stdio.h — I/O)",
            "stdlib.h": "C Standard Library (stdlib.h — memory/utils)",
            "string.h": "C Standard Library (string.h — strings)",
            "math.h": "C Math Library (math.h)",
            "time.h": "C Time Library (time.h)",
            "conio.h": "Windows/DOS Console I/O (conio.h)",
            "windows.h": "Win32 API (windows.h)",
        }

        for path, content in key_source_files.items():
            if not content:
                continue
            ext = os.path.splitext(path.lower())[1]
            if ext in (".c", ".h", ".cpp", ".cc", ".cxx", ".hpp"):
                for inc in re.findall(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]', content, re.MULTILINE):
                    add_dep(inc)
                    if inc.lower() in c_header_labels:
                        add_tech(c_header_labels[inc.lower()])
                if re.search(r'\bfopen\s*\(', content):
                    add_tech("File-based Persistence (fopen/FILE*)")
            elif ext == ".py":
                for mod in re.findall(r'^\s*(?:from\s+([a-zA-Z0-9_]+)|import\s+([a-zA-Z0-9_]+))', content, re.MULTILINE):
                    add_dep(mod[0] or mod[1])
            elif ext in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"):
                for mod in re.findall(r'(?:from\s+["\']([^"\'./][^"\']*)["\']|require\(["\']([^"\'./][^"\']*)["\']\))', content):
                    add_dep((mod[0] or mod[1]).split("/")[0])

        return tech_stack[:12], dependencies[:20]

    def _extract_project_file_analysis(self, key_source_files, config_files, chunk_summaries=None):
        """Analyzes source/config files and enriches insights with LLM chunk summaries."""
        file_analysis = []
        combined_files = {**config_files, **key_source_files}

        # Map chunk summaries by normalized file path
        chunk_by_file = {}
        for item in chunk_summaries or []:
            fpath = str(item.get("file", "")).replace("\\", "/").strip()
            if not fpath:
                continue
            summary_text = str(item.get("summary", "")).strip()
            comps = [str(c).strip() for c in (item.get("components") or []) if str(c).strip()]
            entry = chunk_by_file.setdefault(fpath, {"summaries": [], "components": []})
            if summary_text:
                entry["summaries"].append(summary_text)
            for c in comps:
                if c not in entry["components"]:
                    entry["components"].append(c)

        for path, content in combined_files.items():
            norm_path = str(path).replace("\\", "/")
            lines = (content or "").splitlines()
            line_count = len(lines)
            path_lower = path.lower()
            ext = os.path.splitext(path_lower)[1]
            role = "Source Code Module"
            insights = []

            if 'package.json' in path_lower:
                role = "Node.js Package Manifest & Dependencies"
                try:
                    data = json.loads(content)
                    scripts = list(data.get('scripts', {}).keys())
                    if scripts:
                        insights.append(f"Npm scripts: `{', '.join(scripts[:6])}`")
                except Exception:
                    pass
            elif 'requirements.txt' in path_lower:
                role = "Python Package Dependencies"
                insights.append(f"{line_count} dependencies listed")
            elif 'docker-compose' in path_lower:
                role = "Docker Multi-Container Composition"
                services = re.findall(r'^\s\s([a-zA-Z0-9_-]+):', content, re.MULTILINE)
                if services:
                    insights.append(f"Services: `{', '.join(services[:5])}`")
            elif 'dockerfile' in path_lower:
                role = "Container Image Build Spec"
                base_img = re.search(r'(?i)^FROM\s+([^\s]+)', content, re.MULTILINE)
                if base_img:
                    insights.append(f"Base image: `{base_img.group(1)}`")
            elif path_lower.endswith(('.md', '.rst')):
                role = "Project Documentation"
                insights.append(f"{line_count} lines of documentation")
            elif ext in ('.txt', '.csv'):
                if re.search(r'(bill|receipt|invoice|order|output|log)', path_lower):
                    role = "Billing / Output Data File"
                elif line_count == 0:
                    role = "Empty Data / Placeholder Text File"
                else:
                    role = "Text Data / Reference File"
                insights.append(f"{line_count} lines" + (" (empty file)" if line_count == 0 else ""))
            elif ext in ('.c', '.cpp', '.cc', '.cxx', '.h', '.hpp'):
                has_main = bool(re.search(r'\b(?:int|void)\s+main\s*\(', content or ""))
                role = (
                    f"{'C++' if ext in ('.cpp', '.cc', '.cxx', '.hpp') else 'C'} "
                    + ("Application Entry Point & Core Logic" if has_main else "Module / Header File")
                )
                headers = re.findall(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]', content or "", re.MULTILINE)
                structs = re.findall(r'\b(?:struct|class)\s+([a-zA-Z_][a-zA-Z0-9_]*)', content or "")
                c_funcs = re.findall(
                    r'^\s*(?:static\s+|inline\s+|const\s+)*(?:void|int|float|double|char|long|short|bool|FILE)\s*\*?\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\([^;]*\)\s*\{',
                    content or "",
                    re.MULTILINE,
                )
                c_funcs = [f for f in dict.fromkeys(c_funcs) if f not in {'if', 'for', 'while', 'switch', 'else'}]
                if headers:
                    insights.append(f"Headers: `{', '.join(dict.fromkeys(headers))}`")
                if structs:
                    insights.append(f"Structs: `{', '.join(list(dict.fromkeys(structs))[:6])}`")
                if c_funcs:
                    insights.append(f"Functions: `{', '.join(c_funcs[:8])}`")
                if re.search(r'\bfopen\s*\(', content or ""):
                    file_refs = re.findall(r'fopen\s*\(\s*"([^"]+)"', content or "")
                    if file_refs:
                        insights.append(f"File I/O: `{', '.join(dict.fromkeys(file_refs))}`")
                    else:
                        insights.append("Uses file I/O (`fopen`)")
            elif re.search(r'(?:main|app|server)\.py$', path_lower):
                role = "Backend Service Entry Point & API Server"
                endpoints = re.findall(r'@(?:app|router)\.(get|post|put|delete|patch)\(["\']([^"\']+)["\']', content, re.IGNORECASE)
                if endpoints:
                    insights.append(f"{len(endpoints)} API endpoints defined")
            elif re.search(r'(?:App|index)\.(?:jsx|tsx|js|ts)$', path_lower):
                role = "Frontend Root Component / Application Shell"
                components = re.findall(r'<([A-Z][a-zA-Z0-9]+)', content)
                if components:
                    unique_comps = list(set(components))[:5]
                    insights.append(f"Components rendered: `{', '.join(unique_comps)}`")
            elif 'routes' in path_lower or 'controller' in path_lower or 'api' in path_lower:
                role = "API Routing & Request Controller Module"
                routes = re.findall(r'(?:app|router)\.(get|post|put|delete)\(["\']([^"\']+)["\']', content, re.IGNORECASE)
                if routes:
                    insights.append(f"{len(routes)} route handlers")
            elif 'component' in path_lower or path_lower.endswith(('.jsx', '.tsx', '.vue')):
                role = "User Interface Component View"
                state_hooks = re.findall(r'use(?:State|Effect|Context|Reducer)\b', content)
                if state_hooks:
                    insights.append(f"React state hooks: `{', '.join(list(set(state_hooks)))[:30]}`")
            elif 'service' in path_lower or 'util' in path_lower or 'helper' in path_lower:
                role = "Business Logic & Utility Helper Module"
                funcs = re.findall(r'(?:def|function|const)\s+([a-zA-Z0-9_]+)', content)
                if funcs:
                    insights.append(f"Functions: `{', '.join(list(set(funcs))[:5])}`")
            elif 'model' in path_lower or 'schema' in path_lower or 'entity' in path_lower or 'db' in path_lower:
                role = "Data Model & Database Schema Definition"
                classes = re.findall(r'(?:class|model|struct)\s+([a-zA-Z0-9_]+)', content)
                if classes:
                    insights.append(f"Entities: `{', '.join(list(set(classes))[:5])}`")
            elif 'test' in path_lower or 'spec' in path_lower:
                role = "Automated Test Suite & Specification"
                tests = re.findall(r'(?:def test_|it\(|test\()\s*["\']?([^"\']+)["\']?', content)
                if tests:
                    insights.append(f"{len(tests)} test cases defined")
            else:
                funcs = re.findall(r'(?:def|function|const|class)\s+([a-zA-Z0-9_]+)', content or "")
                if funcs:
                    insights.append(f"Symbols: `{', '.join(list(dict.fromkeys(funcs))[:6])}`")

            # Enrich with LLM chunk summary if available
            ai_info = chunk_by_file.get(norm_path)
            if ai_info and ai_info["summaries"]:
                insights.append(ai_info["summaries"][0][:260])

            insight_text = " | ".join(insights) if insights else f"{line_count} lines of code"

            file_analysis.append({
                "file": path,
                "lines": line_count,
                "role": role,
                "insights": insight_text
            })

        return file_analysis

    def _extract_api_endpoints(self, key_source_files):
        """Scans code files for REST API route definitions"""
        endpoints = []

        for path, content in key_source_files.items():
            # Python FastAPI / Flask routes
            py_matches = re.findall(r'@(?:app|router)\.(get|post|put|delete|patch)\(["\']([^"\']+)["\']', content, re.IGNORECASE)
            for method, route in py_matches:
                endpoints.append({
                    "method": method.upper(),
                    "path": route,
                    "source_file": path
                })

            # Node Express / Router routes
            js_matches = re.findall(r'(?:app|router)\.(get|post|put|delete|patch)\(["\']([^"\']+)["\']', content, re.IGNORECASE)
            for method, route in js_matches:
                endpoints.append({
                    "method": method.upper(),
                    "path": route,
                    "source_file": path
                })

        return endpoints[:30]

    def _extract_env_vars(self, key_source_files, config_files):
        """Scans code and config files for required environment variables"""
        env_vars = set()
        combined = {**config_files, **key_source_files}

        if '.env.example' in combined:
            lines = combined['.env.example'].splitlines()
            for line in lines:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    var_name = line.split('=')[0].strip()
                    if var_name: env_vars.add(var_name)

        for content in key_source_files.values():
            py_env = re.findall(r'os\.(?:getenv|environ\.get)\(["\']([A-Z0-9_]+)["\']', content)
            js_env = re.findall(r'process\.env\.([A-Z0-9_]+)', content)
            for v in py_env + js_env:
                if len(v) > 2:
                    env_vars.add(v)

        return list(env_vars)[:10]

    def _clean_readme_markdown(self, readme):
        """Strips badges, HTML tags, images, and empty markdown headers."""
        if not readme or readme == "No README found":
            return ""
        text = re.sub(r'!\[.*?\]\(.*?\)', '', readme)
        text = re.sub(r'<img.*?>', '', text, flags=re.IGNORECASE)
        text = re.sub(r'<a.*?><img.*?></a>', '', text, flags=re.IGNORECASE)
        text = re.sub(r'<.*?>', '', text)
        return text

    def _extract_lead_paragraph(self, clean_readme, repo_name):
        """Extracts first meaningful paragraph from README after titles"""
        if not clean_readme:
            return ""
        lines = clean_readme.split('\n')
        paragraphs = []
        curr = []
        for line in lines:
            line_str = line.strip()
            if line_str.startswith('#') or line_str.startswith('===') or line_str.startswith('---'):
                if curr:
                    paragraphs.append(" ".join(curr))
                    curr = []
            elif line_str:
                curr.append(line_str)
            else:
                if curr:
                    paragraphs.append(" ".join(curr))
                    curr = []
        if curr:
            paragraphs.append(" ".join(curr))

        for p in paragraphs:
            if len(p) > 30 and not p.startswith('[') and not p.startswith('http'):
                return p[:300]
        return ""

    def _extract_run_instructions(self, readme, config_files, tech_stack, key_source_files=None):
        """Extracts run instructions from README or package scripts and source entry points"""
        if 'package.json' in config_files:
            try:
                pkg_data = json.loads(config_files['package.json'])
                scripts = pkg_data.get('scripts', {})
                run_steps = ["1. Run `npm install` to install dependencies."]
                if 'dev' in scripts:
                    run_steps.append("2. Run `npm run dev` to start the development server.")
                elif 'start' in scripts:
                    run_steps.append("2. Run `npm start` to run the application.")
                elif 'build' in scripts:
                    run_steps.append("2. Run `npm run build` to compile the project.")
                if len(run_steps) > 1:
                    return "\n".join(run_steps)
            except:
                pass

        if readme and readme != "No README found":
            run_match = re.search(r'(?i)(?:#+|\*\*|\b)(getting started|installation|quick start|how to run|usage|setup|running)\b(.*?)(?=\n#+|\n\*\*|\Z)', readme, re.DOTALL)
            if run_match:
                extracted = run_match.group(2).strip()
                if len(extracted) > 30:
                    lines = [line.strip() for line in extracted.split('\n') if line.strip() and not line.strip().startswith('```')]
                    return "\n".join(lines[:8])

        key_source_files = key_source_files or {}
        c_files = [p for p in key_source_files if p.lower().endswith('.c')]
        cpp_files = [p for p in key_source_files if p.lower().endswith(('.cpp', '.cc', '.cxx'))]
        java_files = [p for p in key_source_files if p.lower().endswith('.java')]

        if c_files or 'C' in tech_stack:
            entry = c_files[0] if c_files else 'main.c'
            exe = os.path.splitext(os.path.basename(entry))[0]
            return (
                "1. Install GCC (MinGW on Windows or `build-essential` on Linux).\n"
                f"2. Compile: `gcc {entry} -o {exe}`\n"
                f"3. Run: `./{exe}` (Windows: `{exe}.exe`)"
            )
        if cpp_files or 'C++' in tech_stack:
            entry = cpp_files[0] if cpp_files else 'main.cpp'
            exe = os.path.splitext(os.path.basename(entry))[0]
            return (
                "1. Install G++.\n"
                f"2. Compile: `g++ {entry} -o {exe}`\n"
                f"3. Run: `./{exe}` (Windows: `{exe}.exe`)"
            )
        if java_files or 'Java' in tech_stack:
            entry = java_files[0] if java_files else 'Main.java'
            cls = os.path.splitext(os.path.basename(entry))[0]
            return f"1. Compile: `javac {entry}`\n2. Run: `java {cls}`"
        if any(t in ['Python', 'FastAPI', 'Flask', 'Django'] for t in tech_stack):
            return "1. Clone repository.\n2. Run `pip install -r requirements.txt`.\n3. Run entrypoint script (`python main.py` or `uvicorn`)."
        elif any(t in ['Node.js', 'React', 'Vue.js', 'Next.js'] for t in tech_stack):
            return "1. Clone repository.\n2. Run `npm install`.\n3. Run `npm run dev` or `npm start`."
        elif 'Rust' in tech_stack:
            return "1. Clone repository.\n2. Run `cargo build`.\n3. Run `cargo run`."
        elif 'Go' in tech_stack:
            return "1. Clone repository.\n2. Run `go run main.go`."

        return "Run using the detected project entry point and configuration files."

    def _analyze_architecture(self, file_tree, config_files, tech_stack, key_source_files=None):
        """Infers detailed system architecture from directory layout, code, data structures, and I/O"""
        tree_paths = [item['name'].lower() for item in file_tree]
        key_source_files = key_source_files or {}

        is_monorepo = 'packages' in tree_paths or 'lerna.json' in config_files
        has_frontend = any('frontend' in p or 'client' in p or 'ui' in p for p in tree_paths)
        has_backend = any('backend' in p or 'server' in p or 'api' in p for p in tree_paths)
        has_docker = 'dockerfile' in [p.lower() for p in config_files.keys()] or 'docker-compose.yml' in [p.lower() for p in config_files.keys()]

        entry_points = []
        data_structures = []
        functions = []
        io_files = []
        for path, code in key_source_files.items():
            if not code:
                continue
            if re.search(r'\b(?:int|void)\s+main\s*\(|if\s+__name__\s*==|app\s*=\s*(?:FastAPI|Flask|express)', code):
                entry_points.append(path)
            for s in re.findall(r'\b(?:struct|class)\s+([a-zA-Z_][a-zA-Z0-9_]*)', code):
                if s not in data_structures:
                    data_structures.append(s)
            for f in re.findall(
                r'^\s*(?:def|function|(?:void|int|float|double|char|FILE)\s*\*?)\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(',
                code,
                re.MULTILINE,
            ):
                if f not in functions and f not in {'if', 'for', 'while', 'switch', 'else', 'main'}:
                    functions.append(f)
            for fref in re.findall(r'fopen\s*\(\s*"([^"]+)"', code):
                if fref not in io_files:
                    io_files.append(fref)

        arch_lines = []
        if is_monorepo:
            arch_lines.append("Architecture Pattern: Monorepo organizing workspace modules into package sub-directories.")
        elif has_frontend and has_backend:
            arch_lines.append("Architecture Pattern: Full-stack decoupled client/server architecture with separate frontend and backend services.")
        elif any(p.startswith('src/') for p in tree_paths):
            arch_lines.append("Architecture Pattern: Modular layered layout with core logic under `src/`.")
        elif any(p.endswith(('.c', '.cpp')) for p in tree_paths):
            arch_lines.append("Architecture Pattern: Single-process procedural CLI application with menu-driven/function-based control flow.")
        else:
            arch_lines.append("Architecture Pattern: Single-tier modular repository organization.")

        if entry_points:
            arch_lines.append(f"Entry Point(s): {', '.join(f'`{e}`' for e in entry_points[:3])}.")
        if data_structures:
            arch_lines.append(f"Data Structures / Entities: {', '.join(f'`{d}`' for d in data_structures[:8])}.")
        if functions:
            arch_lines.append(f"Core Functions / Routines: {', '.join(f'`{f}()`' for f in functions[:10])}.")
        if io_files:
            arch_lines.append(f"Storage / File I/O: Reads/writes {', '.join(f'`{r}`' for r in io_files[:6])}.")
        elif any(p.endswith('.txt') for p in tree_paths):
            txt_files = [item['name'] for item in file_tree if item['name'].lower().endswith('.txt')][:5]
            arch_lines.append(f"Auxiliary Data Files: {', '.join(f'`{t}`' for t in txt_files)}.")
        if has_docker:
            arch_lines.append("Deployment: Includes Docker containerization configuration.")

        arch_lines.append(f"Inspected {len(key_source_files)} source file(s) across {len(file_tree)} repository entries.")
        return "\n".join(arch_lines)

    def _analyze_key_components(self, file_tree, repo_name, project_file_analysis=None):
        """Maps file tree directories and inspected files to component roles"""
        directories = list(set([item['name'].split('/')[0] for item in file_tree if '/' in item['name']] + [item['name'] for item in file_tree if item['type'] == 'tree']))[:10]

        role_map = {
            'src': 'Core application logic and module implementation',
            'packages': 'Sub-packages and modular workspace libraries',
            'components': 'Reusable UI component library',
            'pages': 'Application views and page routing',
            'api': 'REST / GraphQL API routing',
            'backend': 'Backend server application & API services',
            'frontend': 'Frontend user interface client',
            'services': 'Business logic services & integrations',
            'utils': 'Helper utilities and shared functions',
            'docs': 'Project documentation & specifications',
            'tests': 'Automated unit and integration test suite',
            'test': 'Test suite and test fixtures',
            'scripts': 'Build and deployment scripts',
            'public': 'Static assets and public web files',
            'config': 'Application configuration settings'
        }

        components = []
        for d in directories:
            d_lower = d.lower()
            role = role_map.get(d_lower, f"Sub-directory for `{d}` functionality")
            components.append(f"`{d}/`: {role}")

        if not components:
            components = ["`src/`: Primary source code and logic"]

        return components[:8]

    def _assess_difficulty(self, file_tree, tech_stack, dependencies):
        """Calculates project contribution difficulty based on complexity"""
        score = 0
        if len(file_tree) > 20: score += 1
        if len(dependencies) > 10: score += 1
        if any(t in ['C++', 'Rust', 'Go', 'Assembly'] for t in tech_stack): score += 1
        if any(item['name'].lower() == 'packages' for item in file_tree): score += 1

        if score == 0:
            return "Beginner"
        elif score <= 2:
            return "Intermediate"
        else:
            return "Advanced"

    def _determine_best_for(self, repo_name, tech_stack, topics, purpose):
        """Determines best target audience based on domain and tech stack"""
        if topics:
            top_str = ", ".join(topics[:3])
            return f"Developers and teams interested in {top_str} and {tech_stack[0] if tech_stack else 'modern software'}."
        elif tech_stack:
            return f"Software engineers working with {', '.join(tech_stack[:2])} looking to integrate or learn from {repo_name}."
        else:
            return f"Developers looking to explore and contribute to open source {repo_name} projects."

    def _extract_contributing_guide(self, readme, file_tree):
        """Extracts contributing section from README or file tree"""
        tree_files = [item['name'].lower() for item in file_tree]
        if 'contributing.md' in tree_files:
            return "Refer to the dedicated `CONTRIBUTING.md` file in the repository root for detailed pull request guidelines."

        if readme and readme != "No README found":
            contrib_match = re.search(r'(?i)(?:#+|\*\*|\b)(contributing|contribution|how to contribute)\b(.*?)(?=\n#+|\n\*\*|\Z)', readme, re.DOTALL)
            if contrib_match:
                extracted = contrib_match.group(2).strip()
                if len(extracted) > 20:
                    return extracted[:300]

        return "Contribution workflow cannot be inferred reliably from source code alone."

    def _build_prompt(self, analysis_data):
        """
        Build a code-first repository understanding prompt.

        Documentation and repository descriptions are intentionally excluded
        from the LLM evidence. The model should infer the project from code,
        structure, routes, imports, models and component behavior.
        """
        source_files = analysis_data.get("key_source_files", {})
        file_tree = analysis_data.get("file_tree", [])
        tech_stack = analysis_data.get("tech_stack", [])
        dependencies = analysis_data.get("dependencies", [])

        # Repository structure is important even when source files are large.
        tree_text = "\n".join(
            f"{item.get('type', 'file')}: {item.get('name', '')}"
            for item in file_tree
        )

        # Send substantially more source evidence than the previous 15K limit.
        # Each file gets a bounded section so one huge file cannot dominate.
        source_parts = []
        total_chars = 0
        max_chars = 16000

        # Prioritize entry points, routes, services, models and frontend roots.
        def source_priority(path):
            p = path.lower()
            score = 0
            if re.search(r'(main|app|server|index)\.(py|js|jsx|ts|tsx)$', p):
                score += 100
            if any(x in p for x in ('route', 'router', 'controller', 'service', 'model', 'schema')):
                score += 60
            if any(x in p for x in ('api', 'backend', 'frontend', 'src')):
                score += 20
            return score

        ordered_sources = sorted(
            source_files.items(),
            key=lambda item: source_priority(item[0]),
            reverse=True
        )

        for path, code in ordered_sources:
            if not code:
                continue

            # Remove common comment lines so prose in comments does not become
            # the model's primary source of project-purpose information.
            cleaned = code

            if path.lower().endswith(".py"):
                import re as _re
                cleaned = _re.sub(r'(?m)^\\s*#.*$', '', cleaned)

            if path.lower().endswith((
                ".js", ".jsx", ".ts", ".tsx", ".java", ".c", ".cpp",
                ".h", ".hpp", ".go", ".rs", ".cs", ".kt", ".swift"
            )):
                import re as _re
                cleaned = _re.sub(r'(?m)^\\s*//.*$', '', cleaned)

            cleaned = cleaned.strip()
            if not cleaned:
                continue

            # Keep more than the old first-100-lines strategy.
            if len(cleaned) > 5000:
                cleaned = cleaned[:5000] + "\n[FILE TRUNCATED]"

            block = f"\n--- SOURCE FILE: {path} ---\n{cleaned}\n"

            if total_chars + len(block) > max_chars:
                break

            source_parts.append(block)
            total_chars += len(block)

        source_text = "".join(source_parts)

        prompt = f"""
You are an expert software architect analyzing a repository ONLY from its
source code and code structure.

IMPORTANT: THIS IS CODE-ONLY ANALYSIS.

DO NOT use:
- README.md or any README
- documentation files
- package/project descriptions
- repository topics or metadata
- badges
- author-written project descriptions
- comments or docstrings as evidence

Do NOT identify the project merely from its framework or language.

Infer the actual purpose from executable/source code such as:
- imports and libraries actually used
- classes and functions
- function calls
- API endpoints and handlers
- database models and queries
- frontend components and user interactions
- state management
- authentication/authorization logic
- file processing
- algorithms
- external service integrations
- configuration used by the application
- relationships between modules
- data flow from input to output

Your primary task is to answer:

1. WHAT PROJECT IS THIS?
2. WHAT REAL-WORLD PROBLEM DOES IT SOLVE?
3. WHAT DOES THE USER ACTUALLY DO WITH IT?
4. WHAT IS THE END-TO-END WORKFLOW?
5. WHAT ARE THE MAIN FEATURES?
6. HOW DO THE MAJOR CODE COMPONENTS WORK TOGETHER?

Be conservative. If the code does not provide enough evidence, report
"Unknown" or lower confidence instead of inventing functionality.

REPOSITORY STRUCTURE:
{tree_text[:6000]}

DETECTED TECHNOLOGIES:
{json.dumps(tech_stack)}

DETECTED DEPENDENCIES:
{json.dumps(dependencies[:30])}

SOURCE CODE:
{source_text}

Return ONLY valid JSON with exactly this structure:

{{
  "what_it_does": "Clear 2-4 sentence plain-language explanation of the actual software behavior.",
  "project_type": "Best inferred application/project type.",
  "confidence": "High/Medium/Low",
  "confidence_reason": "Strongest code evidence behind the conclusion.",
  "core_features": [
    "Feature directly supported by source code"
  ],
  "core_workflow": [
    "Step 1",
    "Step 2",
    "Step 3"
  ],
  "key_components": [
    "path/component: purpose inferred from its code"
  ],
  "difficulty": "Beginner/Intermediate/Advanced",
  "best_for": "Likely target users or developers of the software"
}}

Do not include any text outside the JSON.
"""
        return prompt

    def _format_architecture_value(self, value):
        """Convert either a string or a structured architecture dict into clean readable text."""
        if not value:
            return ""
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            return "\n".join(self._stringify_item(v) for v in value if self._stringify_item(v))
        if isinstance(value, dict):
            lines = []
            label_map = {
                "entry_point": "Entry Point",
                "layers_modules": "Layers / Modules",
                "key_functions_data_structures": "Key Functions & Data Structures",
                "data_flow": "Data Flow",
                "storage_io": "Storage / File I/O",
                "components": "Components",
                "notes": "Notes",
            }
            for key, raw_val in value.items():
                label = label_map.get(key, key.replace("_", " ").title())
                if isinstance(raw_val, list) and raw_val:
                    lines.append(f"{label}:")
                    for entry in raw_val:
                        formatted = self._stringify_item(entry)
                        if formatted:
                            lines.append(f"  - {formatted}")
                elif isinstance(raw_val, dict):
                    lines.append(f"{label}: {self._stringify_item(raw_val)}")
                elif raw_val:
                    lines.append(f"{label}: {raw_val}")
            return "\n".join(lines).strip()
        return str(value).strip()

    def _stringify_item(self, item):
        """Flatten any LLM-returned dict/list item into a clean human-readable string."""
        if item is None:
            return ""
        if isinstance(item, str):
            return item.strip()
        if isinstance(item, dict):
            if "function" in item and ("responsible" in item or "responsibility" in item or "description" in item):
                desc = item.get("responsible") or item.get("responsibility") or item.get("description")
                return f"{item['function']}(): {desc}"
            if "input" in item and "output" in item:
                return f"{item['input']} → {item['output']}"
            if "file" in item and ("description" in item or "responsibility" in item or "role" in item):
                desc = item.get("description") or item.get("responsibility") or item.get("role")
                return f"{item['file']}: {desc}"
            # Handle keys like "file/module" + "responsibility"
            file_key = next((k for k in item if any(w in k.lower() for w in ("file", "module", "path", "component", "name"))), None)
            desc_key = next((k for k in item if k != file_key and any(w in k.lower() for w in ("resp", "desc", "purpose", "role"))), None)
            if file_key and desc_key:
                return f"{item[file_key]}: {item[desc_key]}"
            return " — ".join(f"{k}: {v}" for k, v in item.items() if v not in (None, "", []))
        if isinstance(item, list):
            return ", ".join(self._stringify_item(x) for x in item if self._stringify_item(x))
        return str(item).strip()

    def _normalize_string_list(self, value):
        if not value:
            return []
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, list):
            return [s for s in (self._stringify_item(item) for item in value) if s]
        text = self._stringify_item(value)
        return [text] if text else []

    def _merge_deterministic_analysis(self, result, analysis_data, chunk_summaries=None):
        """Merge AI insights with verified code-level languages, dependencies, file roles, and architecture."""
        if not isinstance(result, dict):
            result = {}

        key_source_files = analysis_data.get("key_source_files", {})
        config_files = analysis_data.get("config_files", {})
        file_tree = analysis_data.get("file_tree", [])

        detected_tech, detected_deps = self._detect_tech_stack_and_dependencies(analysis_data)

        # Normalize LLM list/string fields so the frontend never receives raw objects
        result["what_it_does"] = self._stringify_item(result.get("what_it_does"))
        result["core_features"] = self._normalize_string_list(result.get("core_features"))
        result["core_workflow"] = self._normalize_string_list(result.get("core_workflow"))
        result["key_components"] = self._normalize_string_list(result.get("key_components"))

        # Merge LLM tech stack with deterministic detections (real items only)
        llm_tech = self._normalize_string_list(
            result.get("tech_stack") or (result.get("technical_details") or {}).get("tech_stack") or []
        )
        merged_tech = []
        seen = set()
        for item in list(detected_tech) + list(llm_tech):
            clean = str(item or "").strip()
            if not clean or clean.lower() in {"software development", "unknown", "none"}:
                continue
            if clean.lower() not in seen:
                seen.add(clean.lower())
                merged_tech.append(clean)
        tech_stack = merged_tech[:14] or ["General Purpose Code"]

        # Deterministic + AI-enriched file-by-file analysis
        result["project_file_analysis"] = self._extract_project_file_analysis(
            key_source_files, config_files, chunk_summaries=chunk_summaries
        )

        technical = result.setdefault("technical_details", {})
        technical["tech_stack"] = tech_stack
        technical["dependencies"] = detected_deps[:16] if detected_deps else ["Standard library only (no external packages)"]
        technical["api_endpoints"] = self._extract_api_endpoints(key_source_files)
        technical["env_vars"] = self._extract_env_vars(key_source_files, config_files)

        det_arch = self._analyze_architecture(
            file_tree, config_files, tech_stack, key_source_files
        )
        llm_arch = self._format_architecture_value(result.get("architecture") or technical.get("architecture"))
        if llm_arch and len(llm_arch) > 40 and llm_arch.lower() != "standard layout.":
            technical["architecture"] = f"{llm_arch}\n\n{det_arch}"
        else:
            technical["architecture"] = det_arch
        # Keep top-level architecture as a formatted string as well
        result["architecture"] = technical["architecture"]
        result["tech_stack"] = tech_stack

        llm_run = self._stringify_item(result.get("how_to_run"))
        if (
            not llm_run
            or "refer to readme" in llm_run.lower()
            or "excluded from analysis" in llm_run.lower()
            or "detected project entry point" in llm_run.lower()
        ):
            result["how_to_run"] = self._extract_run_instructions(
                "", config_files, tech_stack, key_source_files
            )
        else:
            result["how_to_run"] = llm_run

        if not result.get("contributing_guide") or result.get("contributing_guide") == "Check repo issues.":
            result["contributing_guide"] = self._extract_contributing_guide("", file_tree)

        if not result.get("license") or result.get("license") == "Unknown":
            result["license"] = analysis_data.get("license", "Not specified")

        if not result.get("difficulty"):
            result["difficulty"] = self._assess_difficulty(file_tree, tech_stack, dependencies)

        if not result.get("best_for") or result.get("best_for") == "Developers":
            result["best_for"] = self._determine_best_for(
                analysis_data.get('name', 'This project'), tech_stack, analysis_data.get('topics', []), result.get('what_it_does', '')
            )

        return result

    def _extract_json(self, text):
        """Try to extract JSON from text that might contain markdown fences or be truncated."""
        if not text:
            return {}

        # 1. Strip markdown fences if present
        cleaned_text = re.sub(r'^```(?:json)?\s*', '', text.strip(), flags=re.MULTILINE)
        cleaned_text = re.sub(r'\s*```$', '', cleaned_text.strip(), flags=re.MULTILINE)

        # 2. Try standard json parsing on the cleanest slice
        try:
            start = cleaned_text.find('{')
            end = cleaned_text.rfind('}') + 1
            if start != -1 and end > start:
                return json.loads(cleaned_text[start:end])
        except Exception:
            pass

        # 3. Robust regex-based partial field extraction in case of truncation
        partial_data = {}

        what_match = re.search(r'"what_it_does"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', text)
        if what_match:
            partial_data["what_it_does"] = what_match.group(1).encode('utf-8').decode('unicode_escape', 'ignore')

        project_type_match = re.search(r'"project_type"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', text)
        if project_type_match:
            partial_data["project_type"] = project_type_match.group(1)

        confidence_match = re.search(r'"confidence"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', text)
        if confidence_match:
            partial_data["confidence"] = confidence_match.group(1)

        confidence_reason_match = re.search(r'"confidence_reason"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', text)
        if confidence_reason_match:
            partial_data["confidence_reason"] = confidence_reason_match.group(1)

        difficulty_match = re.search(r'"difficulty"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', text)
        if difficulty_match:
            partial_data["difficulty"] = difficulty_match.group(1)

        best_for_match = re.search(r'"best_for"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', text)
        if best_for_match:
            partial_data["best_for"] = best_for_match.group(1)

        features_match = re.search(r'"core_features"\s*:\s*\[(.*?)\]', text, re.DOTALL)
        if features_match:
            items = re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', features_match.group(1))
            if items:
                partial_data["core_features"] = items

        workflow_match = re.search(r'"core_workflow"\s*:\s*\[(.*?)\]', text, re.DOTALL)
        if workflow_match:
            items = re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', workflow_match.group(1))
            if items:
                partial_data["core_workflow"] = items

        components_match = re.search(r'"key_components"\s*:\s*\[(.*?)\]', text, re.DOTALL)
        if components_match:
            items = re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', components_match.group(1))
            if items:
                partial_data["key_components"] = items

        if partial_data.get("what_it_does"):
            return partial_data

        return {}
