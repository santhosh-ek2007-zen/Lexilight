import { useEffect, useState } from 'react';
import { api, ApiError } from '../api/client';
import type {
  LearningProgress,
  ReviewSchedule,
  ReviewSituation,
  ReviewSubmitResponse,
} from '../types/api';

interface LearningDashboardProps {
  token: string;
  onBack: () => void;
}

export function LearningDashboard({ token, onBack }: LearningDashboardProps) {
  const [progress, setProgress] = useState<LearningProgress | null>(null);
  const [reviews, setReviews] = useState<ReviewSchedule[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [activeSituation, setActiveSituation] = useState<ReviewSituation | null>(null);
  const [reviewAnswer, setReviewAnswer] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitResult, setSubmitResult] = useState<ReviewSubmitResponse | null>(null);

  async function loadData() {
    setLoading(true);
    setError(null);
    try {
      const [prog, revs] = await Promise.all([
        api.getLearningProgress(token),
        api.listReviews(token),
      ]);
      setProgress(prog);
      setReviews(revs);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load learning progress.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
  }, [token]);

  async function handleStartReview(scheduleId: string) {
    setError(null);
    setSubmitResult(null);
    setReviewAnswer('');
    try {
      const situation = await api.getReviewSituation(token, scheduleId);
      setActiveSituation(situation);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to generate review situation.');
    }
  }

  async function handleSubmitReview() {
    if (!activeSituation || !reviewAnswer.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.submitReview(
        token,
        activeSituation.schedule_id,
        reviewAnswer.trim(),
      );
      setSubmitResult(res);
      setActiveSituation(null);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to submit review.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="reader-shell">
      <div className="reader-topbar">
        <button type="button" className="btn-secondary" onClick={onBack}>
          ← Back to Library
        </button>
        <span className="pill">Learning &amp; Spaced Repetition</span>
      </div>

      {error && <p className="error-text">{error}</p>}
      {loading && <p className="muted">Loading learning progress and review schedule…</p>}

      {progress && (
        <div className="progress-grid">
          <section className="card">
            <h2>Reading Completion</h2>
            <p className="muted">Linear reading progress across chapters</p>
            <p>
              <strong>Chapters read:</strong> {progress.reading_completion.chapters_read} /{' '}
              {progress.reading_completion.total_chapters} (
              {Math.round(progress.reading_completion.completion_rate * 100)}%)
            </p>
          </section>

          <section className="card">
            <h2>Demonstrated Understanding</h2>
            <p className="muted">Verified through active recall, case studies, and reviews</p>
            <p>
              <strong>Lessons studied:</strong> {progress.lessons_studied} /{' '}
              {progress.demonstrated_understanding.total_verified_lessons}
            </p>
            <p>
              <strong>Questions answered:</strong> {progress.questions_answered} /{' '}
              {progress.demonstrated_understanding.total_questions} (
              {progress.demonstrated_understanding.questions_correct} correct)
            </p>
            <p>
              <strong>Case studies completed:</strong> {progress.case_studies_completed} /{' '}
              {progress.demonstrated_understanding.total_case_studies}
            </p>
            <p>
              <strong>Reviews due:</strong> {progress.reviews_due} ·{' '}
              <strong>Reviews completed:</strong> {progress.reviews_completed}
            </p>
          </section>
        </div>
      )}

      {submitResult && (
        <section className="card feedback-box">
          <h3>Review Completed (Next review in {submitResult.schedule.interval_days} days)</h3>
          <p>{submitResult.history_entry.ai_feedback}</p>
          {submitResult.principles_applied.length > 0 && (
            <p>
              <strong>Principles applied:</strong> {submitResult.principles_applied.join(', ')}
            </p>
          )}
          {submitResult.missed_principles.length > 0 && (
            <p>
              <strong>Principles to revisit:</strong> {submitResult.missed_principles.join(', ')}
            </p>
          )}
        </section>
      )}

      {activeSituation && (
        <section className="card">
          <div className="lesson-card-header">
            <span className="pill">Review #{activeSituation.repetition_number}</span>
            <span className="muted">{activeSituation.chapter_title}</span>
          </div>
          <h2>New Practical Situation: {activeSituation.title}</h2>
          <p>{activeSituation.scenario}</p>
          <p className="recall-question">{activeSituation.challenge_question}</p>
          <textarea
            rows={4}
            placeholder="Explain your decision using the underlying lesson…"
            value={reviewAnswer}
            onChange={(e) => setReviewAnswer(e.target.value)}
          />
          <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem' }}>
            <button
              type="button"
              className="btn-primary"
              disabled={submitting}
              onClick={handleSubmitReview}
            >
              {submitting ? 'Evaluating…' : 'Submit Review Decision'}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setActiveSituation(null)}
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      <section className="card" style={{ marginTop: '1rem' }}>
        <h2>Spaced Repetition Schedule (Day 1 → Day 3 → Day 7)</h2>
        {reviews.length === 0 ? (
          <p className="muted">
            No review schedules yet. Complete a chapter or answer a recall question to start spaced repetition.
          </p>
        ) : (
          <div className="recall-list">
            {reviews.map((rev) => (
              <div key={rev.id} className="recall-item">
                <div className="lesson-card-header">
                  <strong>
                    Chapter {rev.chapter_index ?? '?'}: {rev.chapter_title ?? 'Chapter'}
                  </strong>
                  <span className="pill">
                    {rev.is_due ? 'Due Now' : `Interval: Day ${rev.interval_days}`}
                  </span>
                </div>
                <p className="muted">
                  Next review: {new Date(rev.next_review_at).toLocaleString()} · Repetitions:{' '}
                  {rev.repetitions} · History: {rev.history.length}
                </p>
                <button
                  type="button"
                  className={rev.is_due ? 'btn-primary' : 'btn-secondary'}
                  onClick={() => handleStartReview(rev.id)}
                >
                  {rev.has_pending_situation ? 'Continue Review Situation' : 'Practice New Situation'}
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </section>
  );
}
