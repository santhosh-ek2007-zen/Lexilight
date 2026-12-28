import { useEffect, useState } from 'react';
import { api, ApiError } from '../api/client';
import type {
  CaseResponseResult,
  ChapterReaderPayload,
  ProcessingJob,
  RecallAttemptResult,
  VocabularyLookupResult,
} from '../types/api';

interface ReaderViewProps {
  token: string;
  bookId: string;
  chapterId: string;
  triggerGenerationOnMount: boolean;
  onBackToChapters: () => void;
}

const STAGE_LABELS: Record<string, string> = {
  pending: 'Queued in Celery worker…',
  queued: 'Queued for processing…',
  waiting_for_previous_chapter: 'Waiting for preceding chapter to finish…',
  extracting_chapter: 'Extracting chapter text & page anchors…',
  extracting_lessons: 'Extracting key lessons with source quotes…',
  verifying_lessons: 'Verifying quotes & author meaning…',
  generating_story: 'Writing & validating story episode…',
  generating_learning_pack: 'Generating active recall & case study…',
  completed: 'Completed',
  awaiting_review: 'Awaiting review — verified lessons ready',
  failed: 'Failed',
  timeout: 'Timed out',
};

function isJobActive(status: string | undefined): boolean {
  return status === 'pending' || status === 'processing' || status === 'queued' || status === 'running';
}

