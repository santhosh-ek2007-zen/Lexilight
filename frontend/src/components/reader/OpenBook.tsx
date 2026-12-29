import { useEffect, useMemo, useRef, useState } from 'react';
import type { BookPageChunk } from '../../utils/paginateChapter';
import { paginateNarrative } from '../../utils/paginateChapter';
import { ElectricButton } from '../buttons/ElectricButton';

export type BookTheme = 'warm' | 'white' | 'dark';

interface OpenBookProps {
  chapterIndex: number;
  episodeTitle: string;
  narrativeText: string;
  stateVersion: number | null;
  initialPageIndex?: number;
  onWordClick: (word: string, paragraph: string, wordPosition: number) => void;
  onPageChange?: (pageIndex: number, totalPages: number) => void;
}

export function OpenBook({
  chapterIndex,
  episodeTitle,
  narrativeText,
  stateVersion,
  initialPageIndex = 0,
  onWordClick,
  onPageChange,
}: OpenBookProps) {
  const [fontSize, setFontSize] = useState(16.5);
  const [lineHeight, setLineHeight] = useState(1.75);
  const [theme, setTheme] = useState<BookTheme>('warm');
  const [isMobile, setIsMobile] = useState(
    () => typeof window !== 'undefined' && window.innerWidth < 900,
  );
  const [currentIndex, setCurrentIndex] = useState(initialPageIndex);
  const [turnDirection, setTurnDirection] = useState<'next' | 'prev' | null>(null);
  const turningRef = useRef(false);

  useEffect(() => {
    const mq = window.matchMedia('(max-width: 899px)');
    const update = () => setIsMobile(mq.matches);
    update();
    mq.addEventListener('change', update);
    return () => mq.removeEventListener('change', update);
  }, []);

  const pages: BookPageChunk[] = useMemo(
    () =>
      paginateNarrative(narrativeText, {
        fontSizePx: fontSize,
        lineHeight,
        isMobile,
      }),
    [narrativeText, fontSize, lineHeight, isMobile],
  );

  // Keep currentIndex valid when layout or font size recalculates pages
  useEffect(() => {
    setCurrentIndex((prev) => {
      const clamped = Math.min(Math.max(0, prev), Math.max(0, pages.length - 1));
      return isMobile ? clamped : clamped - (clamped % 2);
    });
  }, [pages.length, isMobile]);

  useEffect(() => {
    onPageChange?.(currentIndex, pages.length);
  }, [currentIndex, pages.length, onPageChange]);

  const step = isMobile ? 1 : 2;
  const maxIndex = Math.max(0, isMobile ? pages.length - 1 : Math.floor((pages.length - 1) / 2) * 2);
  const canPrev = currentIndex > 0;
  const canNext = currentIndex + step < pages.length;

  function triggerTurn(dir: 'next' | 'prev') {
    if (turningRef.current) return;
    if (dir === 'next' && !canNext) return;
    if (dir === 'prev' && !canPrev) return;

    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    if (prefersReduced) {
      setCurrentIndex((prev) =>
        dir === 'next' ? Math.min(maxIndex, prev + step) : Math.max(0, prev - step),
      );
      return;
    }

    turningRef.current = true;
    setTurnDirection(dir);

    window.setTimeout(() => {
      setCurrentIndex((prev) =>
        dir === 'next' ? Math.min(maxIndex, prev + step) : Math.max(0, prev - step),
      );
    }, 180);

    window.setTimeout(() => {
      setTurnDirection(null);
      turningRef.current = false;
    }, 420);
  }

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.key === 'ArrowRight') {
        triggerTurn('next');
      } else if (e.key === 'ArrowLeft') {
        triggerTurn('prev');
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  });

  const leftPage = pages[currentIndex] ?? null;
  const rightPage = !isMobile ? (pages[currentIndex + 1] ?? null) : null;

  function renderPageContent(page: BookPageChunk | null, side: 'left' | 'right' | 'single') {
    if (!page) {
      return (
        <div className={`book-page book-page--${side} book-page--blank`} aria-hidden="true">
          <div className="book-page-inner book-blank-ornament">
            <span>End of Chapter</span>
          </div>
        </div>
      );
    }

    return (
      <article className={`book-page book-page--${side}`}>
        <div className="book-page-running">
          <span>{side === 'left' ? episodeTitle : `Chapter ${chapterIndex}`}</span>
          {page.isChapterStart && stateVersion !== null && (
            <span>Bible v{stateVersion}</span>
          )}
        </div>

        <div
          className="book-page-body"
          style={{
            fontSize: `${fontSize}px`,
            lineHeight,
          }}
        >
          {page.isChapterStart && (
            <header className="book-chapter-opener">
              <span className="book-episode-eyebrow">Episode {chapterIndex}</span>
              <h2 className="book-episode-title">{episodeTitle}</h2>
              <div className="book-title-rule" aria-hidden="true" />
            </header>
          )}

          {page.paragraphs.map((para, pIdx) => {
            const tokens = para.split(/(\s+)/);
            let wordIdx = 0;
            return (
              <p key={pIdx} className={page.isChapterStart && pIdx === 0 ? 'book-lead-para' : undefined}>
                {tokens.map((tok, tIdx) => {
                  if (/^\s+$/.test(tok) || !tok) {
                    return <span key={tIdx}>{tok}</span>;
                  }
                  const pos = wordIdx++;
                  return (
                    <span
                      key={tIdx}
                      className="vocab-word"
                      title="Click for contextual meaning"
                      onClick={() => onWordClick(tok, para, pos)}
                    >
                      {tok}
                    </span>
                  );
                })}
              </p>
            );
          })}
        </div>

        <footer className="book-page-footer">
          <span className="book-page-num">
            {page.pageNumber} / {pages.length}
          </span>
        </footer>
      </article>
    );
  }

  const spreadLabel = isMobile
    ? `Page ${currentIndex + 1} of ${pages.length}`
    : rightPage
      ? `Pages ${leftPage?.pageNumber ?? 1}–${rightPage.pageNumber} of ${pages.length}`
      : `Page ${leftPage?.pageNumber ?? 1} of ${pages.length}`;

  return (
    <div className="open-book-experience">
      {/* Compact Reading Toolbar */}
      <div className="reader-toolbar" role="toolbar" aria-label="Book reading controls">
        <div className="toolbar-group">
          <span className="toolbar-label" aria-live="polite">
            {spreadLabel}
          </span>
        </div>

        <div className="toolbar-group">
          <span className="toolbar-caption">Text</span>
          <button
            type="button"
            className="toolbar-btn"
            aria-label="Decrease font size"
            onClick={() => setFontSize((s) => Math.max(13.5, Number((s - 1).toFixed(1))))}
          >
            A−
          </button>
          <button
            type="button"
            className="toolbar-btn"
            aria-label="Increase font size"
            onClick={() => setFontSize((s) => Math.min(21.5, Number((s + 1).toFixed(1))))}
          >
            A+
          </button>
        </div>

        <div className="toolbar-group">
          <span className="toolbar-caption">Spacing</span>
          <button
            type="button"
            className={lineHeight <= 1.6 ? 'toolbar-btn active' : 'toolbar-btn'}
            onClick={() => setLineHeight(1.55)}
          >
            Compact
          </button>
          <button
            type="button"
            className={lineHeight > 1.6 && lineHeight < 1.9 ? 'toolbar-btn active' : 'toolbar-btn'}
            onClick={() => setLineHeight(1.75)}
          >
            Comfort
          </button>
          <button
            type="button"
            className={lineHeight >= 1.9 ? 'toolbar-btn active' : 'toolbar-btn'}
            onClick={() => setLineHeight(1.98)}
          >
            Airy
          </button>
        </div>

        <div className="toolbar-group" role="group" aria-label="Page theme">
          <button
            type="button"
            className={theme === 'warm' ? 'toolbar-swatch swatch-warm active' : 'toolbar-swatch swatch-warm'}
            aria-label="Warm paper theme"
            aria-pressed={theme === 'warm'}
            onClick={() => setTheme('warm')}
          />
          <button
            type="button"
            className={theme === 'white' ? 'toolbar-swatch swatch-white active' : 'toolbar-swatch swatch-white'}
            aria-label="Classic white theme"
            aria-pressed={theme === 'white'}
            onClick={() => setTheme('white')}
          />
          <button
            type="button"
            className={theme === 'dark' ? 'toolbar-swatch swatch-dark active' : 'toolbar-swatch swatch-dark'}
            aria-label="Dark reading theme"
            aria-pressed={theme === 'dark'}
            onClick={() => setTheme('dark')}
          />
        </div>
      </div>

      {/* Physical Open Book Stage */}
      <div className={`book-stage book-theme--${theme}`}>
        <div
          className={[
            'open-book',
            isMobile ? 'open-book--single' : 'open-book--spread',
            turnDirection ? `turning-${turnDirection}` : '',
          ]
            .filter(Boolean)
            .join(' ')}
        >
          {isMobile ? (
            renderPageContent(leftPage, 'single')
          ) : (
            <>
              {renderPageContent(leftPage, 'left')}
              <div className="book-spine" aria-hidden="true">
                <div className="book-spine-crease" />
              </div>
              {renderPageContent(rightPage, 'right')}
            </>
          )}
        </div>
      </div>

      {/* Page Navigation Controls */}
      <div className="book-nav-bar">
        <ElectricButton
          variant="secondary"
          size="md"
          disabled={!canPrev}
          onClick={() => triggerTurn('prev')}
        >
          ← Previous {isMobile ? 'Page' : 'Spread'}
        </ElectricButton>

        <div className="book-progress-track" aria-hidden="true">
          <div
            className="book-progress-fill"
            style={{
              width: `${Math.min(
                100,
                Math.round(((currentIndex + (isMobile ? 1 : 2)) / Math.max(1, pages.length)) * 100),
              )}%`,
            }}
          />
        </div>

        <ElectricButton
          variant="primary"
          size="md"
          disabled={!canNext}
          onClick={() => triggerTurn('next')}
        >
          Next {isMobile ? 'Page' : 'Spread'} →
        </ElectricButton>
      </div>

      <p className="book-hint">
        Tip: Use left / right arrow keys to turn pages. Click any word for its contextual meaning.
      </p>
    </div>
  );
}
