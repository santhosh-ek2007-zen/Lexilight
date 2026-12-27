import { useId, useRef, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { BookDetail, BookSummary } from '../types/api';

interface BookLibraryProps {
  token: string;
  books: BookSummary[];
  loading: boolean;
  onSelectBook: (bookId: string) => void;
  onBookUploaded: (book: BookDetail) => void;
  onBookDeleted: (bookId: string) => void;
}

export function BookLibrary({
  token,
  books,
  loading,
  onSelectBook,
  onBookUploaded,
  onBookDeleted,
}: BookLibraryProps) {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [titleOverride, setTitleOverride] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [bookToDelete, setBookToDelete] = useState<BookSummary | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const deleteDialogRef = useRef<HTMLDialogElement>(null);
  const fileId = useId();
  const titleId = useId();
  const deleteHeadingId = useId();

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedFile) {
      setUploadError('Please choose a PDF file to upload.');
      return;
    }
    setUploadError(null);
    setUploading(true);
    try {
      const detail = await api.uploadBook(token, selectedFile, titleOverride);
      setSelectedFile(null);
      setTitleOverride('');
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      onBookUploaded(detail);
    } catch (err) {
      setUploadError(err instanceof ApiError ? err.message : 'PDF upload failed.');
    } finally {
      setUploading(false);
    }
  }

  function openDeleteConfirm(book: BookSummary) {
    setBookToDelete(book);
    setDeleteError(null);
    deleteDialogRef.current?.showModal();
  }

  async function confirmDelete() {
    if (!bookToDelete) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await api.deleteBook(token, bookToDelete.id);
      const deletedId = bookToDelete.id;
      deleteDialogRef.current?.close();
      setBookToDelete(null);
      onBookDeleted(deletedId);
    } catch (err) {
      setDeleteError(err instanceof ApiError ? err.message : 'Failed to delete book.');
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="library-grid">
      <section className="card upload-card" aria-labelledby="upload-heading">
        <h2 id="upload-heading">Upload a PDF Book</h2>
        <p className="muted">
          PDFs are stored privately, validated for structure, and scanned for chapter boundaries.
        </p>

        {uploadError && (
          <div className="alert alert-error" role="alert">
            {uploadError}
          </div>
        )}

        <form onSubmit={handleUpload} className="stack-form">
          <div className="field">
            <label htmlFor={fileId}>PDF file</label>
            <input
              ref={fileInputRef}
              id={fileId}
              name="file"
              type="file"
              accept=".pdf,application/pdf"
              required
              onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
            />
          </div>

          <div className="field">
            <label htmlFor={titleId}>Custom title (optional)</label>
            <input
              id={titleId}
              name="title"
              type="text"
              placeholder="Defaults to PDF title"
              value={titleOverride}
              onChange={(e) => setTitleOverride(e.target.value)}
            />
          </div>

          <button type="submit" className="btn-primary" disabled={uploading}>
            {uploading ? 'Extracting PDF & Chapters…' : 'Upload & Detect Chapters'}
          </button>
        </form>
      </section>

      <section className="card library-card" aria-labelledby="library-heading">
        <div className="section-header">
          <h2 id="library-heading">Your Library</h2>
          <span className="pill">{books.length} books</span>
        </div>

        {loading ? (
          <p className="muted">Loading your books…</p>
        ) : books.length === 0 ? (
          <div className="empty-state">
            <p>No books uploaded yet. Upload a digital PDF to begin.</p>
          </div>
        ) : (
          <ul className="book-list">
            {books.map((book) => (
              <li key={book.id} className="book-item">
                <div className="book-meta">
                  <h3>{book.title}</h3>
                  <p className="muted">
                    {book.author} · {book.total_pages} pages · {book.chapter_count} chapters (
                    {book.confirmed_chapters} confirmed)
                  </p>
                  <p className="spend-line">
                    AI Spend: ${book.current_spend_usd.toFixed(4)} / $
                    {book.spending_limit_usd.toFixed(2)}
                  </p>
                </div>
                <div className="book-actions">
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={() => onSelectBook(book.id)}
                  >
                    Open Chapters
                  </button>
                  <button
                    type="button"
                    className="btn-danger-outline"
                    onClick={() => openDeleteConfirm(book)}
                    aria-label={`Delete ${book.title}`}
                  >
                    Delete
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <dialog
        ref={deleteDialogRef}
        className="confirm-dialog"
        aria-labelledby={deleteHeadingId}
        onClose={() => setBookToDelete(null)}
      >
        <h1 id={deleteHeadingId}>Delete book?</h1>
        <p>
          This permanently removes <strong>{bookToDelete?.title}</strong>, its private PDF file,
          chapters, and generated story episodes.
        </p>
        {deleteError && (
          <div className="alert alert-error" role="alert">
            {deleteError}
          </div>
        )}
        <div className="dialog-actions">
          <button
            type="button"
            className="btn-secondary"
            autoFocus
            disabled={deleting}
            onClick={() => deleteDialogRef.current?.close()}
          >
            Cancel
          </button>
          <button
            type="button"
            className="btn-danger"
            disabled={deleting}
            onClick={confirmDelete}
          >
            {deleting ? 'Deleting…' : 'Delete book'}
          </button>
        </div>
      </dialog>
    </div>
  );
}
