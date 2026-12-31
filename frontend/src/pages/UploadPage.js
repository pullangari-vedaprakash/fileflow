import React, { useState, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import api from '../api';
import UploadZone from '../components/UploadZone';
import OperationSelector from '../components/OperationSelector';
import PrioritySelector from '../components/PrioritySelector';

export default function UploadPage({ onJobCreated }) {
  const [parameters, configure] = useState({});
  const submission=useRef(null);
  const [file, setFile] = useState(null);
  const [selectedOps, setSelectedOps] = useState([]);
  const [priority, setPriority] = useState('NORMAL');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const navigate = useNavigate();

  const handleSelectFile = (newFile) => {
    setFile(newFile);
    configure({});
    setError('');
    // Auto-select default operation based on file type
    if (newFile.type === 'application/pdf' || newFile.name.endsWith('.pdf')) {
      setSelectedOps(['extract_text']);
    } else {
      setSelectedOps(['resize', 'thumbnail']);
    }
  };

  const handleClearFile = () => {
    setFile(null);
    setSelectedOps([]);
    setError('');
  };

  const handleToggleOp = (opId) => {
    setSelectedOps((prev) =>
      prev.includes(opId) ? prev.filter((o) => o !== opId) : [...prev, opId],
    );
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!file) {
      setError('Please select a file to process');
      return;
    }
    if (!file.size || file.size > 50 * 1024 * 1024) {
      setError('Choose a non-empty file up to 50 MB.');
      return;
    }
    if (selectedOps.length === 0) {
      setError('Please select at least one operation');
      return;
    }

    setLoading(true);
    setError('');

    try {
      // 1. Upload binary file
      const formData = new FormData();
      formData.append('file', file);

      const uploadRes = await api.post('/files/upload', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      const fileId = uploadRes.data.id;

      // 2. Create asynchronous job
      const spec = {
        file_id: fileId,
        operations: selectedOps,
        priority,
        parameters: Object.fromEntries(
          Object.entries(parameters).filter(([, value]) => value !== ''),
        ),
      };
      const payload=JSON.stringify(spec);
      if(submission.current?.payload!==payload) submission.current={payload,key:crypto.randomUUID()};
      const jobRes=await api.post('/jobs/',spec,{headers:{'Idempotency-Key':submission.current.key}});

      if (onJobCreated) {
        onJobCreated(jobRes.data);
      }

      navigate(`/jobs/${jobRes.data.id}`);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to create job');
      setLoading(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 tracking-tight">New job</h1>
        <p className="text-sm text-gray-500 mt-1">
          Upload media, select processing transformations, and assign queue priority.
        </p>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm font-medium">
          {error}
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        className="bg-white border border-gray-200 rounded-2xl p-6 shadow-xs space-y-6"
      >
        <UploadZone file={file} onSelectFile={handleSelectFile} onClearFile={handleClearFile} />

        {file && (
          <OperationSelector
            fileType={file.type || file.name}
            selectedOps={selectedOps}
            onToggleOp={handleToggleOp}
          />
        )}

        {file && (
          <div className="grid grid-cols-2 gap-4">
            {[
              ['resize', 'width', 'Max width (px)', 1, 4096, 800],
              ['resize', 'height', 'Max height (px)', 1, 4096, 600],
              ['thumbnail', 'thumbnail', 'Thumbnail edge (px)', 16, 1024, 200],
              ['compress', 'quality', 'JPEG quality', 10, 95, 45],
              ['generate_preview', 'scale', 'Preview scale', 0.5, 3, 2],
            ]
              .filter(([op]) => selectedOps.includes(op))
              .map(([, name, label, min, max, value]) => (
                <label key={name} className="text-sm font-medium">
                  {label}
                  <input
                    className="block mt-1 border rounded-lg p-2 w-full"
                    type="number"
                    min={min}
                    max={max}
                    step={name === 'scale' ? 0.5 : 1}
                    required
                    value={parameters[name] ?? value}
                    onChange={(e) =>
                      configure({
                        ...parameters,
                        [name]: e.target.value === '' ? '' : Number(e.target.value),
                      })
                    }
                  />
                </label>
              ))}
          </div>
        )}
        <PrioritySelector selected={priority} onChange={setPriority} />

        <div className="pt-2">
          <button
            type="submit"
            disabled={loading || !file || selectedOps.length === 0}
            className="w-full py-3 px-4 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold text-sm transition shadow-sm disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
          >
            {loading ? (
              <>
                <svg className="animate-spin h-4 w-4 text-white" fill="none" viewBox="0 0 24 24">
                  <circle
                    className="opacity-25"
                    cx="12"
                    cy="12"
                    r="10"
                    stroke="currentColor"
                    strokeWidth="4"
                  ></circle>
                  <path
                    className="opacity-75"
                    fill="currentColor"
                    d="M4 12a8 8 0 018-8v8H4z"
                  ></path>
                </svg>
                <span>Submitting…</span>
              </>
            ) : (
              <span>Start processing</span>
            )}
          </button>
        </div>
      </form>
    </div>
  );
}
