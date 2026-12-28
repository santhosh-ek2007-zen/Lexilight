import { useEffect, useState } from 'react';
import { api } from './api/client';
import { AuthView } from './components/AuthView';
import { BookLibrary } from './components/BookLibrary';
import { ChapterEditor } from './components/ChapterEditor';
import { LearningDashboard } from './components/LearningDashboard';
import { ReaderView } from './components/ReaderView';
import type { BookDetail, BookSummary, Chapter, TokenResponse, User } from './types/api';

const TOKEN_STORAGE_KEY = 'lexilight_access_token';

type AppRoute =
  | { view: 'library' }
  | { view: 'learning' }
  | { view: 'chapters'; bookId: string }
  | { view: 'reader'; bookId: string; chapterId: string; triggerGeneration: boolean };

export function App() {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY),
  );
  const [user, setUser] = useState<User | null>(null);
  const [books, setBooks] = useState<BookSummary[]>([]);
  const [selectedBook, setSelectedBook] = useState<BookDetail | null>(null);
  const [loadingBooks, setLoadingBooks] = useState(false);
  const [route, setRoute] = useState<AppRoute>({ view: 'library' });

  useEffect(() => {
    if (!token) {
      setUser(null);
      setBooks([]);
      return;
    }

    let cancelled = false;
    async function hydrate() {
      setLoadingBooks(true);
      try {
        const [me, list] = await Promise.all([api.getMe(token!), api.listBooks(token!)]);
        if (!cancelled) {
          setUser(me);
          setBooks(list.books);
        }
      } catch {
        if (!cancelled) {
          localStorage.removeItem(TOKEN_STORAGE_KEY);
          setToken(null);
          setUser(null);
        }
      } finally {
        if (!cancelled) setLoadingBooks(false);
      }
    }
    hydrate();
    return () => {
      cancelled = true;
    };
  }, [token]);

  function handleAuthenticated(auth: TokenResponse) {
    localStorage.setItem(TOKEN_STORAGE_KEY, auth.access_token);
    setToken(auth.access_token);
    setUser(auth.user);
    setRoute({ view: 'library' });
  }

  function handleLogout() {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
    setSelectedBook(null);
    setRoute({ view: 'library' });
  }

  async function openBook(bookId: string) {
    if (!token) return;
    const detail = await api.getBookDetail(token, bookId);
    setSelectedBook(detail);
    setRoute({ view: 'chapters', bookId });
  }

  function handleBookUploaded(detail: BookDetail) {
    setSelectedBook(detail);
    setBooks((prev) => [detail, ...prev]);
    setRoute({ view: 'chapters', bookId: detail.id });
  }

  function handleBookDeleted(bookId: string) {
    setBooks((prev) => prev.filter((b) => b.id !== bookId));
    if (selectedBook?.id === bookId) {
      setSelectedBook(null);
      setRoute({ view: 'library' });
    }
  }

  function handleChaptersUpdated(chapters: Chapter[]) {
    setSelectedBook((prev) => (prev ? { ...prev, chapters } : prev));
  }

  if (!token) {
    return <AuthView onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="header-inner">
          <button
            type="button"
            className="brand-button"
            onClick={() => setRoute({ view: 'library' })}
          >
            LexiLight
          </button>
          <div className="header-user">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setRoute({ view: 'learning' })}
            >
              Progress &amp; Reviews
            </button>
            {user && (
              <span className="user-badge">
                {user.full_name} · ${user.current_spend_usd.toFixed(4)} / $
                {user.spending_limit_usd.toFixed(2)}
              </span>
            )}
            <button type="button" className="btn-secondary" onClick={handleLogout}>
              Sign out
            </button>
          </div>
        </div>
      </header>

      <main className="main-container">
        {route.view === 'library' && (
          <BookLibrary
            token={token}
            books={books}
            loading={loadingBooks}
            onSelectBook={openBook}
            onBookUploaded={handleBookUploaded}
            onBookDeleted={handleBookDeleted}
          />
        )}

        {route.view === 'learning' && (
          <LearningDashboard
            token={token}
            onBack={() => setRoute({ view: 'library' })}
          />
        )}

        {route.view === 'chapters' && selectedBook && (
          <ChapterEditor
            token={token}
            book={selectedBook}
            onBack={() => {
              api.listBooks(token).then((res) => setBooks(res.books)).catch(() => {});
              setRoute({ view: 'library' });
            }}
            onChaptersUpdated={handleChaptersUpdated}
            onOpenChapterReader={(chapterId, triggerGeneration) =>
              setRoute({
                view: 'reader',
                bookId: selectedBook.id,
                chapterId,
                triggerGeneration,
              })
            }
          />
        )}

        {route.view === 'reader' && (
          <ReaderView
            token={token}
            bookId={route.bookId}
            chapterId={route.chapterId}
            triggerGenerationOnMount={route.triggerGeneration}
            onBackToChapters={() => openBook(route.bookId)}
          />
        )}
      </main>
    </div>
  );
}

export default App;
