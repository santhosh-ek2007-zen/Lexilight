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
  question_type?: string | null;
  lesson_id: string | null;
  question: string;
  expected_answer_points: string[];
  explanation_feedback: string;
  difficulty: string;
}

export interface RecallAttemptResult {
  id: string;
  recall_question_id: string;
  user_answer: string;
  is_correct: boolean | null;
  score: number | null;
  feedback: string | null;
  strengths: string[];
  missing_points: string[];
  created_at: string;
}

export interface CaseResponseResult {
  id: string;
  case_study_id: string;
  user_response: string;
  ai_feedback: string | null;
  score: number | null;
  principles_applied: string[];
  missed_principles: string[];
  created_at: string;
}

export interface VocabularyLookupResult {
  word: string;
  normalized_word: string;
  word_position: number;
  part_of_speech: string;
  concise_definition: string;
  contextual_explanation: string;
  model_version: string;
  prompt_version: string;
  cache_hit: boolean;
  cache_key: string;
}

export interface ReviewHistoryItem {
  id: string;
  review_schedule_id: string;
  rating: number;
  notes: string | null;
  situation_title: string | null;
  situation_scenario: string | null;
  challenge_question: string | null;
  user_response: string | null;
  ai_feedback: string | null;
  score: number | null;
  interval_days_after: number | null;
  reviewed_at: string;
}

export interface ReviewSchedule {
  id: string;
  book_id: string;
  chapter_id: string;
  chapter_index: number | null;
  chapter_title: string | null;
  lesson_id: string | null;
  next_review_at: string;
  interval_days: number;
  ease_factor: number;
  repetitions: number;
  status: string;
  is_due: boolean;
  has_pending_situation: boolean;
  history: ReviewHistoryItem[];
}

export interface ReviewSituation {
  schedule_id: string;
  chapter_id: string;
  chapter_title: string;
  repetition_number: number;
  interval_days: number;
  title: string;
  scenario: string;
  challenge_question: string;
  key_principles_to_apply: string[];
  linked_lesson_codes: string[];
}

export interface ReviewSubmitResponse {
  schedule: ReviewSchedule;
  history_entry: ReviewHistoryItem;
  principles_applied: string[];
  missed_principles: string[];
}

export interface LearningProgress {
  book_id: string | null;
  chapters_read: number;
  lessons_studied: number;
  questions_answered: number;
  case_studies_completed: number;
  reviews_due: number;
  reviews_completed: number;
  reading_completion: {
    chapters_read: number;
    total_chapters: number;
    completion_rate: number;
  };
  demonstrated_understanding: {
    lessons_studied: number;
    total_verified_lessons: number;
    questions_answered: number;
    total_questions: number;
    questions_correct: number;
    average_recall_score: number | null;
    case_studies_completed: number;
    total_case_studies: number;
    average_case_score: number | null;
    reviews_due: number;
    reviews_completed: number;
    understanding_rate: number;
  };
  chapters: Array<{
    book_id: string;
    chapter_id: string;
    chapter_index: number;
    chapter_title: string;
    reading_completed: boolean;
    lessons_studied: number;
    total_verified_lessons: number;
    questions_answered: number;
    total_questions: number;
    questions_correct: number;
    case_study_completed: boolean;
    reviews_due: number;
    reviews_completed: number;
    understanding_demonstrated: boolean;
  }>;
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

export interface VoiceTeachBackAttempt {
  id: string;
  book_id: string;
  chapter_id: string;
  transcript: string;
  detected_language: string | null;
  duration_seconds: number | null;
  audio_mime_type: string | null;
  audio_size_bytes: number | null;
  audio_retained: boolean;
  audio_deleted_at: string | null;
  audio_retention_expires_at: string | null;
  score: number | null;
  overall_summary: string | null;
  correctly_explained: string[];
  missing_concepts: string[];
  misunderstandings: string[];
  incorrect_interpretations: string[];
  practical_understanding: string | null;
  suggestions_for_improvement: string[];
  recommended_revision: string[];
  created_at: string;
}
