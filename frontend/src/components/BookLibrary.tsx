import { useId, useRef, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { BookDetail, BookSummary, User } from '../types/api';
import { ElectricButton } from './buttons/ElectricButton';

interface BookLibraryProps {
  token: string;
  user: User | null;
  books: BookSummary[];
  loading: boolean;
  onSelectBook: (bookId: string) => void;
  onBookUploaded: (book: BookDetail) => void;
  onBookDeleted: (bookId: string) => void;
}

export function BookLibrary({
  token,
  user,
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

  const firstName = user?.full_name?.split(' ')[0] || 'Reader';

  return (
    <div className="dashboard-layout">
      <section className="welcome-banner">
        <div>
          <span className="eyebrow">Personal Digital Library</span>
          <h1 className="welcome-title">Welcome back, {firstName}.</h1>
          <p className="muted">
            Select a book to continue reading or upload a PDF to detect chapters and generate grounded story episodes.
          </p>
        </div>
        <div className="welcome-stats">
          <div className="stat-chip">
            <span className="stat-value">{books.length}</span>
            <span className="stat-label">{books.length === 1 ? 'Book' : 'Books'}</span>
          </div>
          {books.length > 0 && (
            <div className="stat-chip">
              <span className="stat-value">
                {books.reduce((acc, b) => acc + b.confirmed_chapters, 0)}
              </span>
              <span className="stat-label">Confirmed Chapters</span>
            </div>
          )}
        </div>
      </section>

      <div className="library-grid">
        <section className="card upload-card" aria-labelledby="upload-heading">
          <h2 id="upload-heading">Add a Book</h2>
          <p className="muted">
            Upload a digital PDF. LexiLight stores it privately and detects chapter boundaries for sequential generation.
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

            <ElectricButton
              type="submit"
              variant="primary"
              fullWidth
              loading={uploading}
            >
              {uploading ? 'Extracting PDF & Chapters…' : 'Upload & Detect Chapters'}
            </ElectricButton>
          </form>
        </section>

        <section className="card library-card" aria-labelledby="library-heading">
          <div className="section-header">
            <h2 id="library-heading">My Library</h2>
            <span className="pill">{books.length} {books.length === 1 ? 'book' : 'books'}</span>
          </div>

          {loading ? (
            <p className="muted">Loading your books…</p>
          ) : books.length === 0 ? (
            <div className="empty-state">
              <p>No books uploaded yet. Upload a digital PDF on the left to begin.</p>
            </div>
          ) : (
            <ul className="book-list">
              {books.map((book) => (
                <li key={book.id} className="book-item">
                  <div className="book-cover-mini" aria-hidden="true">
                    <span>{book.title.slice(0, 1).toUpperCase()}</span>
                  </div>
                  <div className="book-meta">
                    <h3>{book.title}</h3>
                    <p className="muted">
                      {book.author || 'Unknown author'} · {book.total_pages} pages ·{' '}
                      {book.chapter_count} chapters ({book.confirmed_chapters} confirmed)
                    </p>
                    <p className="spend-line">
                      AI Spend: ${book.current_spend_usd.toFixed(4)} / $
                      {book.spending_limit_usd.toFixed(2)}
                    </p>
                  </div>
                  <div className="book-actions">
                    <ElectricButton
                      variant="primary"
                      size="sm"
                      onClick={() => onSelectBook(book.id)}
                    >
                      Open Book
                    </ElectricButton>
                    <ElectricButton
                      variant="danger"
                      size="sm"
                      onClick={() => openDeleteConfirm(book)}
                      aria-label={`Delete ${book.title}`}
                    >
                      Delete
                    </ElectricButton>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <dialog
        ref={deleteDialogRef}
        className="confirm-dialog"
        aria-labelledby={deleteHeadingId}
        onClose={() => setBookToDelete(null)}
      >
        <h2 id={deleteHeadingId}>Delete book?</h2>
        <p className="muted">
          This permanently removes <strong>{bookToDelete?.title}</strong>, its private PDF file,
          chapters, and generated story episodes.
        </p>
        {deleteError && (
          <div className="alert alert-error" role="alert">
            {deleteError}
          </div>
        )}
        <div className="dialog-actions">
          <ElectricButton
            variant="secondary"
            size="sm"
            autoFocus
            disabled={deleting}
            onClick={() => deleteDialogRef.current?.close()}
          >
            Cancel
          </ElectricButton>
          <ElectricButton
            variant="danger"
            size="sm"
            loading={deleting}
            onClick={confirmDelete}
          >
            {deleting ? 'Deleting…' : 'Delete book'}
          </ElectricButton>
        </div>
      </dialog>
    </div>
  );
}
