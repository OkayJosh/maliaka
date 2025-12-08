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
}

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

export const JobStatusPage: React.FC<Props> = ({ jobId }) => {
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const fetchJob = async () => {
      try {
        const data = await apiFetch<Job>(`/jobs/${jobId}/`);
        setJob(data || null);
      } catch (err: any) {
        setError(err.message);
      }
    };
    fetchJob();
  }, [jobId]);

  if (error) return <p className="error-text">{error}</p>;
  if (!job) return <p className="search-loading">Loading job status…</p>;

  return (
    <div>
      <h2>Job status</h2>
      <p>
        Track this recrawl job without leaving the page. We refresh every time
        you re-open the console.
      </p>
      <div className="status-pill">
        <span aria-hidden="true">●</span>
        <span>{job.status}</span>
      </div>
      <div className="job-grid">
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
          <span className="job-label">Created</span>
          <span className="job-value">{formatDate(job.created_at)}</span>
        </div>
        <div className="job-item">
          <span className="job-label">Started</span>
          <span className="job-value">{formatDate(job.started_at)}</span>
        </div>
        <div className="job-item">
          <span className="job-label">Completed</span>
          <span className="job-value">{formatDate(job.completed_at)}</span>
        </div>
      </div>
      {job.error_message && (
        <p className="error-text" style={{ marginTop: 16 }}>
          {job.error_message}
        </p>
      )}
    </div>
  );
};
