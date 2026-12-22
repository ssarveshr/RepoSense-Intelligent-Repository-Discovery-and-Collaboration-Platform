import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';

import { SearchIcon, StarIcon } from '../components/icons';
import { fetchTrending, searchRepositories } from '../services/api';

const categories = ["Web Development", "Machine Learning", "IoT", "DevOps", "Blockchain", "Cybersecurity"];

export default function Home() {
  const [repositories, setRepositories] = useState([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [activeQuery, setActiveQuery] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [hasSearched, setHasSearched] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    loadTrending();
  }, []);

  const loadTrending = async () => {
    setIsLoading(true);
    setError("");
    try {
      const data = await fetchTrending();
      setRepositories(Array.isArray(data) ? data : (data.results || []));
      setHasSearched(false);
      setActiveQuery("");
    } catch (err) {
      setError(err.message || "Failed to load trending repositories.");
      setRepositories([]);
    } finally {
      setIsLoading(false);
    }
  };

  const runSearch = async (query) => {
    const trimmed = query.trim();
    if (!trimmed) return;

    setIsLoading(true);
    setHasSearched(true);
    setActiveQuery(trimmed);
    setError("");
    try {
      const data = await searchRepositories(trimmed);
      if (data.error) {
        setError(data.error);
        setRepositories([]);
      } else {
        setRepositories(data.results || []);
      }
    } catch (err) {
      setError(err.message || "Search failed. Make sure the backend is running.");
      setRepositories([]);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSearch = (e) => {
    if (e) e.preventDefault();
    runSearch(searchQuery);
  };

  const handleCategoryClick = (cat) => {
    setSearchQuery(cat);
    runSearch(cat);
  };

  const handleClearSearch = () => {
    setSearchQuery("");
    loadTrending();
  };

  return (
    <div className="space-y-16 animate-fade-in-up">
      {/* Semantic Search Hero */}
      <section className="text-center space-y-8 pt-8">
        <div className="max-w-3xl mx-auto space-y-4">
          <h1 className="text-4xl md:text-6xl font-extrabold tracking-tight">
            Discover Code by <span className="text-transparent bg-clip-text bg-gradient-to-r from-blue-500 to-indigo-500">Meaning</span>
          </h1>
          <p className="text-lg text-gray-600 dark:text-gray-400">
            Stop guessing keywords. Describe what you want to build, and RepoSense&apos;s AI will find the perfect open-source project for you.
          </p>
        </div>
        
        <form onSubmit={handleSearch} className="max-w-2xl mx-auto relative group">
          <div className="absolute inset-y-0 left-0 pl-4 flex items-center pointer-events-none transition-transform group-hover:scale-110">
            <SearchIcon />
          </div>
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="block w-full pl-12 pr-28 py-4 rounded-2xl border-0 shadow-lg text-gray-900 bg-white dark:bg-gray-800 dark:text-white ring-1 ring-inset ring-gray-200 dark:ring-gray-700 focus:ring-2 focus:ring-inset focus:ring-blue-500 transition-all duration-300 transform group-hover:-translate-y-1"
            placeholder="Describe the repository you are looking for..."
          />
          <button 
            type="submit"
            disabled={isLoading || !searchQuery.trim()}
            className="absolute inset-y-2 right-2 px-6 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl font-medium shadow-md transition-colors active:scale-95 disabled:opacity-50"
          >
            {isLoading ? "..." : "Search"}
          </button>
        </form>

        {/* Categories */}
        <div className="flex flex-wrap justify-center gap-3 pt-4">
          {categories.map((cat) => (
            <button
              type="button"
              key={cat} 
              onClick={() => handleCategoryClick(cat)}
              className={`px-4 py-2 rounded-full text-sm font-medium shadow-sm border transition-all hover:-translate-y-0.5 cursor-pointer ${
                activeQuery === cat
                  ? 'bg-blue-600 text-white border-blue-600'
                  : 'bg-white dark:bg-gray-800 text-gray-700 dark:text-gray-300 border-gray-200 dark:border-gray-700 hover:border-blue-500 dark:hover:border-blue-400 hover:text-blue-600 dark:hover:text-blue-400'
              }`}
            >
              {cat}
            </button>
          ))}
        </div>
      </section>

      {/* Error State */}
      {error && (
        <div className="p-4 rounded-2xl bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 text-sm font-medium">
          {error}
        </div>
      )}

      {/* Repository Feed */}
      <section className="space-y-6">
        <div className="flex items-center justify-between gap-4">
          <h2 className="text-2xl font-bold">
            {hasSearched ? `Search Results for "${activeQuery}"` : "Recommended Repositories"}
          </h2>
          <div className="flex items-center gap-4">
            {hasSearched && (
              <button
                type="button"
                onClick={handleClearSearch}
                className="text-sm font-semibold text-blue-600 dark:text-blue-400 hover:underline"
              >
                Back to Trending
              </button>
            )}
            {isLoading && <div className="text-blue-500 animate-pulse font-medium">AI is thinking...</div>}
          </div>
        </div>
        
        <div className="space-y-4 min-h-[400px]">
          {repositories.length > 0 ? (
            repositories.map((repo) => (
              <Link to={`/repo/${repo.id}`} state={{ repo }} key={repo.id} className="block group">
                <div className="p-6 bg-white dark:bg-gray-900 rounded-2xl shadow-sm border border-gray-200 dark:border-gray-800 group-hover:shadow-lg transition-all duration-300 flex flex-col md:flex-row gap-6">
                  <div className="flex-1 space-y-3">
                    <div className="flex items-center justify-between">
                      <div>
                        <h3 className="text-xl font-bold group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors">
                          {repo.full_name || repo.name}
                        </h3>
                      </div>
                      <div className="flex items-center space-x-1 text-sm font-medium text-gray-600 dark:text-gray-400 shrink-0">
                        <StarIcon />
                        <span>{Number(repo.stars ?? 0).toLocaleString()}</span>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {repo.category && (
                        <div className="inline-block px-3 py-1 text-xs font-semibold text-indigo-800 bg-indigo-100 dark:bg-indigo-900/30 dark:text-indigo-300 rounded-full">
                          {repo.category}
                        </div>
                      )}
                      {repo.match_score !== undefined && repo.match_score !== null && (
                        <div className="inline-block px-3 py-1 text-xs font-semibold text-green-800 bg-green-100 dark:bg-green-900/30 dark:text-green-300 rounded-full">
                          {Math.round(repo.match_score * 100)}% Match
                        </div>
                      )}
                    </div>
                    <p className="text-gray-600 dark:text-gray-300 mt-2 leading-relaxed">
                      {repo.description || "No description provided."}
                    </p>
                  </div>
                </div>
              </Link>
            ))
          ) : !isLoading && (
            <div className="flex flex-col items-center justify-center py-20 text-gray-500 dark:text-gray-400">
              <p className="text-lg">No repositories found.</p>
              <p className="text-sm">Try a different natural language query or check backend connectivity.</p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
