import { useEffect, useRef, useState, useCallback } from 'react';
import { uploadIncidentEvidence } from '@/services/api/evidenceService';
import { evidenceTrace } from '@/utils/evidenceTrace';

interface UseIncidentRecorderProps {
  stream: MediaStream | null;
  videoRef: React.RefObject<HTMLVideoElement | null>;
  driverId?: string;
  isLiveFeedValid?: boolean;
  uploadAsDriver?: boolean;
  onUploadSuccess?: (incidentId: string) => void;
  onUploadError?: (error: Error) => void;
}

export type RecorderState = 'idle' | 'buffering' | 'recording_incident' | 'uploading' | 'error';

const SLICE_MS = 500;
const PRE_MS = 5000;
const POST_MS = 10000;
const DECODE_CONTEXT_MS = 5000;

interface Chunk {
  start: number;
  end: number;
  data: Blob;
}

interface Capture {
  id: string;
  triggeredAt: number;
  chunks: Chunk[];
  flushRequested: boolean;
  timer: number;
  fail: (cause: unknown) => void;
  upload: (blob: Blob, end: number) => Promise<void>;
}

interface RecordingSession {
  recorder: MediaRecorder;
  startedAt: number;
  lastChunkAt: number;
  firstChunk?: Chunk;
  rolling: Chunk[];
  captures: Map<string, Capture>;
  uploading: Set<string>;
  seen: Set<string>;
  failed: boolean;
}

function captureSnapshot(video: HTMLVideoElement | null): Promise<Blob | null> {
  if (!video || video.readyState < 2) return Promise.resolve(null);
  const canvas = document.createElement('canvas');
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  const context = canvas.getContext('2d');
  if (!context) return Promise.resolve(null);
  context.drawImage(video, 0, 0);
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85));
}

