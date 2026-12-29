import type {
  BookDetail,
  BookSummary,
  CaseResponseResult,
  Chapter,
  ChapterBoundaryEdit,
  ChapterOpenResponse,
  ChapterReaderPayload,
  LearningProgress,
  ProcessingJob,
  ReadingProgress,
  RecallAttemptResult,
  ReviewSchedule,
  ReviewSituation,
  ReviewSubmitResponse,
  TokenResponse,
  User,
  VocabularyLookupResult,
  VoiceTeachBackAttempt,
} from '../types/api';

const API_BASE = '/api';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 204) {
    return undefined as T;
  }

  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }

  if (!res.ok) {
    const detail =
      typeof data === 'object' && data !== null && 'detail' in data
        ? String((data as { detail: unknown }).detail)
        : `Request failed with status ${res.status}`;
    throw new ApiError(res.status, detail);
  }

  return data as T;
}

export const api = {
  register(email: string, full_name: string, password: string): Promise<TokenResponse> {
    return request<TokenResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, full_name, password }),
    });
  },

  login(email: string, password: string): Promise<TokenResponse> {
    return request<TokenResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
  },

  getMe(token: string): Promise<User> {
    return request<User>('/auth/me', {}, token);
  },

  listBooks(token: string): Promise<{ books: BookSummary[] }> {
    return request<{ books: BookSummary[] }>('/books', {}, token);
  },

  uploadBook(token: string, file: File, title?: string): Promise<BookDetail> {
    const form = new FormData();
    form.append('file', file);
    if (title && title.trim()) {
      form.append('title', title.trim());
    }
    return request<BookDetail>('/books', { method: 'POST', body: form }, token);
  },

  getBookDetail(token: string, bookId: string): Promise<BookDetail> {
    return request<BookDetail>(`/books/${bookId}`, {}, token);
  },

  deleteBook(token: string, bookId: string): Promise<void> {
    return request<void>(`/books/${bookId}`, { method: 'DELETE' }, token);
  },

  confirmChapters(
    token: string,
    bookId: string,
    edits: ChapterBoundaryEdit[],
    confirm_all = true,
  ): Promise<Chapter[]> {
    return request<Chapter[]>(
      `/books/${bookId}/chapters/confirm`,
      {
        method: 'PUT',
        body: JSON.stringify({ edits, confirm_all }),
      },
      token,
    );
  },

  generateEpisode(
    token: string,
    bookId: string,
    chapterId: string,
    auto_confirm_if_needed = false,
  ): Promise<ProcessingJob> {
    return request<ProcessingJob>(
      `/books/${bookId}/chapters/${chapterId}/generate`,
      {
        method: 'POST',
        body: JSON.stringify({ auto_confirm_if_needed }),
      },
      token,
    );
  },

  getChapterStatus(token: string, bookId: string, chapterId: string): Promise<ProcessingJob> {
    return request<ProcessingJob>(
      `/books/${bookId}/chapters/${chapterId}/status`,
      {},
      token,
    );
  },

  openChapter(
    token: string,
    bookId: string,
    chapterId: string,
    options: {
      auto_confirm_if_needed?: boolean;
      force_regenerate?: boolean;
      idempotency_key?: string;
    } = {},
  ): Promise<ChapterOpenResponse> {
    return request<ChapterOpenResponse>(
      `/books/${bookId}/chapters/${chapterId}/open`,
      {
        method: 'POST',
        body: JSON.stringify({
          auto_confirm_if_needed: options.auto_confirm_if_needed ?? false,
          force_regenerate: options.force_regenerate ?? false,
          idempotency_key: options.idempotency_key ?? null,
        }),
      },
      token,
    );
  },

  listBookJobs(token: string, bookId: string): Promise<ProcessingJob[]> {
    return request<ProcessingJob[]>(`/books/${bookId}/jobs`, {}, token);
  },

  getChapterReader(
    token: string,
    bookId: string,
    chapterId: string,
  ): Promise<ChapterReaderPayload> {
    return request<ChapterReaderPayload>(
      `/books/${bookId}/chapters/${chapterId}/reader`,
      {},
      token,
    );
  },

  saveReadingProgress(
    token: string,
    bookId: string,
    chapterId: string,
    mode: 'story' | 'fallback_lessons',
    scroll_position: number,
    completed: boolean,
  ): Promise<ReadingProgress> {
    return request<ReadingProgress>(
      `/books/${bookId}/chapters/${chapterId}/progress`,
      {
        method: 'PUT',
        body: JSON.stringify({ mode, scroll_position, completed }),
      },
      token,
    );
  },

  submitRecallAttempt(
    token: string,
    bookId: string,
    chapterId: string,
    questionId: string,
    user_answer: string,
  ): Promise<RecallAttemptResult> {
    return request<RecallAttemptResult>(
      `/books/${bookId}/chapters/${chapterId}/recall/${questionId}/attempt`,
      {
        method: 'POST',
        body: JSON.stringify({ user_answer }),
      },
      token,
    );
  },

  submitCaseResponse(
    token: string,
    bookId: string,
    chapterId: string,
    caseStudyId: string,
    user_response: string,
  ): Promise<CaseResponseResult> {
    return request<CaseResponseResult>(
      `/books/${bookId}/chapters/${chapterId}/case-study/${caseStudyId}/respond`,
      {
        method: 'POST',
        body: JSON.stringify({ user_response }),
      },
      token,
    );
  },

  lookupVocabulary(
    token: string,
    bookId: string,
    chapterId: string,
    word: string,
    paragraph: string,
    word_position: number,
  ): Promise<VocabularyLookupResult> {
    return request<VocabularyLookupResult>(
      `/books/${bookId}/chapters/${chapterId}/vocabulary`,
      {
        method: 'POST',
        body: JSON.stringify({ word, paragraph, word_position }),
      },
      token,
    );
  },

  scheduleChapterReview(
    token: string,
    bookId: string,
    chapterId: string,
  ): Promise<ReviewSchedule> {
    return request<ReviewSchedule>(
      `/books/${bookId}/chapters/${chapterId}/reviews/schedule`,
      { method: 'POST' },
      token,
    );
  },

  listReviews(
    token: string,
    options: { due_only?: boolean; book_id?: string } = {},
  ): Promise<ReviewSchedule[]> {
    const params = new URLSearchParams();
    if (options.due_only) params.set('due_only', 'true');
    if (options.book_id) params.set('book_id', options.book_id);
    const qs = params.toString();
    return request<ReviewSchedule[]>(`/reviews${qs ? `?${qs}` : ''}`, {}, token);
  },

  getReviewSituation(token: string, scheduleId: string): Promise<ReviewSituation> {
    return request<ReviewSituation>(`/reviews/${scheduleId}/situation`, {}, token);
  },

  submitReview(
    token: string,
    scheduleId: string,
    user_response: string,
    rating?: number,
  ): Promise<ReviewSubmitResponse> {
    return request<ReviewSubmitResponse>(
      `/reviews/${scheduleId}/submit`,
      {
        method: 'POST',
        body: JSON.stringify({ user_response, rating: rating ?? null }),
      },
      token,
    );
  },

  getLearningProgress(token: string, bookId?: string): Promise<LearningProgress> {
    const qs = bookId ? `?book_id=${encodeURIComponent(bookId)}` : '';
    return request<LearningProgress>(`/progress${qs}`, {}, token);
  },

  submitVoiceTeachBack(
    token: string,
    bookId: string,
    chapterId: string,
    audioBlob: Blob,
    filename: string,
    durationSeconds: number,
  ): Promise<VoiceTeachBackAttempt> {
    const form = new FormData();
    form.append('audio', audioBlob, filename);
    form.append('duration_seconds', durationSeconds.toFixed(1));
    return request<VoiceTeachBackAttempt>(
      `/books/${bookId}/chapters/${chapterId}/voice-teach-back`,
      {
        method: 'POST',
        body: form,
      },
      token,
    );
  },

  listVoiceTeachBackHistory(
    token: string,
    bookId: string,
    chapterId: string,
  ): Promise<VoiceTeachBackAttempt[]> {
    return request<VoiceTeachBackAttempt[]>(
      `/books/${bookId}/chapters/${chapterId}/voice-teach-back/history`,
      {},
      token,
    );
  },

  deleteVoiceTeachBackAudio(
    token: string,
    bookId: string,
    chapterId: string,
    attemptId: string,
  ): Promise<VoiceTeachBackAttempt> {
    return request<VoiceTeachBackAttempt>(
      `/books/${bookId}/chapters/${chapterId}/voice-teach-back/${attemptId}/audio`,
      { method: 'DELETE' },
      token,
    );
  },

  deleteVoiceTeachBackAttempt(
    token: string,
    bookId: string,
    chapterId: string,
    attemptId: string,
  ): Promise<void> {
    return request<void>(
      `/books/${bookId}/chapters/${chapterId}/voice-teach-back/${attemptId}`,
      { method: 'DELETE' },
      token,
    );
  },
};
