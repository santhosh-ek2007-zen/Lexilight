export interface BookPageChunk {
  pageNumber: number;
  paragraphs: string[];
  isChapterStart: boolean;
}

/**
 * Splits a chapter's narrative text into balanced physical book pages.
 * - Preserves paragraph order strictly (no duplication, no loss).
 * - Splits overly long paragraphs at sentence boundaries when needed.
 * - Dynamically recalculates when font size or line height changes.
 */
export function paginateNarrative(
  narrativeText: string,
  options: {
    fontSizePx: number;
    lineHeight: number;
    isMobile: boolean;
    hasWovenLessons?: boolean;
  },
): BookPageChunk[] {
  const rawParagraphs = narrativeText
    .split(/\n\n+/)
    .map((p) => p.trim())
    .filter(Boolean);

  if (rawParagraphs.length === 0) {
    return [{ pageNumber: 1, paragraphs: [], isChapterStart: true }];
  }

  // Estimate character capacity per page based on font size, line height, and layout
  const baseCapacity = options.isMobile ? 1050 : 1280;
  const fontFactor = 16.5 / Math.max(13, Math.min(22, options.fontSizePx));
  const lineFactor = 1.72 / Math.max(1.35, Math.min(2.2, options.lineHeight));
  const maxCharsPerPage = Math.max(520, Math.round(baseCapacity * fontFactor * lineFactor));
  // First page reserves room for episode eyebrow & serif chapter title
  const firstPageCapacity = Math.max(360, Math.round(maxCharsPerPage * 0.72));

  const chunks: string[][] = [];
  let current: string[] = [];
  let currentLen = 0;

  const getLimit = () => (chunks.length === 0 ? firstPageCapacity : maxCharsPerPage);

  function pushUnit(unit: string) {
    const trimmed = unit.trim();
    if (!trimmed) return;
    const cost = trimmed.length + (current.length > 0 ? 45 : 0);
    if (current.length > 0 && currentLen + cost > getLimit()) {
      chunks.push(current);
      current = [trimmed];
      currentLen = trimmed.length;
    } else {
      current.push(trimmed);
      currentLen += cost;
    }
  }

  for (const para of rawParagraphs) {
    if (para.length <= getLimit() * 1.1) {
      pushUnit(para);
      continue;
    }
    // Split very long paragraph cleanly on sentence boundaries
    const sentences = para.match(/[^.!?]+[.!?]+(?:\s+|$)|[^.!?]+$/g) ?? [para];
    let buffer = '';
    for (const sentence of sentences) {
      if (buffer && (buffer.length + sentence.length) > Math.max(260, Math.floor(getLimit() * 0.85))) {
        pushUnit(buffer);
        buffer = sentence;
      } else {
        buffer += sentence;
      }
    }
    if (buffer) {
      pushUnit(buffer);
    }
  }

  if (current.length > 0) {
    chunks.push(current);
  }

  return chunks.map((paragraphs, idx) => ({
    pageNumber: idx + 1,
    paragraphs,
    isChapterStart: idx === 0,
  }));
}
