import React, { useEffect, useId, useRef, useState } from "react";
import { apiFetch } from "../api";

type SearchResult = {
  id?: string;
  url: string;
  title: string;
  snippet: string;
  score: number;
  language: string;
  indexed_at: string;
};

type SearchResponse = {
  results: SearchResult[];
  query: string;
  page: number;
  page_size: number;
  total_results?: number;
  timing_ms?: { total?: number };
};

const RECENT_STORAGE_KEY = "malaika.recent_queries.v1";

const DEFAULT_CHIPS = ['site:ipcc.ch', '"net zero"', "language:en"];

const SEARCH_TIPS = [
  {
    code: '"climate pledge"',
    description: "Wrap phrases in quotes for exact lexical matches.",
  },
  {
    code: "site:example.com",
    description: "Scope results to a single crawled domain.",
  },
  {
    code: "language:en",
    description: "Add language keywords such as french or german.",
  },
  {
    code: "latest 2026",
    description: "Combine topic terms with recency markers.",
  },
];

const formatIndexedDate = (value: string) => {
  if (!value) return "Unknown date";
  try {
    return new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    }).format(new Date(value));
  } catch {
    return value;
  }
};

const parseUrlParts = (rawUrl: string) => {
  try {
    const parsed = new URL(rawUrl);
    const domain = parsed.hostname.replace(/^www\./, "");
    const path = `${parsed.pathname}${parsed.search}`.replace(/^\/+/, "");
    return { domain, path };
  } catch {
    return { domain: rawUrl, path: "" };
  }
};

const loadRecentQueries = (): string[] => {
  try {
    const raw = window.localStorage.getItem(RECENT_STORAGE_KEY);
    if (!raw) return DEFAULT_CHIPS;
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed) && parsed.length > 0) {
      return parsed.filter((item): item is string => typeof item === "string").slice(0, 4);
    }
    return DEFAULT_CHIPS;
  } catch {
    return DEFAULT_CHIPS;
  }
};

const SearchIcon: React.FC<{ className?: string }> = ({ className }) => (
  <svg
    className={className}
    viewBox="0 0 20 20"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.75"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <circle cx="9" cy="9" r="6" />
    <path d="m14.2 14.2 3.3 3.3" />
  </svg>
);

const AlertIcon: React.FC<{ className?: string }> = ({ className }) => (
  <svg
    className={className}
    viewBox="0 0 20 20"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.65"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <circle cx="10" cy="10" r="7.5" />
    <path d="M10 6.5v4.2" />
    <circle cx="10" cy="13.6" r="0.6" fill="currentColor" />
  </svg>
);

