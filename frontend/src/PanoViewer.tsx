import { useEffect, useRef, useState } from 'react';

const VERT = `
attribute vec2 a_pos;
void main() { gl_Position = vec4(a_pos, 0.0, 1.0); }
`;

const FRAG = `
precision mediump float;
uniform sampler2D u_tex;
uniform vec2 u_res;
uniform float u_yaw;
uniform float u_pitch;
uniform float u_fov;
void main() {
  vec2 st = (gl_FragCoord.xy / u_res) * 2.0 - 1.0;
  float aspect = u_res.x / u_res.y;
  float tanF = tan(u_fov / 2.0);
  float cy = cos(u_yaw), sy = sin(u_yaw);
  float cp = cos(u_pitch), sp = sin(u_pitch);
  vec3 forward = vec3(cp * cy, sp, cp * sy);
  vec3 right = vec3(-sy, 0.0, cy);
  vec3 up = normalize(cross(right, forward));
  vec3 dir = normalize(forward + right * st.x * tanF * aspect + up * st.y * tanF);
  float theta = atan(dir.z, dir.x);
  float phi = asin(clamp(dir.y, -1.0, 1.0));
  vec2 texUv = vec2(theta / (2.0 * 3.14159265) + 0.5, 0.5 - phi / 3.14159265);
  gl_FragColor = texture2D(u_tex, texUv);
}
`;

type Camera = { yaw: number; pitch: number; fov: number };

function shader(gl: WebGLRenderingContext, type: number, source: string) {
  const compiled = gl.createShader(type);
  if (!compiled) throw new Error('Could not create shader');
  gl.shaderSource(compiled, source);
  gl.compileShader(compiled);
  if (!gl.getShaderParameter(compiled, gl.COMPILE_STATUS)) {
    throw new Error(gl.getShaderInfoLog(compiled) || 'Shader compile failed');
  }
  return compiled;
}

export function PanoViewer({ imageUrl, fallbackUrl }: { imageUrl: string; fallbackUrl?: string }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const viewerRef = useRef<HTMLDivElement | null>(null);
  const glRef = useRef<{
    gl: WebGLRenderingContext;
    uniforms: Record<string, WebGLUniformLocation | null>;
  } | null>(null);
  const dragRef = useRef<{ x: number; y: number; yaw: number; pitch: number } | null>(null);
  const [camera, setCamera] = useState<Camera>({ yaw: 0, pitch: 0, fov: 75 * Math.PI / 180 });
  const [ready, setReady] = useState(false);
  const [loadError, setLoadError] = useState('');

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    setReady(false);
    setLoadError('');
    let cancelled = false;
    const gl = canvas.getContext('webgl', { antialias: true });
    if (!gl) {
      setLoadError('WebGL is unavailable');
      return;
    }
    try {
      const program = gl.createProgram();
      if (!program) throw new Error('Could not create WebGL program');
      gl.attachShader(program, shader(gl, gl.VERTEX_SHADER, VERT));
      gl.attachShader(program, shader(gl, gl.FRAGMENT_SHADER, FRAG));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        throw new Error(gl.getProgramInfoLog(program) || 'Shader link failed');
      }
      gl.useProgram(program);
      const buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
      const position = gl.getAttribLocation(program, 'a_pos');
      gl.enableVertexAttribArray(position);
      gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
      const texture = gl.createTexture();
      const maxTextureSize = gl.getParameter(gl.MAX_TEXTURE_SIZE) as number;
      const loadTexture = (source: string, allowFallback: boolean) => {
        const image = new Image();
        image.onload = () => {
          if (cancelled) return;
          if (allowFallback && fallbackUrl && image.naturalWidth > maxTextureSize) {
            loadTexture(fallbackUrl, false);
            return;
          }
          gl.bindTexture(gl.TEXTURE_2D, texture);
          gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 0);
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, image);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
          setReady(true);
        };
        image.onerror = () => {
          if (!cancelled && allowFallback && fallbackUrl) loadTexture(fallbackUrl, false);
          else if (!cancelled) setLoadError('Could not load the stitched panorama');
        };
        image.src = source;
      };
      loadTexture(imageUrl, Boolean(fallbackUrl));
      glRef.current = {
        gl,
        uniforms: {
          u_res: gl.getUniformLocation(program, 'u_res'),
          u_yaw: gl.getUniformLocation(program, 'u_yaw'),
          u_pitch: gl.getUniformLocation(program, 'u_pitch'),
          u_fov: gl.getUniformLocation(program, 'u_fov'),
        },
      };
    } catch (error) {
      setLoadError((error as Error).message);
    }
    return () => {
      cancelled = true;
      glRef.current = null;
    };
  }, [imageUrl, fallbackUrl]);

  useEffect(() => {
    const bundle = glRef.current;
    const canvas = canvasRef.current;
    if (!bundle || !canvas || !ready) return;
    const { gl, uniforms } = bundle;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const width = Math.max(1, Math.round(canvas.clientWidth * dpr));
    const height = Math.max(1, Math.round(canvas.clientHeight * dpr));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    gl.viewport(0, 0, width, height);
    gl.uniform2f(uniforms.u_res, width, height);
    gl.uniform1f(uniforms.u_yaw, camera.yaw);
    gl.uniform1f(uniforms.u_pitch, camera.pitch);
    gl.uniform1f(uniforms.u_fov, camera.fov);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }, [camera, ready]);

  useEffect(() => {
    const redraw = () => setCamera((current) => ({ ...current }));
    window.addEventListener('resize', redraw);
    return () => window.removeEventListener('resize', redraw);
  }, []);

  useEffect(() => {
    const node = viewerRef.current;
    if (!node) return undefined;
    const onWheel = (event: WheelEvent) => {
      if (event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      const factor = event.deltaY > 0 ? 1.08 : 0.92;
      setCamera((current) => ({ ...current, fov: Math.max(0.35, Math.min(1.65, current.fov * factor)) }));
    };
    node.addEventListener('wheel', onWheel, { passive: false });
    return () => node.removeEventListener('wheel', onWheel);
  }, []);

  return (
    <div
      ref={viewerRef}
      className="pano-viewer"
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        dragRef.current = { x: event.clientX, y: event.clientY, yaw: camera.yaw, pitch: camera.pitch };
      }}
      onPointerMove={(event) => {
        const drag = dragRef.current;
        if (!drag) return;
        const rect = event.currentTarget.getBoundingClientRect();
        const scale = camera.fov / Math.max(1, rect.height);
        setCamera((current) => ({
          ...current,
          yaw: drag.yaw - (event.clientX - drag.x) * scale,
          pitch: Math.max(-1.45, Math.min(1.45, drag.pitch + (event.clientY - drag.y) * scale)),
        }));
      }}
      onPointerUp={() => { dragRef.current = null; }}
      onPointerCancel={() => { dragRef.current = null; }}
    >
      <canvas ref={canvasRef} className="pano-canvas" />
      {!ready && !loadError && <div className="pano-loading">Loading panorama…</div>}
      {loadError && <div className="pano-loading">{loadError}</div>}
      {ready && <div className="pano-hint">drag to look · scroll to zoom</div>}
    </div>
  );
}
