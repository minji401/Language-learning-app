export type RecordingSource = "record" | "upload";

export type RecordingStatus =
  | "uploaded"
  | "transcribing"
  | "analyzing"
  | "ready"
  | "failed";

export type ReviewGrade = "again" | "hard" | "good" | "easy";

export type UtteranceRole = "self" | "other";

export const MIN_RECORDING_DURATION_MS = 1000;

export interface ExampleSentence {
  expression: string;
  korean: string;
}

export interface Recording {
  id: string;
  userId: string;
  title: string | null;
  source: RecordingSource;
  audioPath: string;
  status: RecordingStatus;
  transcript: string | null;
  speakerTranscript: string | null;
  durationMs: number | null;
  reanalysisCount: number;
  errorMessage: string | null;
  createdAt: string;
}

export interface LearningSentence {
  id: string;
  recordingId: string;
  userId: string;
  speaker: string | null;
  speakerRole: UtteranceRole | null;
  originalText: string;
  localExpression: string | null;
  koreanMeaning: string | null;
  context: string | null;
  examples: ExampleSentence[];
  position: number;
  saved: boolean;
  createdAt: string;
}

export interface ReviewCard {
  id: string;
  sentenceId: string;
  userId: string;
  easeFactor: number;
  intervalDays: number;
  repetitions: number;
  nextReviewAt: string;
  lastReviewedAt: string | null;
  sentence: LearningSentence;
}

export interface RecordingDetail {
  recording: Recording;
  sentences: LearningSentence[];
}

export interface CreateRecordingInput {
  title?: string;
  source: RecordingSource;
  audioPath: string;
  durationMs?: number;
}

export interface AnalysisOptions {
  includeSelfUtterances: boolean;
}

export interface UpdateSentenceInput {
  saved: boolean;
}

export interface GradeReviewInput {
  grade: ReviewGrade;
}

export interface ExtractedSentence {
  speaker: string;
  speakerRole: UtteranceRole;
  originalText: string;
  localExpression: string;
  koreanMeaning: string;
  context: string;
  examples: ExampleSentence[];
}
