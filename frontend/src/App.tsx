import { useEffect, useMemo, useState } from 'react';
import { api, Job, StitchStrategy } from './api';
import { PanoViewer } from './PanoViewer';

type RoomOption = {
  floorplanId: string;
  floorplanName: string;
  roomId: string;
  roomName: string;
  levelName: string;
};

function flattenRooms(floorplans: any[]): RoomOption[] {
  const rows: RoomOption[] = [];
  for (const plan of floorplans) {
    for (const level of plan.geometry?.levels || []) {
      for (const room of level.rooms || []) {
        if (!room.id) continue;
        rows.push({
          floorplanId: plan.id,
          floorplanName: plan.name || 'Floorplan',
          roomId: room.id,
          roomName: room.name || 'Unnamed room',
          levelName: level.name || '',
        });
      }
    }
  }
  return rows;
}

function formatDate(value: string) {
  try {
    return new Date(value).toLocaleString();
  } catch {
    return value;
  }
}

export default function App() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [job, setJob] = useState<Job | null>(null);
  const [name, setName] = useState('Room panorama');
  const [targetWidth, setTargetWidth] = useState(8192);
  const [strategy, setStrategy] = useState<StitchStrategy>('auto');
  const [files, setFiles] = useState<FileList | null>(null);
  const [additionalFiles, setAdditionalFiles] = useState<FileList | null>(null);
  const [createInputKey, setCreateInputKey] = useState(0);
  const [additionalInputKey, setAdditionalInputKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [luminaBase, setLuminaBase] = useState(() => localStorage.getItem('panoforge.lumina') || 'http://localhost:8000');
  const [floorplans, setFloorplans] = useState<any[]>([]);
  const [roomSelection, setRoomSelection] = useState('');
  const [luminaStatus, setLuminaStatus] = useState('');
  const [luminaError, setLuminaError] = useState('');

  const rooms = useMemo(() => flattenRooms(floorplans), [floorplans]);
  const active = job?.status === 'queued' || job?.status === 'running';

  async function refreshJobs(selectFirst = false) {
    const rows = await api<Job[]>('/api/jobs');
    setJobs(rows);
    if (selectFirst && rows.length && !selectedId) setSelectedId(rows[0].id);
  }

  async function refreshJob(id: string) {
    if (!id) {
      setJob(null);
      return;
    }
    try {
      setJob(await api<Job>(`/api/jobs/${id}`));
    } catch {
      setJob(null);
    }
  }

  useEffect(() => {
    refreshJobs(true).catch((err) => setError((err as Error).message));
  }, []);

  useEffect(() => {
    refreshJob(selectedId).catch(() => undefined);
  }, [selectedId]);

  useEffect(() => {
    if (!active || !selectedId) return undefined;
    const timer = window.setInterval(() => {
      refreshJob(selectedId).catch(() => undefined);
      refreshJobs().catch(() => undefined);
    }, 1800);
    return () => window.clearInterval(timer);
  }, [active, selectedId]);

  async function createAndImport() {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const created = await api<Job>('/api/jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          settings: {
            target_width: targetWidth,
            strategy,
            hfov: 67.5,
            keep_tiff: false,
          },
        }),
      });
      let current = created;
      if (files?.length) {
        const body = new FormData();
        Array.from(files).forEach((file) => body.append('files', file));
        current = await api<Job>(`/api/jobs/${created.id}/frames`, { method: 'POST', body });
      }
      setSelectedId(current.id);
      setJob(current);
      setFiles(null);
      setCreateInputKey((key) => key + 1);
      await refreshJobs();
      setNotice(`Imported ${current.frames.length} JPEG frames${current.ignored_files.length ? `; skipped ${current.ignored_files.length} unsupported/raw files` : ''}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function importAdditionalFrames() {
    if (!job || !additionalFiles?.length) return;
    setBusy(true);
    setError('');
    try {
      const body = new FormData();
      Array.from(additionalFiles).forEach((file) => body.append('files', file));
      const updated = await api<Job>(`/api/jobs/${job.id}/frames`, { method: 'POST', body });
      setJob(updated);
      setAdditionalFiles(null);
      setAdditionalInputKey((key) => key + 1);
      await refreshJobs();
      setNotice(`Imported ${updated.frames.length} total JPEG frames${updated.ignored_files.length ? `; skipped ${updated.ignored_files.length} unsupported/raw files` : ''}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function startStitch() {
    if (!job) return;
    setBusy(true);
    setError('');
    try {
      const updated = await api<Job>(`/api/jobs/${job.id}/stitch`, { method: 'POST' });
      setJob(updated);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function deleteJob() {
    if (!job || !window.confirm(`Delete ${job.name} and all of its frames/output?`)) return;
    setBusy(true);
    setError('');
    try {
      await api<void>(`/api/jobs/${job.id}`, { method: 'DELETE' });
      setSelectedId('');
      setJob(null);
      await refreshJobs();
      setNotice('Job deleted');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function clearFrames() {
    if (!job) return;
    setBusy(true);
    setError('');
    try {
      const updated = await api<Job>(`/api/jobs/${job.id}/frames`, { method: 'DELETE' });
      setJob(updated);
      await refreshJobs();
      setNotice('Frames cleared');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function discoverRooms() {
    setBusy(true);
    setLuminaStatus('');
    setLuminaError('');
    try {
      localStorage.setItem('panoforge.lumina', luminaBase);
      setRoomSelection('');
      const rows = await api<any[]>(`/api/lumina/floorplans?base_url=${encodeURIComponent(luminaBase)}`);
      setFloorplans(rows);
      setLuminaStatus(`Found ${flattenRooms(rows).length} rooms in ${rows.length} floorplan${rows.length === 1 ? '' : 's'}`);
    } catch (err) {
      setLuminaError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function uploadToLumina() {
    if (!job) return;
    setBusy(true);
    setLuminaError('');
    setLuminaStatus('');
    try {
      const selected = rooms.find((room) => `${room.floorplanId}:${room.roomId}` === roomSelection);
      const result = await api<{ ok: boolean; url?: string; attached: boolean }>(`/api/jobs/${job.id}/lumina`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          base_url: luminaBase,
          floorplan_id: selected?.floorplanId || null,
          room_id: selected?.roomId || null,
        }),
      });
      setLuminaStatus(result.attached ? `Attached in Lumina at ${result.url}` : `Uploaded to Lumina at ${result.url || 'media library'}`);
    } catch (err) {
      setLuminaError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <header className="hero">
        <div>
          <div className="eyebrow">high-resolution room spheres</div>
          <h1>PanoForge</h1>
          <p>Capture guidance, Hugin stitching, quality checks, and one-step Lumina Display import.</p>
        </div>
        <div className="hero-badge">M1 · stitch core</div>
      </header>

      {error && <div className="banner error">{error}</div>}
      {notice && <div className="banner notice">{notice}</div>}

      <section className="grid">
        <aside className="sidebar">
          <div className="panel">
            <h2>New stitch</h2>
            <label className="field">
              <span>Job name</span>
              <input value={name} onChange={(event) => setName(event.target.value)} />
            </label>
            <label className="field">
              <span>Output size</span>
              <select value={targetWidth} onChange={(event) => setTargetWidth(Number(event.target.value))}>
                <option value={4096}>4096 × 2048 · compatibility</option>
                <option value={8192}>8192 × 4096 · recommended</option>
                <option value={12288}>12288 × 6144 · maximum quality</option>
              </select>
            </label>
            <label className="field">
              <span>Alignment strategy</span>
              <select value={strategy} onChange={(event) => setStrategy(event.target.value as StitchStrategy)}>
                <option value="auto">Auto · unknown/freeform positions</option>
                <option value="sphere40">Guided 40-frame sphere · seeded positions</option>
              </select>
            </label>
            <label className="dropzone">
              <input key={createInputKey} type="file" multiple accept=".jpg,.jpeg,.dng,image/jpeg" onChange={(event) => setFiles(event.target.files)} />
              <strong>{files?.length ? `${files.length} files selected` : 'Choose JPEG/DNG frames'}</strong>
              <span>JPEGs are stitched. DNGs are skipped for now; upload the paired JPEGs too.</span>
            </label>
            <button className="primary" disabled={busy || !name.trim()} onClick={() => void createAndImport()}>
              {busy ? 'Working…' : 'Create job & import'}
            </button>
          </div>

          <div className="panel jobs-panel">
            <h2>Jobs</h2>
            {jobs.length === 0 && <p className="muted">No stitch jobs yet.</p>}
            {jobs.map((row) => (
              <button key={row.id} className={`job-row ${row.id === selectedId ? 'selected' : ''}`} onClick={() => setSelectedId(row.id)}>
                <span>
                  <strong>{row.name}</strong>
                  <small>{formatDate(row.created_at)}</small>
                </span>
                <em className={`status ${row.status}`}>{row.status}</em>
              </button>
            ))}
          </div>
        </aside>

        <section className="content">
          {!job && (
            <div className="empty panel">
              <h2>Start with a frame set</h2>
              <p>Import overlapping JPEG frames, stitch them into an exact 2:1 equirectangular panorama, inspect it interactively, then upload it to Lumina.</p>
            </div>
          )}

          {job && (
            <>
              <div className="panel job-header">
                <div>
                  <div className="eyebrow">{job.id}</div>
                  <h2>{job.name}</h2>
                  <p className="muted">{job.stage} · updated {formatDate(job.updated_at)}</p>
                </div>
                <div className="job-actions">
                  <button className="primary" disabled={busy || active || job.frames.length < 6} onClick={() => void startStitch()}>
                    {active ? 'Stitching…' : 'Start stitch'}
                  </button>
                  <button className="secondary" disabled={busy || active || !job.frames.length} onClick={() => void clearFrames()}>Clear frames</button>
                  <button className="danger" disabled={busy || active} onClick={() => void deleteJob()}>Delete</button>
                </div>
              </div>

              {(active || job.status === 'failed' || job.status === 'completed') && (
                <div className="panel">
                  <div className="progress-label"><span>{job.stage}</span><span>{job.progress}%</span></div>
                  <div className="progress"><div style={{ width: `${job.progress}%` }} /></div>
                  {job.error && <pre className="error-log">{job.error}</pre>}
                </div>
              )}

              <div className="two-column">
                <div className="panel">
                  <h2>Frames</h2>
                  <p className="muted">{job.frames.length} usable JPEG frames · {job.settings.strategy === 'sphere40' ? 'seeded 40-frame grid' : 'automatic multirow matching'}</p>
                  {!active && (
                    <div className="add-frames">
                      <label>
                        <input key={additionalInputKey} type="file" multiple accept=".jpg,.jpeg,.dng,image/jpeg" onChange={(event) => setAdditionalFiles(event.target.files)} />
                        <span>{additionalFiles?.length ? `${additionalFiles.length} selected` : 'Add frames'}</span>
                      </label>
                      <button className="secondary compact" disabled={busy || !additionalFiles?.length} onClick={() => void importAdditionalFrames()}>Import</button>
                    </div>
                  )}
                  {job.ignored_files.length > 0 && (
                    <div className="warning">
                      <strong>Skipped files</strong>
                      {job.ignored_files.slice(0, 6).map((row) => <span key={row}>{row}</span>)}
                      {job.ignored_files.length > 6 && <span>…and {job.ignored_files.length - 6} more</span>}
                    </div>
                  )}
                  <div className="frame-list">
                    {job.frames.map((frame, index) => (
                      <div key={frame.filename} className="frame-row">
                        <span className="frame-index">{String(index + 1).padStart(2, '0')}</span>
                        <span className="frame-name">{frame.filename.replace(/^\d+_/, '')}</span>
                        <span className="muted">{frame.width && frame.height ? `${frame.width}×${frame.height}` : ''}</span>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="panel">
                  <h2>Quality</h2>
                  {Object.keys(job.quality).length === 0 && <p className="muted">Quality metrics appear after stitching.</p>}
                  {Object.keys(job.quality).length > 0 && (
                    <dl className="quality-list">
                      <div><dt>Control points</dt><dd>{String(job.quality.control_points ?? '—')}</dd></div>
                      <div><dt>Connected frames</dt><dd>{String(job.quality.frames_with_control_points ?? '—')} / {String(job.quality.frames ?? job.frames.length)}</dd></div>
                      <div><dt>Output</dt><dd>{String(job.quality.output_width ?? '—')}×{String(job.quality.output_height ?? '—')}</dd></div>
                      <div><dt>Orphan frames</dt><dd>{Array.isArray(job.quality.orphan_frames) && job.quality.orphan_frames.length ? job.quality.orphan_frames.join(', ') : 'none'}</dd></div>
                    </dl>
                  )}
                  {job.outputs.log && <a className="text-link" href={job.outputs.log} target="_blank">Open stitch log</a>}
                </div>
              </div>

              {job.outputs.master && (
                <div className="panel">
                  <h2>Interactive preview</h2>
                  <PanoViewer imageUrl={job.outputs.master} fallbackUrl={job.outputs.preview} />
                  <div className="output-links">
                    <a className="text-link" href={job.outputs.master} target="_blank">Download master JPEG</a>
                    {job.outputs.tiff && <a className="text-link" href={job.outputs.tiff} target="_blank">Download TIFF</a>}
                  </div>
                </div>
              )}

              {job.status === 'completed' && (
                <div className="panel lumina-panel">
                  <h2>Send to Lumina</h2>
                  <p className="muted">Lumina discovers floorplan rooms through its existing API and attaches the uploaded panorama to the room you choose.</p>
                  <div className="lumina-grid">
                    <label className="field">
                      <span>Lumina base URL</span>
                      <input value={luminaBase} onChange={(event) => {
                        setLuminaBase(event.target.value);
                        setFloorplans([]);
                        setRoomSelection('');
                        setLuminaStatus('');
                        setLuminaError('');
                      }} placeholder="http://lumina:8000" />
                    </label>
                    <button className="secondary" disabled={busy} onClick={() => void discoverRooms()}>Discover rooms</button>
                  </div>
                  {rooms.length > 0 && (
                    <label className="field">
                      <span>Room</span>
                      <select value={roomSelection} onChange={(event) => setRoomSelection(event.target.value)}>
                        <option value="">Upload without attaching</option>
                        {rooms.map((room) => (
                          <option key={`${room.floorplanId}:${room.roomId}`} value={`${room.floorplanId}:${room.roomId}`}>
                            {room.floorplanName} · {room.levelName ? `${room.levelName} · ` : ''}{room.roomName}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <button className="primary" disabled={busy} onClick={() => void uploadToLumina()}>Upload panorama to Lumina</button>
                  {luminaError && <div className="banner error inline">{luminaError}</div>}
                  {luminaStatus && <div className="banner notice inline">{luminaStatus}</div>}
                </div>
              )}
            </>
          )}
        </section>
      </section>
    </main>
  );
}
