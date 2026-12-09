import AsyncStorage from "@react-native-async-storage/async-storage";

import { listAnalysisHistory } from "@/lib/analysisStore";
import type { HabitFunction } from "@/lib/types/speechAnalysis";

/**
 * '지금 말해보기' 시도 기록 (1단계 내부 테스트용, 기기에만 저장).
 *
 * 앱은 녹음 완료와 전사 결과만 기록합니다. 실제로 말했는지, 진행자의 권유 없이
 * 시작했는지는 진행자가 관찰 기록지에 적습니다.
 */
const PRACTICE_LOG_KEY = "@contextual-echo/practice-attempts-v1";
const MAX_ATTEMPTS = 500;

export type TranscriptStatus = "pending" | "ok" | "empty" | "failed";

export interface PracticeAttempt {
  attemptId: string;
  historyId: string;
  cardId: string;
  cardFunction: HabitFunction;
  startedAt: string;
  /** 녹음이 1초 이상이고 파일이 저장되면 true. 실제 발화 여부가 아닙니다. */
  recordingCompleted: boolean;
  durationMs: number;
  transcriptStatus: TranscriptStatus;
  transcriptText: string | null;
  errorMessage: string | null;
  /** 같은 녹음을 다시 전사한 횟수. 다시 전사해도 시도는 하나로 남습니다. */
  transcribeRetries: number;
  updatedAt: string;
}

async function readAttempts(): Promise<PracticeAttempt[]> {
  try {
    const raw = await AsyncStorage.getItem(PRACTICE_LOG_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as PracticeAttempt[]) : [];
  } catch {
    return [];
  }
}

async function writeAttempts(items: PracticeAttempt[]) {
  await AsyncStorage.setItem(PRACTICE_LOG_KEY, JSON.stringify(items.slice(0, MAX_ATTEMPTS)));
}

export async function startPracticeAttempt(input: {
  historyId: string;
  cardId: string;
  cardFunction: HabitFunction;
}): Promise<PracticeAttempt> {
  const now = new Date().toISOString();
  const attempt: PracticeAttempt = {
    attemptId: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    historyId: input.historyId,
    cardId: input.cardId,
    cardFunction: input.cardFunction,
    startedAt: now,
    recordingCompleted: false,
    durationMs: 0,
    transcriptStatus: "pending",
    transcriptText: null,
    errorMessage: null,
    transcribeRetries: 0,
    updatedAt: now,
  };
  await writeAttempts([attempt, ...(await readAttempts())]);
  return attempt;
}

export async function updatePracticeAttempt(
  attemptId: string,
  patch: Partial<Omit<PracticeAttempt, "attemptId" | "historyId" | "cardId" | "startedAt">>,
): Promise<PracticeAttempt | null> {
  const items = await readAttempts();
  const index = items.findIndex((item) => item.attemptId === attemptId);
  if (index < 0) return null;
  const updated = { ...items[index], ...patch, updatedAt: new Date().toISOString() };
  items[index] = updated;
  await writeAttempts(items);
  return updated;
}

export async function listPracticeAttempts(): Promise<PracticeAttempt[]> {
  return readAttempts();
}

/**
 * 진행자가 공유하기 쉬운 JSON 문자열.
 * attempts: 말하기 시도 기록
 * analyses: 녹음별 카드 상태. 카드 0장 원인과 '화자 확인 실패'를 기록지에 옮길 때 씁니다.
 */
export async function exportPracticeAttempts(): Promise<string> {
  const history = await listAnalysisHistory();
  const analyses = history
    .filter((item) => item.result.card_status)
    .map((item) => {
      const status = item.result.card_status!;
      return {
        historyId: item.id,
        title: item.title,
        createdAt: item.createdAt,
        cardStatus: status.status,
        reason: status.reason,
        cardCount: item.result.cards?.length ?? 0,
        selfSpeaker: status.self_speaker,
        selfSpeakerRule: status.self_speaker_rule,
        speakerCount: status.speakers.length,
        diarizationStatus: status.diarization_status,
        excluded: status.excluded,
      };
    });
  return JSON.stringify({ attempts: await readAttempts(), analyses }, null, 2);
}
