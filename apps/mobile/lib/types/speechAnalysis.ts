export interface SpeechAnalysisResponse {
  total_duration_ms: number;
  preserved_transcript: string;
  translation_status: TranslationStatus;
  speaker_stats: SpeakerStat[];
  summary: AnalysisSummary;
  learning_feedback: LearningFeedback;
  events: SpeechEvent[];
  /** 1단계 추천 카드. 예전 기록에는 없습니다. */
  cards?: RecommendationCard[];
  card_status?: CardStatus;
  /** 본인 화자를 지정한 뒤 카드만 다시 고를 때 서버에 그대로 돌려보내는 입력. */
  card_input?: Record<string, unknown>;
}

export type HabitFunction = "time_buying" | "reformulating" | "softening";

export interface RecommendationCard {
  card_id: string;
  function: HabitFunction;
  evidence_utterance_ids: string[];
  speaker_id: string;
  start_ms: number;
  end_ms: number;
  source_preserved: string;
  habit_text: string;
  reason_ko: string;
  native_expression: string;
  habit_phrase_en: string;
  clean_expression: string;
}

export interface CardExclusion {
  utterance_id: string | null;
  reason: string;
  stage: "model" | "code";
}

export interface SpeakerOption {
  speaker: string;
  total_ms: number;
  sample_start_ms: number;
  sample_end_ms: number;
  sample_text: string;
}

export type CardStatusValue =
  /** 카드 고르기를 마침(0~3장) */
  | "ok"
  /** 만들지 않음 (API 키 없음, AI 끔) */
  | "skipped"
  /** 만들다 실패 */
  | "error"
  /** 화자가 여럿이라 본인 화자 확인을 기다림 (서버) */
  | "needs_speaker"
  /** 진행자가 화자 구분이 맞지 않는다고 기록함 (기기에서만 정해짐) */
  | "speaker_failed";

export interface CardStatus {
  status: CardStatusValue;
  reason: string | null;
  self_speaker: string | null;
  self_speaker_rule: string | null;
  diarization_status: string | null;
  /** 화자가 둘 이상일 때만 채워집니다. */
  speakers: SpeakerOption[];
  /** needs_speaker 일 때 기본 제안(가장 오래 말한 화자). 확정이 아닙니다. */
  suggested_speaker: string | null;
  excluded: CardExclusion[];
}

export interface CardSelection {
  cards: RecommendationCard[];
  card_status: CardStatus;
}

export interface AttemptTranscription {
  status: "ok" | "empty";
  text: string;
  duration_ms: number;
  stt_source: string;
}

export interface TranslationStatus {
  mode: "ai" | "fallback";
  model: string | null;
  fallback_reason: string | null;
  validation_passed: boolean;
}

export interface SpeakerStat {
  speaker_id: string;
  speech_duration_ms: number;
  occupancy_ratio: number;
}

export interface AnalysisSummary {
  speech_count: number;
  filler_count: number;
  hesitation_count: number;
  short_pause_count: number;
  pause_count: number;
  total_silence_ms: number;
  total_events: number;
}

export interface LearningFeedback {
  top_fillers: TopFiller[];
  average_hesitation_ms: number;
  hesitation_count: number;
  english_conversation_tips: string[];
}

export interface TopFiller {
  source_habit: string;
  count: number;
  english_equivalent: string;
}

export interface SpeechEvent {
  speaker_id: string;
  event_type: "speech" | "filler" | "pause";
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  raw_text: string;
  preserved_habit_tag: string;
  target_language_suggestion?: TargetLanguageSuggestion | null;
  pause_context?: string;
  next_speaker_id?: string;
}

export interface TargetLanguageSuggestion {
  expression: string;
  clean_expression?: string;
  korean_meaning?: string;
  usage_context?: string;
  breathing_guide?: string;
  coaching_tip?: string;
  validation_passed?: boolean;
}

export interface HealthResponse {
  status: string;
  whisper_loaded?: boolean;
  vad_loaded?: boolean;
}
