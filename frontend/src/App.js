import React, { useState, useEffect, useRef, useCallback } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import FilesPage from './pages/FilesPage';
import api, { WS_URL, currentToken, setAccess, refresh } from './api';
import Navbar from './components/Navbar';
import Sidebar from './components/Sidebar';
import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';
import DashboardPage from './pages/DashboardPage';
import UploadPage from './pages/UploadPage';
import JobsPage from './pages/JobsPage';
import JobDetailPage from './pages/JobDetailPage';

export default function App() {
  const [token, setToken] = useState(null);
  const [ready, setReady] = useState(false);
  const [user, setUser] = useState(null);
  const [live, setLive] = useState(false);
  const [jobs, setJobs] = useState([]);
  const [actionLoadingId, setActionLoadingId] = useState(null);
  const [error, setError] = useState('');
  const sequence = useRef(0);
  const handleLoginSuccess = (value) => {
    setAccess(value);
    setToken(value);
  };
  useEffect(() => {
    localStorage.removeItem('token');
    refresh()
      .then(handleLoginSuccess)
      .catch(() => {})
      .finally(() => setReady(true));
  }, []);
  useEffect(() => {
    if (token)
      api
        .get('/auth/me')
        .then((r) => setUser(r.data))
        .catch(() => setError('Unable to load your profile'));
  }, [token]);

  const fetchJobs = useCallback(async () => {
    if (!token) return;
    const version = ++sequence.current;
    try {
      let all = [],
        batch;
      do {
        batch = (await api.get('/jobs/', { params: { limit: 100, offset: all.length } })).data;
        if (version !== sequence.current) return;
        all = all.concat(batch);
      } while (batch.length === 100);
      setJobs(all);
      setError('');
    } catch {
      setError('Unable to refresh jobs. Retrying automatically.');
    }
  }, [token]);

  useEffect(() => {
    if (!user?.id) return;
    let stopped = false,
      ws,
      retry;
    const connect = () => {
      if (stopped) return;
      ws = new WebSocket(WS_URL + '/ws/' + user.id);
      const openingToken = currentToken();
      ws.onopen = () => ws.send(openingToken);
      ws.onmessage = ({ data }) => {
        if (stopped) return;
        const event = JSON.parse(data);
        if (event.type === 'ready') {
          setLive(true);
          fetchJobs();
        }
        if (event.type === 'job_update') {
          setJobs((prev) =>
            prev.map((j) =>
              j.id === event.job_id
                ? {
                    ...j,
                    status: event.status,
                    progress: event.progress,
                    error_message: event.error,
                  }
                : j,
            ),
          );
          if (['COMPLETED', 'FAILED', 'QUEUED'].includes(event.status)) fetchJobs();
        }
      };
      ws.onclose = async (e) => {
        if (stopped) return;
        setLive(false);
        if (e.code === 4001 && openingToken === currentToken()) {
          try {
            await refresh();
          } catch {
            window.location.assign('/login');
            return;
          }
        }
        retry = setTimeout(connect, 3000);
      };
    };
    fetchJobs();
    connect();
    const poll = setInterval(fetchJobs, 20000);
    return () => {
      stopped = true;
      clearInterval(poll);
      clearTimeout(retry);
      ws?.close();
    };
  }, [user?.id, fetchJobs]);

  const handleLogout = async () => {
    try {
      await api.post('/auth/logout');
    } catch {
      setError('Sign out failed. Please try again.');
      return;
    }
    sequence.current++;
    setAccess(null);
    setToken(null);
    setUser(null);
    setJobs([]);
    setLive(false);
    setError('');
  };

  if (!ready) return <p className="p-8">Opening workspace…</p>;

  const handleCancelJob = async (jobId) => {
    setActionLoadingId(jobId);
    try {
      const res = await api.post(`/jobs/${jobId}/cancel`);
      setJobs((prev) => prev.map((j) => (j.id === jobId ? res.data : j)));
    } catch (err) {
      alert(err.response?.data?.detail || 'Failed to cancel job');
    } finally {
      setActionLoadingId(null);
    }
  };

  const handleRetryJob = async (jobId) => {
    setActionLoadingId(jobId);
    try {
      const res = await api.post(`/jobs/${jobId}/retry`);
      setJobs((prev) => prev.map((j) => (j.id === jobId ? res.data : j)));
    } catch (err) {
      alert(err.response?.data?.detail || 'Failed to retry job');
    } finally {
      setActionLoadingId(null);
    }
  };

  const handleJobCreated = (newJob) => {
    setJobs((prev) => [newJob, ...prev.filter((j) => j.id !== newJob.id)]);
    fetchJobs();
  };

  return (
    <BrowserRouter>
      <div className="min-h-screen bg-slate-50 flex flex-col font-sans text-gray-900">
        <Navbar live={live} user={user} onLogout={handleLogout} />

        <div className="flex flex-col md:flex-row flex-1">
          {token && <Sidebar />}

          <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl mx-auto w-full">
            {error && (
              <p className="mb-4 text-rose-700" role="alert">
                {error}
              </p>
            )}
            <Routes>
              <Route
                path="/files"
                element={token ? <FilesPage /> : <Navigate to="/login" replace />}
              />
              <Route
                path="/login"
                element={
                  !token ? (
                    <LoginPage onLoginSuccess={handleLoginSuccess} />
                  ) : (
                    <Navigate to="/" replace />
                  )
                }
              />
              <Route
                path="/register"
                element={
                  !token ? (
                    <RegisterPage onLoginSuccess={handleLoginSuccess} />
                  ) : (
                    <Navigate to="/" replace />
                  )
                }
              />
              <Route
                path="/"
                element={
                  token ? (
                    <DashboardPage
                      jobs={jobs}
                      onCancelJob={handleCancelJob}
                      onRetryJob={handleRetryJob}
                      actionLoadingId={actionLoadingId}
                    />
                  ) : (
                    <Navigate to="/login" replace />
                  )
                }
              />
              <Route
                path="/upload"
                element={
                  token ? (
                    <UploadPage onJobCreated={handleJobCreated} />
                  ) : (
                    <Navigate to="/login" replace />
                  )
                }
              />
              <Route
                path="/jobs"
                element={
                  token ? (
                    <JobsPage
                      jobs={jobs}
                      onCancelJob={handleCancelJob}
                      onRetryJob={handleRetryJob}
                      actionLoadingId={actionLoadingId}
                    />
                  ) : (
                    <Navigate to="/login" replace />
                  )
                }
              />
              <Route
                path="/jobs/:id"
                element={
                  token ? (
                    <JobDetailPage
                      jobs={jobs}
                      onCancelJob={handleCancelJob}
                      onRetryJob={handleRetryJob}
                      actionLoadingId={actionLoadingId}
                    />
                  ) : (
                    <Navigate to="/login" replace />
                  )
                }
              />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </main>
        </div>
      </div>
    </BrowserRouter>
  );
}
