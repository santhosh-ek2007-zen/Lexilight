import { useEffect, useRef, useState } from 'react';
import { api } from '../api/client';
import type { VoiceTeachBackAttempt } from '../types/api';

const MAX_DURATION_SECONDS = 300; // 5 minutes
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024; // 10 MB

interface VoiceTeachBackProps {
  token: string;
  bookId: string;
  chapterId: string;
  chapterTitle: string;
}

function formatDuration(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

export function VoiceTeachBack({
  token,
  bookId,
  chapterId,
  chapterTitle,
}: VoiceTeachBackProps) {
  const [recording, setRecording] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [audioBlob, setAudioBlob] = useState<Blob | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [recordedDuration, setRecordedDuration] = useState<number>(0);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [permissionDenied, setPermissionDenied] = useState(false);

  const [latestResult, setLatestResult] = useState<VoiceTeachBackAttempt | null>(null);
  const [history, setHistory] = useState<VoiceTeachBackAttempt[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const timerRef = useRef<number | null>(null);
  const startedAtRef = useRef<number>(0);

  useEffect(() => {
    let active = true;
    setLoadingHistory(true);
    api
      .listVoiceTeachBackHistory(token, bookId, chapterId)
      .then((items) => {
        if (active) setHistory(items);
      })
      .catch(() => {
        // Non-blocking: optional feature
      })
      .finally(() => {
        if (active) setLoadingHistory(false);
      });
    return () => {
      active = false;
    };
  }, [token, bookId, chapterId]);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearInterval(timerRef.current);
      if (audioUrl) URL.revokeObjectURL(audioUrl);
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((track) => track.stop());
      }
    };
  }, [audioUrl]);

  const stopTracks = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
  };

  const stopRecording = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== 'inactive') {
      recorder.stop();
    }
    setRecording(false);
  };

  const startRecording = async () => {
    setError(null);
    setPermissionDenied(false);

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setError('Audio recording is not supported in this browser.');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : MediaRecorder.isTypeSupported('audio/webm')
          ? 'audio/webm'
          : '';

      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);

      chunksRef.current = [];
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event: BlobEvent) => {
        if (event.data && event.data.size > 0) {
          chunksRef.current.push(event.data);
        }
      };

      recorder.onstop = () => {
        const finalType = recorder.mimeType || 'audio/webm';
        const blob = new Blob(chunksRef.current, { type: finalType });
        const duration = Math.max(1, (Date.now() - startedAtRef.current) / 1000);
        stopTracks();

        if (blob.size > MAX_UPLOAD_BYTES) {
          setError('Recording exceeds the 10 MB upload limit. Please record a shorter explanation.');
          return;
        }

        if (audioUrl) URL.revokeObjectURL(audioUrl);
        setAudioBlob(blob);
        setAudioUrl(URL.createObjectURL(blob));
        setRecordedDuration(duration);
      };

      startedAtRef.current = Date.now();
      setElapsedSeconds(0);
      setAudioBlob(null);
      if (audioUrl) {
        URL.revokeObjectURL(audioUrl);
        setAudioUrl(null);
      }

      recorder.start();
      setRecording(true);

      timerRef.current = window.setInterval(() => {
        const secs = (Date.now() - startedAtRef.current) / 1000;
        setElapsedSeconds(secs);
        if (secs >= MAX_DURATION_SECONDS) {
          stopRecording();
        }
      }, 250);
    } catch (err) {
      stopTracks();
      const name = err instanceof Error ? err.name : '';
      if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
        setPermissionDenied(true);
        setError(
          'Microphone permission was denied. Please allow microphone access in your browser settings and try again.',
        );
      } else {
        setError(err instanceof Error ? err.message : 'Could not start audio recording.');
      }
    }
  };

  const discardRecording = () => {
    if (audioUrl) URL.revokeObjectURL(audioUrl);
    setAudioBlob(null);
    setAudioUrl(null);
    setRecordedDuration(0);
    setError(null);
  };

  const handleUploadAndEvaluate = async () => {
    if (!audioBlob) return;
    setUploading(true);
    setError(null);
    try {
      const ext = audioBlob.type.includes('wav')
        ? 'wav'
        : audioBlob.type.includes('ogg')
          ? 'ogg'
          : audioBlob.type.includes('mp4')
            ? 'm4a'
            : 'webm';
      const result = await api.submitVoiceTeachBack(
        token,
        bookId,
        chapterId,
        audioBlob,
        `teach-back.${ext}`,
        recordedDuration,
      );
      setLatestResult(result);
      setHistory((prev) => [result, ...prev]);
      discardRecording();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to transcribe or evaluate your recording.',
      );
    } finally {
      setUploading(false);
    }
  };

  const handleDeleteAttempt = async (attemptId: string) => {
    try {
      await api.deleteVoiceTeachBackAttempt(token, bookId, chapterId, attemptId);
      setHistory((prev) => prev.filter((item) => item.id !== attemptId));
      if (latestResult?.id === attemptId) setLatestResult(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete attempt.');
    }
  };

  const handleDeleteAudio = async (attemptId: string) => {
    try {
      const updated = await api.deleteVoiceTeachBackAudio(token, bookId, chapterId, attemptId);
      setHistory((prev) => prev.map((item) => (item.id === attemptId ? updated : item)));
      if (latestResult?.id === attemptId) setLatestResult(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete retained audio.');
    }
  };

  return (
    <section className="card" style={{ marginTop: '1.5rem' }}>
      <div className="row-between" style={{ alignItems: 'flex-start', gap: '1rem' }}>
        <div>
          <h3 style={{ margin: 0 }}>Voice Teach It Back</h3>
          <p className="muted small" style={{ margin: '0.25rem 0 0' }}>
            Explain <strong>{chapterTitle}</strong> in your own words. You do not need to match the
            author&apos;s exact wording — feedback is grounded in the chapter&apos;s verified lessons.
          </p>
        </div>
        <span className="badge subtle">Optional · Max 5:00 / 10 MB</span>
      </div>

      <div style={{ marginTop: '1rem', display: 'flex', flexWrap: 'wrap', gap: '0.75rem', alignItems: 'center' }}>
        {!recording ? (
          <button
            type="button"
            className="btn-primary"
            onClick={startRecording}
            disabled={uploading}
          >
            {audioBlob ? 'Record Again' : 'Start Recording'}
          </button>
        ) : (
          <button type="button" className="btn-danger" onClick={stopRecording}>
            Stop Recording ({formatDuration(elapsedSeconds)} / {formatDuration(MAX_DURATION_SECONDS)})
          </button>
        )}

        {audioBlob && !recording && (
          <>
            <button
              type="button"
              className="btn-primary"
              onClick={handleUploadAndEvaluate}
              disabled={uploading}
            >
              {uploading ? 'Transcribing & Evaluating…' : 'Submit for Feedback'}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={discardRecording}
              disabled={uploading}
            >
              Discard
            </button>
          </>
        )}
      </div>

      {audioUrl && !recording && (
        <div style={{ marginTop: '0.75rem' }}>
          <audio controls src={audioUrl} style={{ width: '100%' }} />
          <p className="muted small" style={{ margin: '0.25rem 0 0' }}>
            Preview ({formatDuration(recordedDuration)} · {(audioBlob?.size ? audioBlob.size / 1024 : 0).toFixed(0)} KB).
            Audio is securely uploaded for transcription and deleted according to the retention policy.
          </p>
        </div>
      )}

      {error && (
        <div className="alert error" style={{ marginTop: '0.75rem' }}>
          {error}
          {permissionDenied && (
            <p className="small" style={{ margin: '0.25rem 0 0' }}>
              Tip: Click the lock/camera icon in your browser address bar to enable microphone access.
            </p>
          )}
        </div>
      )}

      {latestResult && (
        <div className="card" style={{ marginTop: '1rem', borderLeft: '3px solid var(--accent, #6366f1)' }}>
          <div className="row-between">
            <h4 style={{ margin: 0 }}>Latest Feedback</h4>
            <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
              {latestResult.detected_language && (
                <span className="badge subtle">Language: {latestResult.detected_language}</span>
              )}
              {latestResult.score !== null && (
                <span className="badge">Score: {Math.round(latestResult.score * 100)}%</span>
              )}
            </div>
          </div>

          {latestResult.overall_summary && (
            <p style={{ marginTop: '0.5rem' }}>{latestResult.overall_summary}</p>
          )}

          <div className="small" style={{ marginTop: '0.5rem', opacity: 0.9 }}>
            <strong>Transcript:</strong> {latestResult.transcript}
          </div>

          {latestResult.correctly_explained.length > 0 && (
            <div style={{ marginTop: '0.75rem' }}>
              <strong>What you understood</strong>
              <ul>
                {latestResult.correctly_explained.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          {latestResult.missing_concepts.length > 0 && (
            <div style={{ marginTop: '0.75rem' }}>
              <strong>What was missed</strong>
              <ul>
                {latestResult.missing_concepts.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          {(latestResult.misunderstandings.length > 0 ||
            latestResult.incorrect_interpretations.length > 0) && (
            <div style={{ marginTop: '0.75rem' }}>
              <strong>What was misunderstood</strong>
              <ul>
                {[...latestResult.misunderstandings, ...latestResult.incorrect_interpretations].map(
                  (item, i) => (
                    <li key={i}>{item}</li>
                  ),
                )}
              </ul>
            </div>
          )}

          {latestResult.practical_understanding && (
            <div style={{ marginTop: '0.75rem' }}>
              <strong>Practical understanding:</strong> {latestResult.practical_understanding}
            </div>
          )}

          {latestResult.suggestions_for_improvement.length > 0 && (
            <div style={{ marginTop: '0.75rem' }}>
              <strong>Suggestions for improvement</strong>
              <ul>
                {latestResult.suggestions_for_improvement.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            </div>
          )}

          {latestResult.recommended_revision.length > 0 && (
            <div style={{ marginTop: '0.75rem' }}>
              <strong>Recommended revision</strong>
              <ul>
                {latestResult.recommended_revision.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {!loadingHistory && history.length > 0 && (
        <div style={{ marginTop: '1.25rem' }}>
          <h4 style={{ margin: '0 0 0.5rem' }}>Teach-It-Back History ({history.length})</h4>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
            {history.map((item) => (
              <div
                key={item.id}
                className="card"
                style={{ padding: '0.75rem', fontSize: '0.9rem' }}
              >
                <div className="row-between" style={{ gap: '0.5rem' }}>
                  <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
                    <span>{new Date(item.created_at).toLocaleString()}</span>
                    {item.score !== null && (
                      <span className="badge subtle">{Math.round(item.score * 100)}%</span>
                    )}
                    {item.detected_language && (
                      <span className="badge subtle">{item.detected_language}</span>
                    )}
                    <span className="muted small">
                      {item.audio_retained ? 'Audio retained' : 'Audio deleted'}
                    </span>
                  </div>
                  <div style={{ display: 'flex', gap: '0.4rem' }}>
                    {item.audio_retained && (
                      <button
                        type="button"
                        className="btn-secondary small"
                        onClick={() => handleDeleteAudio(item.id)}
                      >
                        Delete Audio
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn-secondary small"
                      onClick={() => handleDeleteAttempt(item.id)}
                    >
                      Delete
                    </button>
                  </div>
                </div>
                <p className="muted small" style={{ margin: '0.35rem 0 0' }}>
                  {item.overall_summary || item.transcript.slice(0, 180)}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
