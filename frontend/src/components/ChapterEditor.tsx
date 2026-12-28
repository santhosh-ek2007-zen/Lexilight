import { useEffect, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { BookDetail, Chapter, ChapterBoundaryEdit, ProcessingJob } from '../types/api';

interface ChapterEditorProps {
  token: string;
  book: BookDetail;
  onBack: () => void;
  onChaptersUpdated: (chapters: Chapter[]) => void;
  onOpenChapterReader: (chapterId: string, triggerGeneration: boolean) => void;
}

interface EditableRow {
  id?: string;
  chapter_index: number;
  title: string;
  start_page: number;
  end_page: number;
  confidence: string;
  confirmed: boolean;
  status: string;
  has_validated_episode: boolean;
  has_fallback: boolean;
}

export function ChapterEditor({
  token,
  book,
  onBack,
  onChaptersUpdated,
  onOpenChapterReader,
}: ChapterEditorProps) {
  const [rows, setRows] = useState<EditableRow[]>(() =>
    book.chapters.map((c) => ({
      id: c.id,
      chapter_index: c.chapter_index,
      title: c.title,
      start_page: c.start_page,
      end_page: c.end_page,
      confidence: c.confidence,
      confirmed: c.confirmed,
      status: c.status,
      has_validated_episode: c.has_validated_episode,
      has_fallback: c.has_fallback,
    })),
  );
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newTitle, setNewTitle] = useState('');
  const [newStart, setNewStart] = useState('1');
  const [newEnd, setNewEnd] = useState(String(book.total_pages));
  const [jobsByChapter, setJobsByChapter] = useState<Record<string, ProcessingJob>>({});

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;

    async function fetchJobs() {
      try {
        const jobs = await api.listBookJobs(token, book.id);
        if (cancelled) return;
        const map: Record<string, ProcessingJob> = {};
        for (const j of jobs) {
          if (j.chapter_id && !map[j.chapter_id]) {
            map[j.chapter_id] = j;
          }
        }
        setJobsByChapter(map);
        const anyActive = jobs.some(
          (j) => j.status === 'pending' || j.status === 'processing',
        );
        if (anyActive) {
          timer = window.setTimeout(fetchJobs, 2500);
        }
      } catch {
        // Non-blocking status poll
      }
    }

    fetchJobs();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [token, book.id]);

  function updateRow(idx: number, patch: Partial<EditableRow>) {
    setRows((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  }

  async function handleConfirmAll() {
    setError(null);
    setSaving(true);
    try {
      const edits: ChapterBoundaryEdit[] = [];
      for (const row of rows) {
        const orig = book.chapters.find((c) => c.chapter_index === row.chapter_index);
        if (
          orig &&
          (orig.title !== row.title ||
            orig.start_page !== row.start_page ||
            orig.end_page !== row.end_page)
        ) {
          edits.push({
            action: 'update',
            chapter_index: row.chapter_index,
            title: row.title,
            start_page: row.start_page,
            end_page: row.end_page,
          });
        }
      }
      const updated = await api.confirmChapters(token, book.id, edits, true);
      setRows(
        updated.map((c) => ({
          id: c.id,
          chapter_index: c.chapter_index,
          title: c.title,
          start_page: c.start_page,
          end_page: c.end_page,
          confidence: c.confidence,
          confirmed: c.confirmed,
          status: c.status,
          has_validated_episode: c.has_validated_episode,
          has_fallback: c.has_fallback,
        })),
      );
      setEditing(false);
      onChaptersUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to save chapters.');
    } finally {
      setSaving(false);
    }
  }

  async function handleAddChapter(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSaving(true);
    try {
      const updated = await api.confirmChapters(
        token,
        book.id,
        [
          {
            action: 'add',
            title: newTitle.trim(),
            start_page: Number(newStart),
            end_page: Number(newEnd),
          },
        ],
        true,
      );
      setRows(
        updated.map((c) => ({
          id: c.id,
          chapter_index: c.chapter_index,
          title: c.title,
          start_page: c.start_page,
          end_page: c.end_page,
          confidence: c.confidence,
          confirmed: c.confirmed,
          status: c.status,
          has_validated_episode: c.has_validated_episode,
          has_fallback: c.has_fallback,
        })),
      );
      setNewTitle('');
      onChaptersUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to add chapter.');
    } finally {
      setSaving(false);
    }
  }

  async function handleRemoveChapter(chapterIndex: number) {
    setError(null);
    setSaving(true);
    try {
      const updated = await api.confirmChapters(
        token,
        book.id,
        [{ action: 'remove', chapter_index: chapterIndex }],
        true,
      );
      setRows(
        updated.map((c) => ({
          id: c.id,
          chapter_index: c.chapter_index,
          title: c.title,
          start_page: c.start_page,
          end_page: c.end_page,
          confidence: c.confidence,
          confirmed: c.confirmed,
          status: c.status,
          has_validated_episode: c.has_validated_episode,
          has_fallback: c.has_fallback,
        })),
      );
      onChaptersUpdated(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to remove chapter.');
    } finally {
      setSaving(false);
    }
  }

  const allConfirmed = rows.length > 0 && rows.every((r) => r.confirmed);

  return (
    <div className="chapter-workspace">
      <div className="workspace-bar">
        <button type="button" className="btn-secondary" onClick={onBack}>
          ← Back to Library
        </button>
        <div>
          <h2>{book.title}</h2>
          <p className="muted">
            {book.total_pages} pages · Story Bible v{book.story_bible?.current_state_version ?? 0} (
            {book.story_bible?.current_plot_position ?? 'Opening'})
          </p>
        </div>
        <div className="bar-actions">
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setEditing((prev) => !prev)}
          >
            {editing ? 'Cancel Editing' : 'Edit Boundaries'}
          </button>
          <button
            type="button"
            className="btn-primary"
            disabled={saving}
            onClick={handleConfirmAll}
          >
            {saving ? 'Saving…' : allConfirmed && !editing ? 'Boundaries Confirmed' : 'Confirm Chapters'}
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-error" role="alert">
          {error}
        </div>
      )}

      <section className="card" aria-labelledby="chapters-list-heading">
        <h3 id="chapters-list-heading">Chapters</h3>
        <ul className="chapter-list">
          {rows.map((row, idx) => (
            <li key={row.id ?? row.chapter_index} className="chapter-row">
              {editing ? (
                <div className="chapter-edit-fields">
                  <span className="chapter-num">Ch {row.chapter_index}</span>
                  <input
                    aria-label={`Chapter ${row.chapter_index} title`}
                    type="text"
                    value={row.title}
                    onChange={(e) => updateRow(idx, { title: e.target.value })}
                  />
                  <label className="inline-num">
                    Start
                    <input
                      type="number"
                      min={1}
                      max={book.total_pages}
                      value={row.start_page}
                      onChange={(e) =>
                        updateRow(idx, { start_page: Number(e.target.value) })
                      }
                    />
                  </label>
                  <label className="inline-num">
                    End
                    <input
                      type="number"
                      min={1}
                      max={book.total_pages}
                      value={row.end_page}
                      onChange={(e) =>
                        updateRow(idx, { end_page: Number(e.target.value) })
                      }
                    />
                  </label>
                  {rows.length > 1 && (
                    <button
                      type="button"
                      className="btn-danger-outline"
                      disabled={saving}
                      onClick={() => handleRemoveChapter(row.chapter_index)}
                    >
                      Remove
                    </button>
                  )}
                </div>
              ) : (
                <>
                  <div className="chapter-info">
                    <div className="chapter-title-line">
                      <span className="chapter-num">Chapter {row.chapter_index}</span>
                      <strong>{row.title}</strong>
                      <span className={`status-pill status-${row.status}`}>{row.status}</span>
                    </div>
                    <p className="muted">
                      Pages {row.start_page}–{row.end_page} ·{' '}
                      {row.confirmed ? 'Confirmed' : `Unconfirmed (${row.confidence})`}
                      {row.id && jobsByChapter[row.id] && (
                        <>
                          {' '}· Job: <strong>{jobsByChapter[row.id].status}</strong>
                          {jobsByChapter[row.id].current_stage
                            ? ` (${jobsByChapter[row.id].current_stage})`
                            : ''}
                        </>
                      )}
                    </p>
                  </div>
                  <div className="chapter-actions">
                    {row.id && (row.has_validated_episode || row.has_fallback) ? (
                      <>
                        <button
                          type="button"
                          className="btn-primary"
                          onClick={() => onOpenChapterReader(row.id!, false)}
                        >
                          Read Chapter
                        </button>
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={!row.confirmed}
                          onClick={() => onOpenChapterReader(row.id!, true)}
                        >
                          Regenerate
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="btn-primary"
                        disabled={!row.id || !row.confirmed}
                        onClick={() => row.id && onOpenChapterReader(row.id, true)}
                      >
                        {row.confirmed ? 'Generate & Read' : 'Confirm First'}
                      </button>
                    )}
                  </div>
                </>
              )}
            </li>
          ))}
        </ul>

        {editing && (
          <form onSubmit={handleAddChapter} className="add-chapter-form">
            <h4>Add Chapter Boundary</h4>
            <div className="add-chapter-grid">
              <input
                type="text"
                placeholder="Chapter title"
                aria-label="New chapter title"
                required
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
              />
              <input
                type="number"
                min={1}
                max={book.total_pages}
                aria-label="New chapter start page"
                required
                value={newStart}
                onChange={(e) => setNewStart(e.target.value)}
              />
              <input
                type="number"
                min={1}
                max={book.total_pages}
                aria-label="New chapter end page"
                required
                value={newEnd}
                onChange={(e) => setNewEnd(e.target.value)}
              />
              <button type="submit" className="btn-secondary" disabled={saving}>
                Add Chapter
              </button>
            </div>
          </form>
        )}
      </section>
    </div>
  );
}
