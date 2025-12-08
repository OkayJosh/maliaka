import React, { useEffect, useRef, useState } from "react";
import { apiFetch } from "../api";

type SearchResult = {
  id: string;
  url: string;
  title: string;
  snippet: string;
  score: number;
  language: string;
  indexed_at: string;
};

const SEARCH_TIPS = [
  'Use quotes to force an exact match: "climate pledge"',
  "Filter by domain with site:example.com",
  "Add language keywords such as french or german",
  "Boost recency with words like latest or 2024",
];

const formatIndexedDate = (value: string) => {
  if (!value) return "Unknown index date";
  try {
    return new Intl.DateTimeFormat("en", {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(value));
  } catch {
    return value;
  }
};

const getDomain = (url: string) => {
  try {
    const hostname = new URL(url).hostname;
    return hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
};

export const SearchPage: React.FC = () => {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastQuery, setLastQuery] = useState("");
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [suggestionLoading, setSuggestionLoading] = useState(false);
  const [isInputFocused, setIsInputFocused] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const performSearch = async (
    event?: React.FormEvent<HTMLFormElement>,
    overrideQuery?: string,
  ) => {
    event?.preventDefault();
    const trimmedQuery = (overrideQuery ?? q).trim();
    if (!trimmedQuery) return;

    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ q: trimmedQuery });
      type SearchResponse = {
        results: SearchResult[];
        query: string;
        page: number;
        page_size: number;
      };
      const data = await apiFetch<SearchResponse>(
        `/search/?${params.toString()}`,
      );
      const updatedResults = data?.results || [];
      setResults(updatedResults);
      setLastQuery(trimmedQuery);
      setQ(trimmedQuery);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleSuggestionClick = (value: string) => {
    inputRef.current?.blur();
    setIsInputFocused(false);
    performSearch(undefined, value);
  };

  useEffect(() => {
    if (!isInputFocused || !q.trim()) {
      setSuggestions([]);
      setSuggestionLoading(false);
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
        setSuggestions(data.suggestions || []);
      } catch (err: any) {
        if (err?.name === "AbortError") {
          return;
        }
        setSuggestions([]);
      } finally {
        setSuggestionLoading(false);
      }
    }, 200);

    return () => {
      controller.abort();
      clearTimeout(timeoutId);
    };
  }, [q, isInputFocused]);

  const showSuggestions =
    isInputFocused &&
    !!q.trim() &&
    (suggestionLoading || suggestions.length > 0);

  const clearQuery = () => {
    setQ("");
    setSuggestions([]);
    setResults([]);
    setLastQuery("");
    setError(null);
    setIsInputFocused(false);
  };

  return (
    <section className="landing-shell">
      <div className="landing-hero">
        <div className="atlas-logo">
          <span className="logo-text">MALIAKA</span>
          <span className="logo-beta">beta</span>
        </div>
        <form className="typeahead" onSubmit={(e) => performSearch(e)}>
          <div className="typeahead-field">
            <input
              ref={inputRef}
              className="typeahead-input"
              placeholder='Try "bayern munich"'
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onFocus={() => setIsInputFocused(true)}
              onBlur={() => setIsInputFocused(false)}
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
            <button
              className="typeahead-button"
              type="button"
              onClick={() => performSearch()}
              disabled={loading || !q.trim()}
              aria-label="Search Malaika"
            >
              <span aria-hidden="true">🔍</span>
            </button>
          </div>
          {showSuggestions && (
            <ul className="suggestion-list floating">
              {suggestionLoading && suggestions.length === 0 ? (
                <li className="suggestion-item">
                  <span>Finding suggestions…</span>
                </li>
              ) : (
                suggestions.map((suggestion, index) => (
                  <li
                    key={`${suggestion}-${index}`}
                    className={`suggestion-item ${
                      index === 0 ? "highlighted" : ""
                    }`}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => handleSuggestionClick(suggestion)}
                  >
                    <span>{suggestion}</span>
                  </li>
                ))
              )}
            </ul>
          )}
        </form>
      </div>
      {error && <p className="error-text">{error}</p>}
      {loading && <p className="search-loading">Fetching fresh results…</p>}
      {!loading && lastQuery && (
        <p className="results-summary">
          {results.length
            ? `Top ${results.length} documents for “${lastQuery}”.`
            : `No indexed documents matched “${lastQuery}” yet.`}
        </p>
      )}
      {results.length > 0 && (
        <div className="results-grid landing-results">
          {results.map((result) => (
            <article key={result.id} className="result-card">
              <div className="result-domain">{getDomain(result.url)}</div>
              <a href={result.url} target="_blank" rel="noreferrer">
                {result.title || result.url}
              </a>
              <p className="result-snippet">{result.snippet}</p>
              <div className="result-meta">
                <span className="meta-pill">
                  Score: {result.score?.toFixed(2) ?? "—"}
                </span>
                <span className="meta-pill">
                  {result.language?.toUpperCase() || "Language N/A"}
                </span>
                <span className="meta-pill">
                  Indexed {formatIndexedDate(result.indexed_at)}
                </span>
              </div>
            </article>
          ))}
        </div>
      )}
      {!loading && lastQuery && results.length === 0 && (
        <div className="empty-state">
          <strong>Need a boost?</strong>
          <p>
            Expand your query or re-crawl a URL to nudge fresh content into the
            index faster.
          </p>
          <ul className="tips-list">
            {SEARCH_TIPS.map((tip) => (
              <li key={tip}>{tip}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
};
