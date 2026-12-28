export interface User {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  spending_limit_usd: number;
  current_spend_usd: number;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface Chapter {
  id: string;
  book_id: string;
  chapter_index: number;
  title: string;
  start_page: number;
  end_page: number;
  confidence: string;
  detection_source: string;
  confirmed: boolean;
  status: string;
  has_validated_episode: boolean;
  has_fallback: boolean;
  updated_at: string;
}

export interface BookSummary {
  id: string;
  title: string;
  author: string;
  original_filename: string;
  file_size_bytes: number;
  total_pages: number;
  empty_pages: number[];
  status: string;
  chapter_count: number;
  confirmed_chapters: number;
  spending_limit_usd: number;
  current_spend_usd: number;
  created_at: string;
  updated_at: string;
}

export interface StoryBibleSummary {
  id: string;
  canon_id: string;
  title: string;
  current_state_version: number;
  current_plot_position: string;
}

export interface BookDetail extends BookSummary {
  chapters: Chapter[];
  story_bible: StoryBibleSummary | null;
}

export interface ChapterBoundaryEdit {
  action: 'update' | 'add' | 'remove';
  chapter_index?: number;
  title?: string;
  start_page?: number;
  end_page?: number;
}

export interface ProcessingJob {
  id: string;
  user_id: string;
  book_id: string;
  chapter_id: string | null;
  celery_task_id: string | null;
  idempotency_key: string | null;
  job_type: string;
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'awaiting_review' | string;
  current_stage: string | null;
  retry_count: number;
  max_retries: number;
  error_message: string | null;
  result_summary: Record<string, unknown> | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Lesson {
  id: string;
  lesson_code: string;
  concept: string;
  explanation: string;
  source_quote: string;
  source_pages: number[];
  importance: string;
  verification_status: string;
}

export interface StoryLessonLink {
  lesson_id: string;
  lesson_code: string;
  concept: string;
  story_passage: string;
  how_lesson_is_taught: string;
  source_quote: string;
  source_pages: number[];
}

export interface StoryEpisode {
  id: string;
  book_id: string;
  chapter_id: string;
  chapter_index: number;
  episode_code: string;
  episode_title: string;
  narrative_text: string;
  episode_summary: string;
  status: string;
  attempts_used: number;
  state_version_after: number | null;
  lesson_links: StoryLessonLink[];
  verified_lessons: Lesson[];
  created_at: string;
}

export interface VerifiedLessonFallback {
  chapter_id: string;
  chapter_index: number;
  chapter_title: string;
  status: string;
  human_review_required: boolean;
  message: string;
  preserved_state_version: number;
  failure_reasons: string[];
  verified_lessons: Lesson[];
}

export interface RecallQuestion {
  id: string;
  question_code: string;
  lesson_id: string | null;
  question: string;
  expected_answer_points: string[];
  explanation_feedback: string;
  difficulty: string;
}

export interface CaseStudy {
  id: string;
  title: string;
  scenario: string;
  challenge_question: string;
  key_principles_to_apply: string[];
  sample_response_guidance: string;
  linked_lesson_codes: string[];
  expected_learning_outcomes: string[];
  explanatory_feedback_guidance: string;
}

export interface LearningPack {
  chapter_id: string;
  chapter_index: number;
  recall_questions: RecallQuestion[];
  case_study: CaseStudy | null;
}

export interface ReadingProgress {
  id: string;
  book_id: string;
  chapter_id: string;
  mode: 'story' | 'fallback_lessons';
  scroll_position: number;
  completed: boolean;
  last_read_at: string;
}

export interface ChapterReaderPayload {
  book_id: string;
  book_title: string;
  chapter_id: string;
  chapter_index: number;
  chapter_title: string;
  start_page: number;
  end_page: number;
  chapter_status: string;
  episode: StoryEpisode | null;
  fallback: VerifiedLessonFallback | null;
  verified_lessons: Lesson[];
  learning_pack: LearningPack | null;
  reading_progress: ReadingProgress | null;
}

export interface ChapterOpenResponse {
  reader: ChapterReaderPayload;
  scheduled_jobs: ProcessingJob[];
  active_job: ProcessingJob | null;
  lesson_job: ProcessingJob | null;
}
