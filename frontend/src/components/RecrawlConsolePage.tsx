import React, { useEffect, useMemo, useState } from "react";
import { apiFetch } from "../api";
import { JobStatusPage, Job } from "./JobStatusPage";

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

const formatDate = (value: string | null) => {
  if (!value) return "-";
  try {
    return new Intl.DateTimeFormat("en", {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(value));
  } catch {
    return value;
  }
};

const StatusChip: React.FC<{ status: string }> = ({ status }) => {
  return (
    <span className={`status-chip status-${status}`.trim()}>
      <span className="status-dot" aria-hidden="true" />
      {status}
    </span>
  );
};

const CrawlJobDetail: React.FC<{ job: CrawlJob | null }> = ({ job }) => {
  if (!job) {
    return (
      <p className="muted-text">Select a crawl seed to inspect details.</p>
    );
  }

  return (
    <div className="job-grid" style={{ marginTop: 16 }}>
      <div className="job-item">
        <span className="job-label">Job ID</span>
        <span className="job-value">{job.id}</span>
      </div>
      <div className="job-item">
        <span className="job-label">URL</span>
        <span className="job-value" style={{ wordBreak: "break-all" }}>
          {job.url}
        </span>
      </div>
      <div className="job-item">
        <span className="job-label">Status</span>
        <span className="job-value">{job.status}</span>
      </div>
      <div className="job-item">
        <span className="job-label">Depth</span>
        <span className="job-value">{job.depth}</span>
      </div>
      <div className="job-item">
        <span className="job-label">Discovered</span>
        <span className="job-value">{formatDate(job.last_discovered_at)}</span>
      </div>
      <div className="job-item">
        <span className="job-label">Last crawled</span>
        <span className="job-value">{formatDate(job.last_crawled_at)}</span>
      </div>
      {job.error_message && (
        <div className="job-item" style={{ gridColumn: "1 / -1" }}>
          <span className="job-label">Error</span>
          <span className="job-value" style={{ color: "#b91c1c" }}>
            {job.error_message}
          </span>
        </div>
      )}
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
  const [crawlLoading, setCrawlLoading] = useState(false);
  const [recrawlJobs, setRecrawlJobs] = useState<Job[]>([]);
  const [crawlJobs, setCrawlJobs] = useState<CrawlJob[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);

  const selectedCrawlJob = useMemo(
    () => crawlJobs.find((job) => job.id === selectedCrawlId) || null,
    [crawlJobs, selectedCrawlId],
  );

  const loadJobTables = async () => {
    setHistoryLoading(true);
    try {
      const recrawlResponse = await apiFetch<{ results: Job[] }>(
        "/recrawl-jobs/?limit=25",
      );
      setRecrawlJobs(recrawlResponse.results || []);
      if (!jobId && recrawlResponse.results?.[0]) {
        setJobId(recrawlResponse.results[0].id);
      }

      const crawlResponse = await apiFetch<{ results: CrawlJob[] }>(
        "/crawl-jobs/?limit=25",
      );
      setCrawlJobs(crawlResponse.results || []);
      if (!selectedCrawlId && crawlResponse.results?.[0]) {
        setSelectedCrawlId(crawlResponse.results[0].id);
      }
    } catch (err: any) {
      setError(err.message);
    } finally {
      setHistoryLoading(false);
    }
  };

  useEffect(() => {
    loadJobTables();
  }, []);

  const requestRecrawl = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmedUrl = recrawlUrl.trim();
    if (!trimmedUrl) return;

    setStatusMessage(null);
    setError(null);
    setLoading(true);
    try {
      const data = await apiFetch<{ job_id: string }>("/recrawl-requests/", {
        method: "POST",
        body: JSON.stringify({ url: trimmedUrl }),
      });
      setJobId(data.job_id);
      setStatusMessage("Re-crawl queued. Track the job below.");
      setRecrawlUrl("");
      loadJobTables();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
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
      setCrawlMessage("Seed added. We will crawl it on the next cycle.");
      setCrawlUrl("");
      setSelectedCrawlId(job.id);
      loadJobTables();
    } catch (err: any) {
      setCrawlError(err.message);
    } finally {
      setCrawlLoading(false);
    }
  };

  return (
    <section className="recrawl-shell">
      <div className="recrawl-panel">
        <p className="recrawl-eyebrow">Crawler controls</p>
        <h1>Request a new Malaika recrawl</h1>
        <p>
          Push a URL through the Malaika crawler without leaving this console.
          We will keep the job alive for 24 hours and update the status in real
          time.
        </p>
        <form className="recrawl-form" onSubmit={requestRecrawl}>
          <input
            className="typeahead-input"
            placeholder="https://example.com/product-launch"
            value={recrawlUrl}
            onChange={(e) => setRecrawlUrl(e.target.value)}
            aria-label="URL to recrawl"
          />
          <button
            className="typeahead-button recrawl-button"
            type="submit"
            disabled={!recrawlUrl.trim() || loading}
          >
            {loading ? "Queueing…" : "Request re-crawl"}
          </button>
        </form>
        {statusMessage && <p className="status-text">{statusMessage}</p>}
        {error && <p className="error-text">{error}</p>}
        <div className="recrawl-meta">
          <span>Average queue time · &lt; 2 minutes</span>
          <span>Jobs expire automatically after 24h</span>
        </div>
      </div>

      <div className="recrawl-panel">
        <p className="recrawl-eyebrow">Crawl seeds</p>
        <h2>Start a fresh crawl</h2>
        <p>
          Drop a new seed URL into the crawl frontier. We will dedupe against
          existing seeds and respect your crawler budget per domain.
        </p>
        <form className="recrawl-form" onSubmit={requestCrawl}>
          <input
            className="typeahead-input"
            placeholder="https://docs.example.com/landing"
            value={crawlUrl}
            onChange={(e) => setCrawlUrl(e.target.value)}
            aria-label="URL to crawl"
          />
          <button
            className="typeahead-button"
            type="submit"
            disabled={!crawlUrl.trim() || crawlLoading}
          >
            {crawlLoading ? "Adding…" : "Queue crawl"}
          </button>
        </form>
        {crawlMessage && <p className="status-text">{crawlMessage}</p>}
        {crawlError && <p className="error-text">{crawlError}</p>}
        <div className="recrawl-meta">
          <span>Seeds are de-duplicated automatically</span>
          <span>We refresh the list below every load</span>
        </div>
      </div>

      <aside className="card job-card recrawl-job-card">
        <div className="card-header">
          <div>
            <p className="recrawl-eyebrow">Recrawl jobs</p>
            <h3>Latest API-triggered recrawls</h3>
          </div>
          <button
            className="ghost-button"
            onClick={loadJobTables}
            disabled={historyLoading}
          >
            {historyLoading ? "Refreshing" : "Refresh"}
          </button>
        </div>
        <p className="muted-text">
          Click a job to inspect its lifecycle. We keep the newest 25 jobs in
          this view.
        </p>
        <div className="job-list">
          {recrawlJobs.map((job) => (
            <button
              key={job.id}
              className={`job-row ${jobId === job.id ? "active" : ""}`}
              onClick={() => setJobId(job.id)}
              type="button"
            >
              <div className="job-row__url">{job.url}</div>
              <div className="job-row__meta">
                <StatusChip status={job.status} />
                <span className="job-row__time">
                  {formatDate(job.created_at)}
                </span>
              </div>
            </button>
          ))}
          {!recrawlJobs.length && (
            <p className="muted-text">No recrawl jobs yet.</p>
          )}
        </div>
        {jobId && (
          <div className="job-detail">
            <JobStatusPage jobId={jobId} />
          </div>
        )}
      </aside>

      <aside className="card job-card recrawl-job-card">
        <div className="card-header">
          <div>
            <p className="recrawl-eyebrow">Crawl queue</p>
            <h3>Seeds and crawl status</h3>
          </div>
          <button
            className="ghost-button"
            onClick={loadJobTables}
            disabled={historyLoading}
          >
            {historyLoading ? "Refreshing" : "Refresh"}
          </button>
        </div>
        <p className="muted-text">
          These are the latest URLs in the frontier. Select one to view the
          crawl audit trail.
        </p>
        <div className="job-list">
          {crawlJobs.map((job) => (
            <button
              key={job.id}
              className={`job-row ${selectedCrawlId === job.id ? "active" : ""}`}
              onClick={() => setSelectedCrawlId(job.id)}
              type="button"
            >
              <div className="job-row__url">{job.url}</div>
              <div className="job-row__meta">
                <StatusChip status={job.status} />
                <span className="job-row__time">
                  {formatDate(job.updated_at)}
                </span>
              </div>
            </button>
          ))}
          {!crawlJobs.length && (
            <p className="muted-text">No crawl seeds on file.</p>
          )}
        </div>
        <div className="job-detail">
          <CrawlJobDetail job={selectedCrawlJob} />
        </div>
      </aside>
    </section>
  );
};
