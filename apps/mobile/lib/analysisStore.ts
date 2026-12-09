import AsyncStorage from "@react-native-async-storage/async-storage";
import { Directory, File, Paths } from "expo-file-system";
import { Platform } from "react-native";

import type { SpeechAnalysisResponse } from "@/lib/types/speechAnalysis";

const HISTORY_STORAGE_KEY = "@contextual-echo/beta-analysis-history-v1";
const MAX_HISTORY_ITEMS = 30;

export interface AnalysisHistoryItem {
  id: string;
  title: string;
  source: "record" | "upload";
  createdAt: string;
  result: SpeechAnalysisResponse;
  /** 근거 구간 재생용 원본 녹음. 기록을 지우면 함께 지웁니다. 예전 기록에는 없습니다. */
  audioUri?: string;
}

export interface PracticeExpression {
  id: string;
  historyId: string;
  expression: string;
  cleanExpression?: string;
  koreanMeaning: string;
  sourceText: string;
  habitTag: string;
  coachingTip?: string;
  createdAt: string;
}

const analysisStore = new Map<string, SpeechAnalysisResponse>();

async function readStoredHistory(): Promise<AnalysisHistoryItem[]> {
  try {
    const raw = await AsyncStorage.getItem(HISTORY_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is AnalysisHistoryItem =>
        Boolean(item && typeof item === "object" && typeof item.id === "string" && item.result),
    );
  } catch {
    return [];
  }
}

async function writeStoredHistory(items: AnalysisHistoryItem[]) {
  try {
    await AsyncStorage.setItem(
      HISTORY_STORAGE_KEY,
      JSON.stringify(items.slice(0, MAX_HISTORY_ITEMS)),
    );
  } catch {
    // Keep in-memory copy even if storage quota fails.
  }
}

export function saveAnalysisResult(key: string, value: SpeechAnalysisResponse) {
  analysisStore.set(key, value);
}

export function getAnalysisResult(key: string) {
  return analysisStore.get(key) ?? null;
}

export function deleteAnalysisResult(key: string) {
  analysisStore.delete(key);
}

const AUDIO_DIRECTORY_NAME = "analysis-audio";

/**
 * 근거 구간을 다시 들을 수 있게 원본 녹음을 앱 문서 폴더로 복사합니다.
 * 웹이거나 복사에 실패하면 원래 uri를 그대로 돌려줍니다(그 세션에서만 재생될 수 있음).
 */
export async function persistAnalysisAudio(id: string, uri: string, extension: string) {
  if (Platform.OS === "web") return uri;
  try {
    const directory = new Directory(Paths.document, AUDIO_DIRECTORY_NAME);
    directory.create({ idempotent: true, intermediates: true });
    const target = new File(directory, `${id}.${extension || "m4a"}`);
    if (target.exists) target.delete();
    await new File(uri).copy(target);
    return target.uri;
  } catch {
    return uri;
  }
}

function deletePersistedAudio(uri?: string) {
  if (!uri || Platform.OS === "web" || !uri.includes(AUDIO_DIRECTORY_NAME)) return;
  try {
    const file = new File(uri);
    if (file.exists) file.delete();
  } catch {
    // 파일이 이미 없으면 무시합니다.
  }
}

export async function saveAnalysisHistory(input: {
  id: string;
  title: string;
  source: "record" | "upload";
  result: SpeechAnalysisResponse;
  audioUri?: string;
}): Promise<AnalysisHistoryItem> {
  analysisStore.set(input.id, input.result);

  const entry: AnalysisHistoryItem = {
    id: input.id,
    title: input.title,
    source: input.source,
    createdAt: new Date().toISOString(),
    result: input.result,
    ...(input.audioUri ? { audioUri: input.audioUri } : {}),
  };

  const existing = await readStoredHistory();
  const merged = [entry, ...existing.filter((item) => item.id !== entry.id)];
  const next = merged.slice(0, MAX_HISTORY_ITEMS);
  for (const dropped of merged.slice(MAX_HISTORY_ITEMS)) {
    deletePersistedAudio(dropped.audioUri);
  }
  await writeStoredHistory(next);
  return entry;
}

/** 저장된 분석 결과를 바꿉니다(본인 화자 지정 뒤 카드 갱신, 화자 확인 실패 기록). */
export async function updateAnalysisResult(
  id: string,
  update: (result: SpeechAnalysisResponse) => SpeechAnalysisResponse,
): Promise<SpeechAnalysisResponse | null> {
  const existing = await readStoredHistory();
  const index = existing.findIndex((item) => item.id === id);
  const current = index >= 0 ? existing[index].result : analysisStore.get(id);
  if (!current) return null;
  const next = update(current);
  analysisStore.set(id, next);
  if (index >= 0) {
    existing[index] = { ...existing[index], result: next };
    await writeStoredHistory(existing);
  }
  return next;
}

export async function loadAnalysisHistoryItem(id: string): Promise<AnalysisHistoryItem | null> {
  const items = await listAnalysisHistory();
  return items.find((item) => item.id === id) ?? null;
}

export async function listAnalysisHistory(): Promise<AnalysisHistoryItem[]> {
  const items = await readStoredHistory();
  for (const item of items) {
    analysisStore.set(item.id, item.result);
  }
  return items;
}

export async function loadAnalysisResult(id: string): Promise<SpeechAnalysisResponse | null> {
  const cached = analysisStore.get(id);
  if (cached) return cached;

  const items = await listAnalysisHistory();
  const matched = items.find((item) => item.id === id);
  return matched?.result ?? null;
}

export async function deleteAnalysisHistory(id: string): Promise<AnalysisHistoryItem[]> {
  analysisStore.delete(id);
  const existing = await readStoredHistory();
  deletePersistedAudio(existing.find((item) => item.id === id)?.audioUri);
  const next = existing.filter((item) => item.id !== id);
  await writeStoredHistory(next);
  return next;
}

export async function listPracticeExpressions(): Promise<PracticeExpression[]> {
  const history = await listAnalysisHistory();
  const expressions: PracticeExpression[] = [];

  for (const entry of history) {
    entry.result.events.forEach((event, index) => {
      const suggestion = event.target_language_suggestion;
      if (!suggestion?.expression) return;
      expressions.push({
        id: `${entry.id}-${index}`,
        historyId: entry.id,
        expression: suggestion.expression,
        cleanExpression: suggestion.clean_expression,
        koreanMeaning: suggestion.korean_meaning || event.raw_text,
        sourceText: event.raw_text,
        habitTag: event.preserved_habit_tag,
        coachingTip: suggestion.coaching_tip,
        createdAt: entry.createdAt,
      });
    });
  }

  return expressions;
}