export const SearchPage: React.FC = () => {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [totalResults, setTotalResults] = useState<number | null>(null);
  const [timingMs, setTimingMs] = useState<number | null>(null);
  const [rawResponse, setRawResponse] = useState<SearchResponse | null>(null);
  const [viewMode, setViewMode] = useState<"cards" | "json">("cards");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastQuery, setLastQuery] = useState("");
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [suggestionLoading, setSuggestionLoading] = useState(false);
  const [isInputFocused, setIsInputFocused] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [recentQueries, setRecentQueries] = useState<string[]>(loadRecentQueries);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listboxId = useId();

  // Global "/" shortcut to focus the search input
  useEffect(() => {
    const handleGlobalKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }
      const target = event.target as HTMLElement | null;
      const isEditable =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.isContentEditable;
      if (isEditable) return;
      event.preventDefault();
      inputRef.current?.focus();
    };
    window.addEventListener("keydown", handleGlobalKeyDown);
    return () => window.removeEventListener("keydown", handleGlobalKeyDown);
  }, []);

  const persistRecentQuery = (query: string) => {
    setRecentQueries((prev) => {
      const next = [query, ...prev.filter((item) => item !== query)].slice(0, 4);
      try {
        window.localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage errors in private contexts
      }
      return next;
    });
  };

  const performSearch = async (
    event?: React.FormEvent<HTMLFormElement>,
    overrideQuery?: string,
  ) => {
    event?.preventDefault();
    const trimmedQuery = (overrideQuery ?? q).trim();
    if (!trimmedQuery) return;

    setIsInputFocused(false);
    setActiveIndex(-1);
    setLoading(true);
    setError(null);
    const startedAt = performance.now();

    try {
      const params = new URLSearchParams({ q: trimmedQuery });
      const data = await apiFetch<SearchResponse>(
        `/search/?${params.toString()}`,
      );
      const updatedResults = data?.results || [];
      const elapsed = Math.max(1, Math.round(performance.now() - startedAt));
      setResults(updatedResults);
      setTotalResults(
        typeof data?.total_results === "number"
          ? data.total_results
          : updatedResults.length,
      );
      setTimingMs(
        typeof data?.timing_ms?.total === "number"
          ? data.timing_ms.total
          : elapsed,
      );
      setRawResponse(data);
      setLastQuery(trimmedQuery);
      setQ(trimmedQuery);
      persistRecentQuery(trimmedQuery);
    } catch (err: any) {
      setError(err?.message || "Unable to complete search request.");
      setLastQuery(trimmedQuery);
    } finally {
      setLoading(false);
    }
  };

  const handleSuggestionClick = (value: string) => {
    inputRef.current?.blur();
    setIsInputFocused(false);
    setActiveIndex(-1);
    performSearch(undefined, value);
  };

  useEffect(() => {
    if (!isInputFocused || !q.trim()) {
      setSuggestions([]);
      setSuggestionLoading(false);
      setActiveIndex(-1);
      return;
    }

    const controller = new AbortController();
    const timeoutId = setTimeout(async () => {
      setSuggestionLoading(true);
      try {
        const params = new URLSearchParams({ q: q.trim() });
        const data = await apiFetch<{ suggestions: string[] }>(
          `/suggestions/?${params.toString()}`,
          { signal: controller.signal },
        );
        const list = data?.suggestions || [];
        setSuggestions(list);
        setActiveIndex(list.length > 0 ? 0 : -1);
      } catch (err: any) {
        if (err?.name === "AbortError") {
          return;
        }
        setSuggestions([]);
        setActiveIndex(-1);
      } finally {
        setSuggestionLoading(false);
      }
    }, 180);

    return () => {
      controller.abort();
      clearTimeout(timeoutId);
    };
  }, [q, isInputFocused]);

  const showSuggestions =
    isInputFocused &&
    !!q.trim() &&
    (suggestionLoading || suggestions.length > 0);

  const handleInputKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      setIsInputFocused(false);
      setActiveIndex(-1);
      return;
    }
    if (!showSuggestions || suggestions.length === 0) return;

    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((prev) => (prev + 1) % suggestions.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((prev) =>
        prev <= 0 ? suggestions.length - 1 : prev - 1,
      );
    } else if (event.key === "Enter" && activeIndex >= 0 && suggestions[activeIndex]) {
      event.preventDefault();
      handleSuggestionClick(suggestions[activeIndex]);
    }
  };

  const clearQuery = () => {
    setQ("");
    setSuggestions([]);
    setResults([]);
    setTotalResults(null);
    setTimingMs(null);
    setRawResponse(null);
    setLastQuery("");
    setError(null);
    setActiveIndex(-1);
    inputRef.current?.focus();
  };

  const renderSuggestionText = (suggestion: string) => {
    const trimmed = q.trim();
    if (
      trimmed &&
      suggestion.toLowerCase().startsWith(trimmed.toLowerCase())
    ) {
      const prefix = suggestion.slice(0, trimmed.length);
      const rest = suggestion.slice(trimmed.length);
      return (
        <span className="suggestion-item__text">
          <span className="suggestion-item__match">{prefix}</span>
          {rest}
        </span>
      );
    }
    return <span className="suggestion-item__text">{suggestion}</span>;
  };

  const hasActiveResultsView = Boolean(lastQuery || loading || error);
  const displayCount = totalResults ?? results.length;

  return (
    <section className="search-view" aria-label="Search index">
      <div className="section-strip">
        <div className="section-strip__index">
          <span className="section-strip__tick" aria-hidden="true" />
          <span>[ 01 / 02 ] · SEARCH</span>
        </div>
        <div className="section-strip__status">
          <span className="live-dot" aria-hidden="true" />
          <span className="status-label-full">BM25 · LIVE</span>
          <span className="status-label-short">LIVE</span>
        </div>
      </div>

      <div
        className={`search-stage ${
          hasActiveResultsView ? "search-stage--compact" : ""
        }`}
      >
        {!hasActiveResultsView && (
          <div className="search-hero-copy">
            <h1 className="search-hero-title">Search the index you own.</h1>
            <p className="search-hero-subtitle">
              Fast, deterministic retrieval across your crawled domains with
              full provenance and freshness metadata.
            </p>
          </div>
        )}

        <form className="typeahead" onSubmit={(e) => performSearch(e)}>
          <div className="typeahead-field">
            <div className="typeahead-input-row">
              <SearchIcon className="typeahead-icon" />
              <input
                ref={inputRef}
                className="typeahead-input"
                type="text"
                role="combobox"
                aria-autocomplete="list"
                aria-expanded={showSuggestions}
                aria-controls={showSuggestions ? listboxId : undefined}
                aria-activedescendant={
                  showSuggestions && activeIndex >= 0
                    ? `${listboxId}-opt-${activeIndex}`
                    : undefined
                }
                placeholder='Search indexed pages, domains, or "exact phrases"...'
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onFocus={() => setIsInputFocused(true)}
                onBlur={() => setIsInputFocused(false)}
                onKeyDown={handleInputKeyDown}
                aria-label="Search query"
              />
              {q && (
                <button
                  type="button"
                  className="typeahead-clear"
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={clearQuery}
                  aria-label="Clear search"
                >
                  ×
                </button>
              )}
              {showSuggestions ? (
                <kbd className="kbd-hint" aria-hidden="true">
                  ↑↓ · ↵
                </kbd>
              ) : (
                !q && (
                  <kbd className="kbd-hint" aria-hidden="true">
                    /
                  </kbd>
                )
              )}
            </div>

            <button
              className="btn btn-primary btn-search"
              type="submit"
              disabled={loading || !q.trim()}
            >
              {loading ? "Searching…" : "Search"}
            </button>
          </div>

          {showSuggestions && (
            <ul
              id={listboxId}
              role="listbox"
              className="suggestion-list"
              aria-label="Query suggestions"
            >
              {suggestionLoading && suggestions.length === 0 ? (
                <li className="suggestion-item suggestion-item--loading">
                  <span>Finding suggestions…</span>
                </li>
              ) : (
                suggestions.map((suggestion, index) => (
                  <li
                    key={`${suggestion}-${index}`}
                    id={`${listboxId}-opt-${index}`}
                    role="option"
                    aria-selected={index === activeIndex}
                    className={`suggestion-item ${
                      index === activeIndex ? "highlighted" : ""
                    }`}
                    onMouseEnter={() => setActiveIndex(index)}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => handleSuggestionClick(suggestion)}
                  >
                    <span className="suggestion-item__left">
                      <SearchIcon className="suggestion-item__icon" />
                      {renderSuggestionText(suggestion)}
                    </span>
                    <span className="suggestion-item__tag">
                      {suggestion.includes(".") || suggestion.includes(":")
                        ? "domain"
                        : "suggestion"}
                    </span>
                  </li>
                ))
              )}
            </ul>
          )}
        </form>

        {!hasActiveResultsView && (
          <div className="recent-queries" aria-label="Quick queries">
            <span className="recent-queries__label">recent:</span>
            {recentQueries.map((chip) => (
              <button
                key={chip}
                type="button"
                className="recent-chip"
                onClick={() => {
                  setQ(chip);
                  performSearch(undefined, chip);
                }}
              >
                {chip}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="results-container">
        {error && (
          <div className="inline-banner inline-banner--error" role="alert">
            <AlertIcon className="inline-banner__icon" />
            <span>{error}</span>
          </div>
        )}

        {loading && (
          <div className="loading-bar" aria-live="polite">
            <span className="spinner" aria-hidden="true" />
            <span>Querying Elasticsearch index…</span>
          </div>
        )}

        {!loading && lastQuery && !error && (
          <div className="results-toolbar" aria-live="polite">
            <p className="results-summary">
              <strong>
                {displayCount} {displayCount === 1 ? "result" : "results"}
              </strong>
              {timingMs !== null ? ` · ${timingMs}ms` : ""}
              <span className="results-summary__query">
                {` · query "${lastQuery}"`}
              </span>
            </p>
            {results.length > 0 && (
              <div className="view-toggle" role="group" aria-label="Result view">
                <button
                  type="button"
                  className={`view-toggle__btn ${
                    viewMode === "cards" ? "active" : ""
                  }`}
                  onClick={() => setViewMode("cards")}
                >
                  Cards
                </button>
                <button
                  type="button"
                  className={`view-toggle__btn ${
                    viewMode === "json" ? "active" : ""
                  }`}
                  onClick={() => setViewMode("json")}
                >
                  JSON
                </button>
              </div>
            )}
          </div>
        )}

        {!loading && !error && results.length > 0 && viewMode === "cards" && (
          <div className="results-list">
            {results.map((result, index) => {
              const { domain, path } = parseUrlParts(result.url);
              return (
                <article
                  key={result.id || `${result.url}-${index}`}
                  className="result-row"
                >
                  <div className="result-url-line">
                    <span className="result-domain">{domain}</span>
                    {path && (
                      <>
                        <span className="result-path-sep" aria-hidden="true">
                          /
                        </span>
                        <span className="result-path">{path}</span>
                      </>
                    )}
                  </div>

                  <a
                    className="result-title"
                    href={result.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {result.title || result.url}
                  </a>

                  <p className="result-snippet">{result.snippet}</p>

                  <div className="result-meta">
                    <span className="meta-tag meta-tag--score">
                      score{" "}
                      {typeof result.score === "number"
                        ? result.score.toFixed(2)
                        : "—"}
                    </span>
                    <span className="meta-tag">
                      {result.language?.toUpperCase() || "N/A"}
                    </span>
                    <span className="meta-tag">
                      {formatIndexedDate(result.indexed_at)}
                    </span>
                  </div>
                </article>
              );
            })}
          </div>
        )}

        {!loading && !error && results.length > 0 && viewMode === "json" && (
          <pre className="json-preview">
            {JSON.stringify(rawResponse, null, 2)}
          </pre>
        )}

        {!loading && !error && lastQuery && results.length === 0 && (
          <div className="empty-state">
            <h2 className="empty-state__title">
              No indexed documents matched “{lastQuery}”
            </h2>
            <p className="empty-state__copy">
              Try broadening your query or queue a fresh crawl from Recrawl Ops
              to pull the latest pages into your index.
            </p>
            <ul className="tips-list">
              {SEARCH_TIPS.map((tip) => (
                <li key={tip.code}>
                  <button
                    type="button"
                    className="tip-code"
                    onClick={() => {
                      setQ(tip.code);
                      performSearch(undefined, tip.code);
                    }}
                  >
                    {tip.code}
                  </button>
                  <span>{tip.description}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
};
