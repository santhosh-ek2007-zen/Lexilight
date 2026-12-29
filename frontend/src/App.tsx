import { useEffect, useState } from 'react';
import { api } from './api/client';
import { AuthView } from './components/AuthView';
import { BookLibrary } from './components/BookLibrary';
import { ElectricButton } from './components/buttons/ElectricButton';
import { ChapterEditor } from './components/ChapterEditor';
import { MicroSlatsBackground } from './components/effects/MicroSlatsBackground';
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

  const isReader = route.view === 'reader';

  return (
    <div className={`app-shell ${isReader ? 'app-shell--reader' : ''}`}>
      <MicroSlatsBackground color="#6366f1" background="#0b0b0c" interactive />

      <div className="app-foreground">
        <header className="app-header">
          <div className="header-inner">
            <button
              type="button"
              className="brand-button"
              onClick={() => setRoute({ view: 'library' })}
            >
              <span className="brand-dot" aria-hidden="true" />
              LexiLight
            </button>
            <nav className="header-user" aria-label="Primary navigation">
              <ElectricButton
                variant={route.view === 'library' ? 'secondary' : 'subtle'}
                size="sm"
                onClick={() => setRoute({ view: 'library' })}
              >
                Library
              </ElectricButton>
              <ElectricButton
                variant={route.view === 'learning' ? 'secondary' : 'subtle'}
                size="sm"
                onClick={() => setRoute({ view: 'learning' })}
              >
                Progress &amp; Reviews
              </ElectricButton>
              {user && (
                <span className="user-badge" title="Current AI spend">
                  {user.full_name} · ${user.current_spend_usd.toFixed(4)} / $
                  {user.spending_limit_usd.toFixed(2)}
                </span>
              )}
              <ElectricButton variant="subtle" size="sm" onClick={handleLogout}>
                Sign out
              </ElectricButton>
            </nav>
          </div>
        </header>

        <main className={isReader ? 'reader-main-container' : 'main-container'}>
          {route.view === 'library' && (
            <BookLibrary
              token={token}
              user={user}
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
    </div>
  );
}

export default App;