export function ReaderView({
  token,
  bookId,
  chapterId,
  triggerGenerationOnMount,
  onBackToChapters,
}: ReaderViewProps) {
  const [reader, setReader] = useState<ChapterReaderPayload | null>(null);
  const [job, setJob] = useState<ProcessingJob | null>(null);
  const [scheduledCount, setScheduledCount] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'story' | 'lessons' | 'practice'>('story');
  const [progressSavedMsg, setProgressSavedMsg] = useState<string | null>(null);
  const [completed, setCompleted] = useState(false);

  const [recallAnswers, setRecallAnswers] = useState<Record<string, string>>({});
  const [recallResults, setRecallResults] = useState<Record<string, RecallAttemptResult>>({});
  const [recallSubmitting, setRecallSubmitting] = useState<Record<string, boolean>>({});
  const [caseAnswer, setCaseAnswer] = useState('');
  const [caseResult, setCaseResult] = useState<CaseResponseResult | null>(null);
  const [caseSubmitting, setCaseSubmitting] = useState(false);

  const [vocabLoading, setVocabLoading] = useState(false);
  const [vocabResult, setVocabResult] = useState<VocabularyLookupResult | null>(null);
  const [vocabError, setVocabError] = useState<string | null>(null);

  async function loadReaderData() {
    setError(null);
    const payload = await api.getChapterReader(token, bookId, chapterId);
    setReader(payload);
    setCompleted(payload.reading_progress?.completed ?? false);
    if (!payload.episode && payload.fallback) {
      setActiveTab('lessons');
    } else if (payload.episode) {
      setActiveTab('story');
    }
  }

  useEffect(() => {
    let cancelled = false;
    let pollTimer: number | undefined;

    async function init() {
      setLoading(true);
      setError(null);
      try {
        const opened = await api.openChapter(token, bookId, chapterId, {
          force_regenerate: triggerGenerationOnMount,
        });
        if (cancelled) return;

        setReader(opened.reader);
        setCompleted(opened.reader.reading_progress?.completed ?? false);
        setScheduledCount(opened.scheduled_jobs.length);
        const activeOrLessonJob = opened.active_job ?? opened.lesson_job;
        setJob(activeOrLessonJob);

        if (!opened.reader.episode && (opened.reader.fallback || opened.reader.verified_lessons.length > 0)) {
          setActiveTab('lessons');
        } else if (opened.reader.episode) {
          setActiveTab('story');
        }

        const hasImmediateContent =
          Boolean(opened.reader.episode) ||
          Boolean(opened.reader.fallback) ||
          opened.reader.verified_lessons.length > 0;

        if (!isJobActive(activeOrLessonJob?.status)) {
          setLoading(false);
          return;
        }

        if (hasImmediateContent) {
          setLoading(false);
        }

        const poll = async () => {
          if (cancelled) return;
          try {
            const current = await api.getChapterStatus(token, bookId, chapterId);
            if (cancelled) return;
            setJob(current);
            if (isJobActive(current.status)) {
              // Refresh reader periodically in case verified lessons arrive before story completes
              try {
                const latestReader = await api.getChapterReader(token, bookId, chapterId);
                if (!cancelled && latestReader.verified_lessons.length > 0) {
                  setReader(latestReader);
                  setLoading(false);
                }
              } catch {
                // Ignore transient reader fetch while still processing
              }
              pollTimer = window.setTimeout(poll, 1500);
            } else if (current.status === 'failed') {
              setError(current.error_message || 'Chapter processing failed.');
              setLoading(false);
            } else {
              await loadReaderData();
              if (!cancelled) setLoading(false);
            }
          } catch (err) {
            if (!cancelled) {
              setError(err instanceof ApiError ? err.message : 'Status check failed.');
              setLoading(false);
            }
          }
        };

        pollTimer = window.setTimeout(poll, 800);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : 'Failed to load chapter.');
          setLoading(false);
        }
      }
    }

    init();
    return () => {
      cancelled = true;
      if (pollTimer) window.clearTimeout(pollTimer);
    };
  }, [token, bookId, chapterId, triggerGenerationOnMount]);

  async function handleSaveProgress(markCompleted: boolean) {
    if (!reader) return;
    const mode = reader.episode && activeTab === 'story' ? 'story' : 'fallback_lessons';
    const scrollPos = Math.min(
      1,
      Math.max(
        0,
        window.scrollY / Math.max(1, document.documentElement.scrollHeight - window.innerHeight),
      ),
    );
    try {
      const saved = await api.saveReadingProgress(
        token,
        bookId,
        chapterId,
        mode,
        Number(scrollPos.toFixed(3)),
        markCompleted,
      );
      setCompleted(saved.completed);
      setProgressSavedMsg(
        saved.completed ? 'Chapter marked complete.' : 'Reading progress saved.',
      );
      window.setTimeout(() => setProgressSavedMsg(null), 3000);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to save progress.');
    }
  }

  async function handleRetryGeneration() {
    setLoading(true);
    setError(null);
    try {
      const started = await api.generateEpisode(token, bookId, chapterId, true);
      setJob(started);
      const poll = async () => {
        const current = await api.getChapterStatus(token, bookId, chapterId);
        setJob(current);
        if (isJobActive(current.status)) {
          window.setTimeout(poll, 1500);
        } else if (current.status === 'failed') {
          setError(current.error_message || 'Chapter processing failed.');
          setLoading(false);
        } else {
          await loadReaderData();
          setLoading(false);
        }
      };
      window.setTimeout(poll, 1000);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to start generation.');
      setLoading(false);
    }
  }

  async function handleRecallSubmit(questionId: string) {
    const answer = (recallAnswers[questionId] || '').trim();
    if (!answer) return;
    setRecallSubmitting((prev) => ({ ...prev, [questionId]: true }));
    try {
      const res = await api.submitRecallAttempt(token, bookId, chapterId, questionId, answer);
      setRecallResults((prev) => ({ ...prev, [questionId]: res }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to evaluate answer.');
    } finally {
      setRecallSubmitting((prev) => ({ ...prev, [questionId]: false }));
    }
  }

  async function handleCaseSubmit(caseStudyId: string) {
    if (!caseAnswer.trim()) return;
    setCaseSubmitting(true);
    try {
      const res = await api.submitCaseResponse(
        token,
        bookId,
        chapterId,
        caseStudyId,
        caseAnswer.trim(),
      );
      setCaseResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to evaluate case response.');
    } finally {
      setCaseSubmitting(false);
    }
  }

  async function handleWordSelect(word: string, paragraph: string, wordPosition: number) {
    const cleaned = word.replace(/^[^\w]+|[^\w]+$/g, '');
    if (!cleaned) return;
    setVocabLoading(true);
    setVocabError(null);
    try {
      const res = await api.lookupVocabulary(
        token,
        bookId,
        chapterId,
        cleaned,
        paragraph,
        wordPosition,
      );
      setVocabResult(res);
    } catch (err) {
      setVocabError(err instanceof ApiError ? err.message : 'Vocabulary lookup failed.');
    } finally {
      setVocabLoading(false);
    }
  }

  function renderSelectableParagraph(para: string, key: string | number) {
    const tokens = para.split(/(\s+)/);
    let wordIndex = 0;
    return (
      <p key={key}>
        {tokens.map((tok, i) => {
          if (/^\s+$/.test(tok) || !tok) {
            return <span key={i}>{tok}</span>;
          }
          const pos = wordIndex++;
          return (
            <span
              key={i}
              className="vocab-word"
              title="Click for contextual meaning"
              onClick={() => handleWordSelect(tok, para, pos)}
            >
              {tok}
            </span>
          );
        })}
      </p>
    );
  }

  if (loading) {
    const stageText =
      (job?.current_stage && STAGE_LABELS[job.current_stage]) ||
      'Preparing your chapter…';
    return (
      <section className="reader-shell">
        <div className="reader-topbar">
          <button type="button" className="btn-secondary" onClick={onBackToChapters}>
            ← Chapters
          </button>
        </div>
        <div className="card processing-card" role="status" aria-live="polite">
          <div className="spinner" aria-hidden="true" />
          <h2>Generating Chapter Experience</h2>
          <p className="muted">{stageText}</p>
          {job && (
            <p className="spend-line">
              Job status: <strong>{job.status}</strong>
              {job.retry_count > 0 && ` · Retry ${job.retry_count}/${job.max_retries}`}
              {scheduledCount > 1 && ` · ${scheduledCount} chapters scheduled in sequence`}
            </p>
          )}
        </div>
      </section>
    );
  }

  if (error && !reader) {
    return (
      <section className="reader-shell">
        <div className="reader-topbar">
          <button type="button" className="btn-secondary" onClick={onBackToChapters}>
            ← Chapters
          </button>
        </div>
        <div className="card error-card" role="alert">
          <h2>Unable to load chapter</h2>
          <p>{error}</p>
          <button type="button" className="btn-primary" onClick={handleRetryGeneration}>
            Retry Generation
          </button>
        </div>
      </section>
    );
  }

  if (!reader) return null;

  const hasStory = Boolean(reader.episode);
  const lessonsToDisplay = reader.episode?.verified_lessons ?? reader.fallback?.verified_lessons ?? reader.verified_lessons;

  return (
    <section className="reader-shell">
      <header className="reader-topbar">
        <button type="button" className="btn-secondary" onClick={onBackToChapters}>
          ← Chapters
        </button>
        <div className="reader-context">
          <span className="eyebrow">{reader.book_title}</span>
          <h1>
            Chapter {reader.chapter_index}: {reader.chapter_title}
          </h1>
          <span className="muted">
            Pages {reader.start_page}–{reader.end_page}
          </span>
        </div>
        <div className="reader-progress-actions">
          <button
            type="button"
            className="btn-secondary"
            onClick={() => handleSaveProgress(completed)}
          >
            Save Position
          </button>
          <button
            type="button"
            className={completed ? 'btn-success' : 'btn-primary'}
            onClick={() => handleSaveProgress(!completed)}
          >
            {completed ? '✓ Completed' : 'Mark Complete'}
          </button>
        </div>
      </header>

      {progressSavedMsg && (
        <div className="alert alert-success" role="status">
          {progressSavedMsg}
        </div>
      )}

      {error && (
        <div className="alert alert-error" role="alert">
          {error}
        </div>
      )}

      {job && isJobActive(job.status) && (
        <div className="alert alert-warning" role="status" aria-live="polite">
          <strong>Background Story Pipeline ({job.status}):</strong>{' '}
          {(job.current_stage && STAGE_LABELS[job.current_stage]) || 'Processing…'}
          {job.retry_count > 0 && ` (Retry ${job.retry_count}/${job.max_retries})`}
          {scheduledCount > 1 && ` · ${scheduledCount} chapters queued in order`}
        </div>
      )}

      {!hasStory && reader.fallback && (
        <div className="alert alert-warning" role="status">
          <strong>Story Unavailable — Verified Lesson Fallback Active:</strong>{' '}
          {reader.fallback.message} (Preserved Story Bible state v
          {reader.fallback.preserved_state_version})
        </div>
      )}

      <div className="reader-tabs" role="tablist" aria-label="Chapter reading modes">
        {hasStory && (
          <button
            type="button"
            role="tab"
            id="tab-story"
            aria-selected={activeTab === 'story'}
            className={activeTab === 'story' ? 'tab-btn active' : 'tab-btn'}
            onClick={() => setActiveTab('story')}
          >
            Story Episode
          </button>
        )}
        <button
          type="button"
          role="tab"
          id="tab-lessons"
          aria-selected={activeTab === 'lessons'}
          className={activeTab === 'lessons' ? 'tab-btn active' : 'tab-btn'}
          onClick={() => setActiveTab('lessons')}
        >
          Verified Lessons ({lessonsToDisplay.length})
        </button>
        {reader.learning_pack && (
          <button
            type="button"
            role="tab"
            id="tab-practice"
            aria-selected={activeTab === 'practice'}
            className={activeTab === 'practice' ? 'tab-btn active' : 'tab-btn'}
            onClick={() => setActiveTab('practice')}
          >
            Recall & Case Study
          </button>
        )}
      </div>

      {hasStory && reader.episode && (
        <div
          role="tabpanel"
          aria-labelledby="tab-story"
          hidden={activeTab !== 'story'}
        >
          <article className="story-paper">
            <div className="story-meta">
              <span className="pill">Episode {reader.episode.chapter_index}</span>
              {reader.episode.state_version_after !== null && (
                <span className="muted">
                  Story Bible State v{reader.episode.state_version_after}
                </span>
              )}
            </div>
            <h2 className="story-title">{reader.episode.episode_title}</h2>
            <p className="muted" style={{ fontSize: '0.85rem', marginBottom: '0.75rem' }}>
              Tip: Click any word in the story to see its contextual meaning.
            </p>
            {(vocabLoading || vocabResult || vocabError) && (
              <aside className="vocab-popover" aria-live="polite">
                <div className="vocab-popover-header">
                  <strong>
                    {vocabLoading
                      ? 'Looking up contextual meaning…'
                      : vocabResult
                        ? `${vocabResult.word} (${vocabResult.part_of_speech})`
                        : 'Vocabulary Lookup'}
                  </strong>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => {
                      setVocabResult(null);
                      setVocabError(null);
                    }}
                  >
                    Close
                  </button>
                </div>
                {vocabError && <p className="error-text">{vocabError}</p>}
                {vocabResult && !vocabLoading && (
                  <>
                    <p>
                      <strong>Definition:</strong> {vocabResult.concise_definition}
                    </p>
                    <p>
                      <strong>In this paragraph:</strong> {vocabResult.contextual_explanation}
                    </p>
                    <span className="muted" style={{ fontSize: '0.78rem' }}>
                      {vocabResult.cache_hit ? 'Cached (Redis)' : 'Fresh from Sarvam'} · pos{' '}
                      {vocabResult.word_position} · {vocabResult.model_version}
                    </span>
                  </>
                )}
              </aside>
            )}
            <div className="story-prose">
              {reader.episode.narrative_text
                .split(/\n\n+/)
                .filter((p) => p.trim())
                .map((para, idx) => renderSelectableParagraph(para, idx))}
            </div>

            {reader.episode.lesson_links.length > 0 && (
              <aside className="lesson-woven-panel" aria-label="Lessons woven into this story">
                <h3>How Lessons Were Woven Into This Story</h3>
                <ul className="woven-list">
                  {reader.episode.lesson_links.map((link) => (
                    <li key={link.lesson_id} className="woven-item">
                      <strong>{link.concept}</strong>
                      <p>{link.how_lesson_is_taught}</p>
                      <blockquote>“{link.story_passage}”</blockquote>
                      <p className="muted">
                        Book source (p. {link.source_pages.join(', ')}): “{link.source_quote}”
                      </p>
                    </li>
                  ))}
                </ul>
              </aside>
            )}
          </article>
        </div>
      )}

      <div
        role="tabpanel"
        aria-labelledby="tab-lessons"
        hidden={activeTab !== 'lessons'}
      >
        <div className="lessons-grid">
          {lessonsToDisplay.map((lesson) => (
            <article key={lesson.id} className="card lesson-card">
              <div className="lesson-card-header">
                <span className="pill">{lesson.importance}</span>
                <span className="muted">Pages {lesson.source_pages.join(', ')}</span>
              </div>
              <h3>{lesson.concept}</h3>
              <p>{lesson.explanation}</p>
              <blockquote className="source-quote">
                “{lesson.source_quote}”
              </blockquote>
            </article>
          ))}
        </div>
      </div>

      {reader.learning_pack && (
        <div
          role="tabpanel"
          aria-labelledby="tab-practice"
          hidden={activeTab !== 'practice'}
        >
          <div className="practice-stack">
            <section className="card">
              <h2>Active Recall Questions</h2>
              <div className="recall-list">
                {reader.learning_pack.recall_questions.map((q, idx) => (
                  <div key={q.id} className="recall-item">
                    <div className="lesson-card-header">
                      <span className="pill">{q.difficulty}</span>
                      <span className="muted">Question {idx + 1}</span>
                    </div>
                    <p className="recall-question">{q.question}</p>
                    <textarea
                      rows={3}
                      aria-label={`Answer for question ${idx + 1}`}
                      placeholder="Write your recall response…"
                      value={recallAnswers[q.id] || ''}
                      onChange={(e) =>
                        setRecallAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                      }
                    />
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={Boolean(recallSubmitting[q.id])}
                      onClick={() => handleRecallSubmit(q.id)}
                    >
                      {recallSubmitting[q.id] ? 'Evaluating…' : 'Check Understanding'}
                    </button>
                    {recallResults[q.id] && (
                      <div className="feedback-box">
                        <div className="lesson-card-header">
                          <strong>
                            {recallResults[q.id].is_correct ? 'Understood' : 'Needs Review'}
                          </strong>
                          {recallResults[q.id].score !== null && (
                            <span className="pill">
                              Score: {Math.round((recallResults[q.id].score ?? 0) * 100)}%
                            </span>
                          )}
                        </div>
                        <p>{recallResults[q.id].feedback}</p>
                        {recallResults[q.id].strengths.length > 0 && (
                          <p>
                            <strong>Strengths:</strong> {recallResults[q.id].strengths.join('; ')}
                          </p>
                        )}
                        {recallResults[q.id].missing_points.length > 0 && (
                          <p>
                            <strong>Key points to revisit:</strong>{' '}
                            {recallResults[q.id].missing_points.join('; ')}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>

            {reader.learning_pack.case_study && (
              <section className="card">
                <h2>Practical Case Study: {reader.learning_pack.case_study.title}</h2>
                <p>{reader.learning_pack.case_study.scenario}</p>
                <p className="recall-question">
                  {reader.learning_pack.case_study.challenge_question}
                </p>
                <textarea
                  rows={4}
                  aria-label="Your case study response"
                  placeholder="Apply the chapter's principles to this scenario…"
                  value={caseAnswer}
                  onChange={(e) => setCaseAnswer(e.target.value)}
                />
                <button
                  type="button"
                  className="btn-primary"
                  disabled={caseSubmitting}
                  onClick={() =>
                    handleCaseSubmit(reader.learning_pack!.case_study!.id)
                  }
                >
                  {caseSubmitting ? 'Evaluating Decision…' : 'Submit Case Response'}
                </button>
                {caseResult && (
                  <div className="feedback-box">
                    <div className="lesson-card-header">
                      <strong>Explanatory Feedback</strong>
                      {caseResult.score !== null && (
                        <span className="pill">
                          Score: {Math.round((caseResult.score ?? 0) * 100)}%
                        </span>
                      )}
                    </div>
                    <p>{caseResult.ai_feedback}</p>
                    {caseResult.principles_applied.length > 0 && (
                      <p>
                        <strong>Principles applied:</strong>{' '}
                        {caseResult.principles_applied.join(', ')}
                      </p>
                    )}
                    {caseResult.missed_principles.length > 0 && (
                      <p>
                        <strong>Principles to strengthen:</strong>{' '}
                        {caseResult.missed_principles.join(', ')}
                      </p>
                    )}
                  </div>
                )}
              </section>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
