export type JobStatus = 'draft' | 'queued' | 'running' | 'completed' | 'failed';
export type StitchStrategy = 'auto' | 'sphere40';

export type StitchSettings = {
  target_width: number;
  strategy: StitchStrategy;
  hfov: number;
  keep_tiff: boolean;
};

export type FrameInfo = {
  filename: string;
  width?: number | null;
  height?: number | null;
  used: boolean;
  note?: string | null;
};

export type Job = {
  id: string;
  name: string;
  status: JobStatus;
  stage: string;
  progress: number;
  error?: string | null;
  created_at: string;
  updated_at: string;
  settings: StitchSettings;
  frames: FrameInfo[];
  ignored_files: string[];
  outputs: Record<string, string>;
  quality: Record<string, unknown>;
};

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, options);
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (body.detail) detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
    } catch {
      // keep status text
    }
    throw new Error(detail);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}
