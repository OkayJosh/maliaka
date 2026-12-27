import React, { useEffect, useState } from "react";
import { apiFetch } from "../api";

export type Job = {
  id: string;
  url: string;
  status: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
};

interface Props {
  jobId: string;
  initialJob?: Job | null;
  onRetry?: (url: string) => void;
  retrying?: boolean;
}

export const formatUtcTimestamp = (value: string | null) => {
  if (!value) return "—";
  try {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    const yyyy = date.getUTCFullYear();
    const mm = String(date.getUTCMonth() + 1).padStart(2, "0");
    const dd = String(date.getUTCDate()).padStart(2, "0");
    const hh = String(date.getUTCHours()).padStart(2, "0");
    const min = String(date.getUTCMinutes()).padStart(2, "0");
    const ss = String(date.getUTCSeconds()).padStart(2, "0");
    return `${yyyy}-${mm}-${dd} ${hh}:${min}:${ss} UTC`;
  } catch {
    return value;
  }
};

const RetryIcon: React.FC = () => (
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
    <path d="M3.5 10a6.5 6.5 0 1 0 1.9-4.6L3.5 7.3" />
    <path d="M3.5 3.8v3.5h3.5" />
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

export const JobStatusPage: React.FC<Props> = ({
  jobId,
  initialJob = null,
  onRetry,
  retrying = false,
}) => {
  const [job, setJob] = useState<Job | null>(initialJob);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setJob(initialJob);
    setError(null);
    let cancelled = false;

    const fetchJob = async () => {
      try {
        const data = await apiFetch<Job>(`/jobs/${jobId}/`);
        if (!cancelled && data) {
          setJob(data);
        }
      } catch (err: any) {
        if (!cancelled && !initialJob) {
          setError(err?.message || "Failed to fetch job details.");
        }
      }
    };
    fetchJob();

    return () => {
      cancelled = true;
    };
  }, [jobId, initialJob]);

  if (error) {
    return (
      <div className="detail-section">
        <div className="detail-error-strip" role="alert">
          <AlertCircleIcon />
          <span>{error}</span>
        </div>
      </div>
    );
  }

  if (!job) {
    return (
      <div className="detail-section">
        <p className="muted-text mono">Loading job lifecycle…</p>
      </div>
    );
  }

  return (
    <div className="detail-section">
      <div className="detail-header">
        <span className="detail-header__label">JOB LIFECYCLE DETAIL</span>
        {onRetry && (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => onRetry(job.url)}
            disabled={retrying}
          >
            <RetryIcon />
            <span>{retrying ? "Queueing…" : "Retry recrawl"}</span>
          </button>
        )}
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
            <span className="detail-label">id</span>
            <span className="detail-value">{job.id}</span>
          </div>
          <div>
            <span className="detail-label">created</span>
            <span className="detail-value">
              {formatUtcTimestamp(job.created_at)}
            </span>
          </div>
          <div className="detail-field--full">
            <span className="detail-label">url</span>
            <span className="detail-value">{job.url}</span>
          </div>
          <div>
            <span className="detail-label">started</span>
            <span className="detail-value">
              {formatUtcTimestamp(job.started_at)}
            </span>
          </div>
          <div>
            <span className="detail-label">completed</span>
            <span className="detail-value">
              {formatUtcTimestamp(job.completed_at)}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