export function useIncidentRecorder({
  stream, videoRef, driverId = 'DRV-001', isLiveFeedValid = true,
  uploadAsDriver = false, onUploadSuccess, onUploadError,
}: UseIncidentRecorderProps) {
  const [recorderState, setRecorderState] = useState<RecorderState>('idle');
  const [activeIncidentId, setActiveIncidentId] = useState<string | null>(null);
  const [recordingSecondsLeft, setRecordingSecondsLeft] = useState(0);
  const [lastUploadedIncidentId, setLastUploadedIncidentId] = useState<string | null>(null);
  const sessionRef = useRef<RecordingSession | null>(null);

  const updateState = useCallback((session: RecordingSession) => {
    if (sessionRef.current !== session) return;
    const next = session.captures.values().next().value;
    setActiveIncidentId(next?.id ?? session.uploading.values().next().value ?? null);
    setRecordingSecondsLeft(next ? Math.max(0, Math.ceil((next.triggeredAt + POST_MS - performance.now()) / 1000)) : 0);
    setRecorderState(session.failed ? 'error' : next ? 'recording_incident' : session.uploading.size ? 'uploading' : 'buffering');
  }, []);

  useEffect(() => {
    if (!stream) {
      setRecorderState('idle');
      setActiveIncidentId(null);
      setRecordingSecondsLeft(0);
      return;
    }
    const tracks = stream.getVideoTracks().filter((track) => track.readyState === 'live');
    const supported = typeof MediaRecorder !== 'undefined';
    evidenceTrace('recorder_support', { activeTracks: tracks.length, supported });
    try {
      if (!supported || !tracks.length) throw new Error('MediaRecorder or an active video track is unavailable.');
      // Rolling slices use WebM. Arbitrarily splicing fragmented MP4 slices is unsafe.
      const mimeType = ['video/webm;codecs=vp8', 'video/webm;codecs=vp9', 'video/webm']
        .find((type) => MediaRecorder.isTypeSupported(type));
      if (!mimeType) throw new Error('This browser does not support WebM MediaRecorder. Use Chrome, Edge, or Firefox.');
      const options = { mimeType, videoBitsPerSecond: 1_500_000, videoKeyFrameIntervalDuration: 1000 };
      const recorder = new MediaRecorder(stream, options);
      const startedAt = performance.now();
      const session: RecordingSession = {
        recorder, startedAt, lastChunkAt: startedAt, rolling: [],
        captures: new Map(), uploading: new Set(), seen: new Set(), failed: false,
      };
      sessionRef.current = session;
      evidenceTrace('recorder_initialized', { mimeType: recorder.mimeType });
      const failCapture = (capture: Capture, cause: unknown) => {
        window.clearTimeout(capture.timer);
        session.captures.delete(capture.id);
        capture.fail(cause);
      };

      recorder.ondataavailable = ({ data }) => {
        if (sessionRef.current !== session) return;
        const end = performance.now();
        evidenceTrace('recorder_chunk', { bytes: data.size, pending: session.captures.size });
        if (data.size) {
          const chunk = { start: session.lastChunkAt, end, data };
          session.lastChunkAt = end;
          session.firstChunk ??= chunk;
          session.rolling.push(chunk);
          session.rolling = session.rolling.filter((item) => item.end >= end - PRE_MS - DECODE_CONTEXT_MS - SLICE_MS);
          for (const capture of session.captures.values()) capture.chunks.push(chunk);
        }
        for (const capture of session.captures.values()) {
          if (!capture.flushRequested || !data.size) continue;
          window.clearTimeout(capture.timer);
          session.captures.delete(capture.id);
          const parts = capture.chunks.map((chunk) => chunk.data);
          if (session.firstChunk && capture.chunks[0] !== session.firstChunk) parts.unshift(session.firstChunk.data);
          const blob = new Blob(parts, { type: recorder.mimeType });
          if (!capture.chunks.length || !blob.size) {
            capture.fail(new Error('MediaRecorder produced an empty incident clip.'));
            continue;
          }
          session.uploading.add(capture.id);
          evidenceTrace('clip_ready', { incidentId: capture.id, bytes: blob.size, chunks: capture.chunks.length });
          void capture.upload(blob, end).finally(() => {
            session.uploading.delete(capture.id);
            updateState(session);
          });
        }
        updateState(session);
      };
      const recorderFailed = (error: Error) => {
        session.failed = true;
        evidenceTrace('recorder_failed', { error: error.message });
        for (const capture of session.captures.values()) failCapture(capture, error);
        updateState(session);
      };
      recorder.onerror = (event) => {
        recorderFailed((event as Event & { error?: DOMException }).error ?? new Error('MediaRecorder reported an error.'));
      };
      recorder.onstop = () => {
        evidenceTrace('recorder_stopped');
        if (sessionRef.current === session) recorderFailed(new Error('The camera recorder stopped before evidence finished.'));
      };

      recorder.start(SLICE_MS);
      evidenceTrace('rolling_buffer_started', { sliceMs: SLICE_MS });
      setRecorderState('buffering');
      const tick = window.setInterval(() => {
        if (session.captures.size) updateState(session);
      }, 500);
      return () => {
        sessionRef.current = null;
        window.clearInterval(tick);
        for (const capture of session.captures.values()) {
          failCapture(capture, new Error('Camera closed before this incident clip finished.'));
        }
        if (recorder.state !== 'inactive') recorder.stop();
      };
    } catch (cause) {
      sessionRef.current = null;
      evidenceTrace('recorder_init_failed', { error: String(cause) });
      setRecorderState('error');
    }
  }, [stream, updateState]);

  const triggerIncidentRecording = useCallback((incidentId: string, eventDriverId?: string) => {
    const session = sessionRef.current;
    evidenceTrace('clip_triggered', { incidentId, recorderState: session?.recorder.state, bufferedChunks: session?.rolling.length ?? 0 });
    const fail = (cause: unknown) => {
      const message = cause instanceof Error ? cause.message : String(cause);
      evidenceTrace('clip_failed', { incidentId, error: message });
      onUploadError?.(new Error(`Evidence for ${incidentId}: ${message}`));
    };
    if (session?.seen.has(incidentId)) return;
    if (eventDriverId && eventDriverId !== driverId) return fail(new Error('Incident does not belong to this camera session.'));
    if (!isLiveFeedValid || !session || session.failed || session.recorder.state !== 'recording') {
      return fail(new Error('The live camera recorder is unavailable.'));
    }

    const triggeredAt = performance.now();
    const pre = session.rolling.filter((chunk) => chunk.end > triggeredAt - PRE_MS);
    const start = pre[0]?.start ?? triggeredAt;
    // The decoder may need a keyframe before the visible five-second window.
    const chunks = session.rolling.filter((chunk) => chunk.end > start - DECODE_CONTEXT_MS);
    const wallTime = new Date().toISOString();
    const snapshot = Promise.resolve().then(() => captureSnapshot(videoRef.current)).catch((cause) => {
      evidenceTrace('snapshot_failed', { incidentId, error: String(cause) });
      return null; // Server extracts a still from this same clip if needed.
    });
    session.seen.add(incidentId);
    const capture: Capture = {
      id: incidentId, triggeredAt, chunks, flushRequested: false,
      timer: 0, fail,
      upload: async (blob, end) => {
        try {
          // The first WebM slice also carries initialization. Trim its old picture frames
          // using the capture's offset in the original recorder timeline.
          const trimBefore = Math.max(0, (start - session.startedAt) / 1000);
          const evidence = await uploadIncidentEvidence(
            incidentId, blob, await snapshot ?? undefined,
            Math.min(PRE_MS, triggeredAt - start) / 1000, (end - triggeredAt) / 1000,
            wallTime, uploadAsDriver, trimBefore,
          );
          if (evidence.status !== 'available') throw new Error(evidence.errorMessage ?? 'The server could not prepare the incident video.');
          evidenceTrace('clip_available', { incidentId, evidenceId: evidence.id });
          setLastUploadedIncidentId(incidentId);
          onUploadSuccess?.(incidentId);
        } catch (cause) {
          fail(cause);
        }
      },
    };
    session.captures.set(incidentId, capture);
    capture.timer = window.setTimeout(() => {
      capture.flushRequested = true;
      evidenceTrace('clip_flush_requested', { incidentId });
      try {
        session.recorder.requestData();
        capture.timer = window.setTimeout(() => {
          session.captures.delete(incidentId);
          fail(new Error('MediaRecorder did not produce the final video chunk.'));
          updateState(session);
        }, 2500);
      } catch (cause) {
        session.captures.delete(incidentId);
        fail(cause);
        updateState(session);
      }
    }, POST_MS);
    evidenceTrace('post_event_started', { incidentId, bufferedChunks: pre.length, overlapping: session.captures.size, postMs: POST_MS });
    updateState(session);
  }, [driverId, isLiveFeedValid, onUploadError, onUploadSuccess, updateState, uploadAsDriver, videoRef]);

  return { recorderState, activeIncidentId, recordingSecondsLeft, lastUploadedIncidentId, triggerIncidentRecording };
}

