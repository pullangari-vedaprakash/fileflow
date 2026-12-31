import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import api from '../api';
import LoadingState from '../components/LoadingState';

export default function FilesPage() {
  const [rows, setRows] = useState(null);
  const [q, search] = useState('');
  const [offset, page] = useState(0);
  const [error, fail] = useState('');
  const [revision, reload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    fail('');
    const timer = setTimeout(
      () =>
        api
          .get('/files/', { params: { q, offset, limit: 21 }, signal: controller.signal })
          .then((r) => setRows(r.data))
          .catch(() => {
            if (!controller.signal.aborted) fail('Could not load files');
          }),
      200,
    );
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [q, offset, revision]);
  async function action(file, remove) {
    try {
      if (remove) {
        if (!window.confirm('Delete the original? Completed results will remain available.'))
          return;
        await api.delete('/files/' + file.id);
        if (rows.length === 1) page(Math.max(0, offset - 20));
        reload(revision + 1);
      } else {
        const r = await api.get('/files/' + file.id + '/download');
        window.location.assign(r.data.download_url);
      }
    } catch (e) {
      fail(e.response?.data.detail || 'File unavailable');
    }
  }
  return (
    <section className="space-y-6">
      <div className="flex justify-between items-center">
        <h1 className="text-2xl font-bold">My files</h1>
        <Link className="bg-blue-600 text-white px-4 py-2 rounded-lg text-sm" to="/upload">
          New job
        </Link>
      </div>
      <input
        aria-label="Search files"
        className="border rounded-xl px-4 py-3 w-full"
        placeholder="Find a file by name"
        value={q}
        onChange={(e) => {
          search(e.target.value);
          page(0);
        }}
      />
      {error && (
        <p role="alert" className="text-rose-700">
          {error}
        </p>
      )}
      {!rows && !error && <LoadingState />}
      {rows?.length === 0 && <p>No files found.</p>}
      <div className="rounded-2xl bg-white border divide-y">
        {rows?.slice(0, 20).map((file) => (
          <article key={file.id} className="flex items-center justify-between p-5 gap-4 flex-wrap">
            <div className="min-w-0">
              <h2 className="font-semibold break-all">{file.original_name}</h2>
              <p className="text-sm text-slate-500">
                {Math.ceil(file.size / 1024)} KB ·{' '}
                {new Date(file.created_at + 'Z').toLocaleDateString()}
              </p>
            </div>
            <div className="flex gap-4 text-sm font-medium">
              <button className="text-blue-700" onClick={() => action(file, false)}>
                Open original
              </button>
              <button className="text-rose-700" onClick={() => action(file, true)}>
                Delete
              </button>
            </div>
          </article>
        ))}
      </div>
      <div className="flex gap-6 text-sm">
        <button disabled={!offset} onClick={() => page(offset - 20)}>
          Previous
        </button>
        <button disabled={!(rows?.length > 20)} onClick={() => page(offset + 20)}>
          Next
        </button>
      </div>
    </section>
  );
}
