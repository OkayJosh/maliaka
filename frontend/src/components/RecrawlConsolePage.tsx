import React, { useEffect, useMemo, useState } from "react";
import { apiFetch } from "../api";
import { JobStatusPage, Job, formatUtcTimestamp } from "./JobStatusPage";

type CrawlJob = {
  id: string;
  url: string;
  depth: number;
  status: string;
  last_discovered_at: string;
  last_crawled_at: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
};

const formatShortTime = (value: string | null) => {
  if (!value) return "—";
  try {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    const hh = String(date.getUTCHours()).padStart(2, "0");
    const mm = String(date.getUTCMinutes()).padStart(2, "0");
    const ss = String(date.getUTCSeconds()).padStart(2, "0");
    return `${hh}:${mm}:${ss}`;
  } catch {
    return value;
  }
};

const extractDomain = (rawUrl: string) => {
  try {
    return new URL(rawUrl).hostname.replace(/^www\./, "");
  } catch {
    return rawUrl;
  }
};

const stripProtocol = (rawUrl: string) => rawUrl.replace(/^https?:\/\//i, "");

const shortId = (id: string) =>
  id.length > 14 ? `${id.slice(0, 12)}…` : id;

const LinkIcon: React.FC = () => (
  <svg
    className="ops-input-icon"
    viewBox="0 0 20 20"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.65"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M8.5 11.5 11.5 8.5" />
    <path d="M10.8 13.8 9 15.6a3.2 3.2 0 0 1-4.6-4.6l1.8-1.8" />
    <path d="M9.2 6.2 11 4.4a3.2 3.2 0 1 1 4.6 4.6l-1.8 1.8" />
  </svg>
);

const GlobeIcon: React.FC = () => (
  <svg
    className="ops-input-icon"
    viewBox="0 0 20 20"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.65"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <circle cx="10" cy="10" r="7.5" />
    <path d="M2.8 10h14.4" />
    <path d="M10 2.5a11.5 11.5 0 0 1 0 15" />
    <path d="M10 2.5a11.5 11.5 0 0 0 0 15" />
  </svg>
);

const RefreshIcon: React.FC = () => (
  <svg
    width="13"
    height="13"
    viewBox="0 0 20 20"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.75"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M16.5 10a6.5 6.5 0 1 1-1.9-4.6L16.5 7.3" />
    <path d="M16.5 3.8v3.5H13" />
  </svg>
);

const FilterIcon: React.FC = () => (
  <svg
    width="13"
    height="13"
    viewBox="0 0 20 20"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.7"
    strokeLinecap="round"
    strokeLinejoin="round"
    style={{ color: "var(--ink-40)", flexShrink: 0 }}
    aria-hidden="true"
  >
    <path d="M3.5 5.5h13" />
    <path d="M6 10h8" />
    <path d="M8.5 14.5h3" />
  </svg>
);

const AlertCircleIcon: React.FC = () => (
  <svg
    width="15"
    height="15"
    viewBox="0 0 20 20"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.75"
    strokeLinecap="round"
    strokeLinejoin="round"
    style={{ flexShrink: 0, marginTop: 1 }}
    aria-hidden="true"
  >
    <circle cx="10" cy="10" r="7.5" />
    <path d="M10 6.5v4.2" />
    <circle cx="10" cy="13.8" r="0.6" fill="currentColor" />
  </svg>
);

const CrawlJobDetail: React.FC<{ job: CrawlJob | null }> = ({ job }) => {
  if (!job) {
    return (
      <div className="detail-section">
        <p className="muted-text">Select a frontier URL to inspect audit details.</p>
      </div>
    );
  }

  return (
    <div className="detail-section">
      <div className="detail-header">
        <span className="detail-header__label">CRAWL JOB DETAIL</span>
        <span className="detail-header__domain">{extractDomain(job.url)}</span>
      </div>

      {job.error_message && (
        <div className="detail-error-strip" role="alert">
          <AlertCircleIcon />
          <span>{job.error_message}</span>
        </div>
      )}

      <div className="detail-card">
        <div className="detail-grid">
          <div>
            <span className="detail-label">depth</span>
            <span className="detail-value">{job.depth}</span>
          </div>
          <div>
            <span className="detail-label">status</span>
            <span className={`detail-value status-text--${job.status}`}>
              {job.status}
            </span>
          </div>
          <div>
            <span className="detail-label">last_discovered_at</span>
            <span className="detail-value">
              {formatUtcTimestamp(job.last_discovered_at)}
            </span>
          </div>
          <div>
            <span className="detail-label">last_crawled_at</span>
            <span className="detail-value">
              {formatUtcTimestamp(job.last_crawled_at)}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};

export const RecrawlConsolePage: React.FC = () => {
  const [recrawlUrl, setRecrawlUrl] = useState("");
  const [crawlUrl, setCrawlUrl] = useState("");
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [crawlMessage, setCrawlMessage] = useState<string | null>(null);
  const [crawlError, setCrawlError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [selectedCrawlId, setSelectedCrawlId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [crawlLoading, setCrawlLoading] = useState(false);
  const [recrawlJobs, setRecrawlJobs] = useState<Job[]>([]);
  const [crawlJobs, setCrawlJobs] = useState<CrawlJob[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [domainFilter, setDomainFilter] = useState("");
  const [maxDepthFilter, setMaxDepthFilter] = useState<boolean>(true);

  const selectedRecrawlJob = useMemo(
    () => recrawlJobs.find((job) => job.id === jobId) || null,
    [recrawlJobs, jobId],
  );

  const filteredCrawlJobs = useMemo(() => {
    const query = domainFilter.trim().toLowerCase();
    return crawlJobs.filter((job) => {
      if (maxDepthFilter && job.depth > 3) return false;
      if (!query) return true;
      return job.url.toLowerCase().includes(query);
    });
  }, [crawlJobs, domainFilter, maxDepthFilter]);

  const selectedCrawlJob = useMemo(
    () =>
      filteredCrawlJobs.find((job) => job.id === selectedCrawlId) ||
      filteredCrawlJobs[0] ||
      null,
    [filteredCrawlJobs, selectedCrawlId],
  );

  const loadJobTables = async () => {
    setHistoryLoading(true);
    try {
      const [recrawlResponse, crawlResponse] = await Promise.all([
        apiFetch<{ results: Job[] }>("/recrawl-jobs/?limit=25"),
        apiFetch<{ results: CrawlJob[] }>("/crawl-jobs/?limit=25"),
      ]);

      const nextRecrawls = recrawlResponse?.results || [];
      setRecrawlJobs(nextRecrawls);
      if (!jobId && nextRecrawls[0]) {
        setJobId(nextRecrawls[0].id);
      }

      const nextCrawls = crawlResponse?.results || [];
      setCrawlJobs(nextCrawls);
      if (!selectedCrawlId && nextCrawls[0]) {
        setSelectedCrawlId(nextCrawls[0].id);
      }
    } catch (err: any) {
      setError(err?.message || "Unable to refresh job queues.");
    } finally {
      setHistoryLoading(false);
    }
  };

  useEffect(() => {
    loadJobTables();
  }, []);

  const submitRecrawl = async (urlToQueue: string, isRetry = false) => {
    const trimmedUrl = urlToQueue.trim();
    if (!trimmedUrl) return;

    setStatusMessage(null);
    setError(null);
    if (isRetry) {
      setRetrying(true);
    } else {
      setLoading(true);
    }

    try {
      const data = await apiFetch<{ id?: string; job_id?: string }>(
        "/recrawl-requests/",
        {
          method: "POST",
          body: JSON.stringify({ url: trimmedUrl }),
        },
      );
      const nextId = data.id || data.job_id || null;
      if (nextId) {
        setJobId(nextId);
      }
      setStatusMessage(
        isRetry
          ? `Retry queued for ${trimmedUrl}.`
          : "Re-crawl queued. Track lifecycle below.",
      );
      if (!isRetry) {
        setRecrawlUrl("");
      }
      await loadJobTables();
    } catch (err: any) {
      setError(err?.message || "Failed to queue recrawl request.");
    } finally {
      setLoading(false);
      setRetrying(false);
    }
  };

  const requestRecrawl = async (event: React.FormEvent) => {
    event.preventDefault();
    await submitRecrawl(recrawlUrl, false);
  };

  const requestCrawl = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmedUrl = crawlUrl.trim();
    if (!trimmedUrl) return;

    setCrawlMessage(null);
    setCrawlError(null);
    setCrawlLoading(true);
    try {
      const job = await apiFetch<CrawlJob>("/crawl-requests/", {
        method: "POST",
        body: JSON.stringify({ url: trimmedUrl }),
      });
      setCrawlMessage("Seed added to frontier queue.");
      setCrawlUrl("");
      if (job?.id) {
        setSelectedCrawlId(job.id);
      }
      await loadJobTables();
    } catch (err: any) {
      setCrawlError(err?.message || "Failed to queue crawl seed.");
    } finally {
      setCrawlLoading(false);
    }
  };

  return (
    <section className="ops-view" aria-label="Recrawl control plane">
      <div className="section-strip">
        <div className="section-strip__index">
          <span className="section-strip__tick" aria-hidden="true" />
          <span>[ 02 / 02 ] · RECRAWL OPS</span>
        </div>
        <div className="section-strip__status">
          <span className="live-dot" aria-hidden="true" />
          <span className="status-label-full">FRONTIER · ACTIVE</span>
          <span className="status-label-short">ACTIVE</span>
        </div>
      </div>

      <div className="ops-header">
        <h1 className="ops-header__title">Recrawl control plane</h1>
      </div>

      <div className="ops-grid ops-grid--controls">
        <div className="ops-cell">
          <p className="ops-eyebrow">ON-DEMAND REFRESH</p>
          <h2 className="ops-panel-title">Request Recrawl</h2>
          <form className="ops-form" onSubmit={requestRecrawl}>
            <div className="ops-input-wrap">
              <LinkIcon />
              <input
                className="ops-input"
                type="url"
                placeholder="https://docs.python.org/3/library/asyncio.html"
                value={recrawlUrl}
                onChange={(e) => setRecrawlUrl(e.target.value)}
                aria-label="URL to recrawl"
              />
            </div>
            <button
              className="btn btn-primary"
              type="submit"
              disabled={!recrawlUrl.trim() || loading}
            >
              {loading ? "Queueing…" : "Request re-crawl"}
            </button>
          </form>
          {statusMessage && (
            <p
              className="ops-form-feedback ops-form-feedback--ok"
              aria-live="polite"
            >
              {statusMessage}
            </p>
          )}
          {error && (
            <p className="ops-form-feedback ops-form-feedback--err" role="alert">
              {error}
            </p>
          )}
          <div className="ops-sla-note">avg queue &lt; 2m · expires 24h</div>
        </div>

        <div className="ops-cell">
          <p className="ops-eyebrow">FRONTIER INGESTION</p>
          <h2 className="ops-panel-title">Queue Seed Crawl</h2>
          <form className="ops-form" onSubmit={requestCrawl}>
            <div className="ops-input-wrap">
              <GlobeIcon />
              <input
                className="ops-input"
                type="url"
                placeholder="https://kubernetes.io/docs/concepts/"
                value={crawlUrl}
                onChange={(e) => setCrawlUrl(e.target.value)}
                aria-label="Seed URL to crawl"
              />
            </div>
            <button
              className="btn btn-dark"
              type="submit"
              disabled={!crawlUrl.trim() || crawlLoading}
            >
              {crawlLoading ? "Adding…" : "Queue crawl"}
            </button>
          </form>
          {crawlMessage && (
            <p
              className="ops-form-feedback ops-form-feedback--ok"
              aria-live="polite"
            >
              {crawlMessage}
            </p>
          )}
          {crawlError && (
            <p className="ops-form-feedback ops-form-feedback--err" role="alert">
              {crawlError}
            </p>
          )}
          <div className="ops-sla-note">auto-deduped · domain-capped</div>
        </div>
      </div>

      <div className="ops-grid ops-grid--inspection">
        <aside className="ops-cell" aria-label="Recrawl jobs">
          <div className="queue-header">
            <div className="queue-header__title-group">
              <h3 className="queue-header__title">Recrawl Jobs</h3>
              <span className="count-badge">{recrawlJobs.length}</span>
            </div>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={loadJobTables}
              disabled={historyLoading}
            >
              <RefreshIcon />
              <span>{historyLoading ? "Refreshing" : "Refresh"}</span>
            </button>
          </div>

          <div className="job-list">
            {recrawlJobs.map((job) => (
              <button
                key={job.id}
                type="button"
                className={`job-row ${jobId === job.id ? "active" : ""}`}
                onClick={() => setJobId(job.id)}
              >
                <div className="job-row__main">
                  <span
                    className={`status-dot status-dot--${job.status}`}
                    aria-hidden="true"
                  />
                  <div className="job-row__content">
                    <div className="job-row__url" title={job.url}>
                      {job.url}
                    </div>
                    <div className="job-row__sub">
                      <span className={`status-text--${job.status}`}>
                        {job.status}
                      </span>
                      <span aria-hidden="true">·</span>
                      <span>{shortId(job.id)}</span>
                    </div>
                  </div>
                </div>
                <span className="job-row__time">
                  {formatShortTime(job.created_at)}
                </span>
              </button>
            ))}
            {!recrawlJobs.length && (
              <div className="job-empty">No recrawl jobs queued yet.</div>
            )}
          </div>

          {jobId && (
            <JobStatusPage
              jobId={jobId}
              initialJob={selectedRecrawlJob}
              onRetry={(url) => submitRecrawl(url, true)}
              retrying={retrying}
            />
          )}
        </aside>

        <aside className="ops-cell" aria-label="Crawl frontier queue">
          <div className="queue-header">
            <div className="queue-header__title-group">
              <h3 className="queue-header__title">Crawl Frontier Queue</h3>
              <span className="count-badge">{filteredCrawlJobs.length}</span>
            </div>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={loadJobTables}
              disabled={historyLoading}
            >
              <RefreshIcon />
              <span>{historyLoading ? "Refreshing" : "Refresh"}</span>
            </button>
          </div>

          <div className="queue-filters">
            <div className="filter-input-wrap">
              <FilterIcon />
              <input
                className="filter-input"
                type="text"
                placeholder="Filter domain..."
                value={domainFilter}
                onChange={(e) => setDomainFilter(e.target.value)}
                aria-label="Filter crawl frontier by domain"
              />
            </div>
            <button
              type="button"
              className={`filter-chip ${maxDepthFilter ? "active" : ""}`}
              aria-pressed={maxDepthFilter}
              onClick={() => setMaxDepthFilter((prev) => !prev)}
            >
              depth &lt;= 3
            </button>
          </div>

          <div className="job-list">
            {filteredCrawlJobs.map((job) => (
              <button
                key={job.id}
                type="button"
                className={`job-row ${
                  selectedCrawlJob?.id === job.id ? "active" : ""
                }`}
                onClick={() => setSelectedCrawlId(job.id)}
              >
                <div className="job-row__main">
                  <span
                    className={`status-dot status-dot--${job.status}`}
                    aria-hidden="true"
                  />
                  <div className="job-row__content">
                    <div className="job-row__url" title={job.url}>
                      {stripProtocol(job.url)}
                    </div>
                    <div className="job-row__sub">
                      <span>depth {job.depth}</span>
                      <span aria-hidden="true">·</span>
                      <span className={`status-text--${job.status}`}>
                        {job.status}
                      </span>
                    </div>
                  </div>
                </div>
                <span className="job-row__time">
                  {formatShortTime(job.updated_at)}
                </span>
              </button>
            ))}
            {!filteredCrawlJobs.length && (
              <div className="job-empty">
                {crawlJobs.length
                  ? "No frontier URLs match the current filter."
                  : "No crawl seeds on file."}
              </div>
            )}
          </div>

          <CrawlJobDetail job={selectedCrawlJob} />
        </aside>
      </div>
    </section>
  );
};
