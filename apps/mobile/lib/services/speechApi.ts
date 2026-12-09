import Constants from "expo-constants";
import { File as ExpoFile } from "expo-file-system";
import { FileSystemUploadType, uploadAsync } from "expo-file-system/legacy";
import type {
  AttemptTranscription,
  CardSelection,
  CardStatus,
  CardStatusValue,
  HealthResponse,
  RecommendationCard,
  SpeechAnalysisResponse,
} from "@/lib/types/speechAnalysis";
import { Platform } from "react-native";

export const EMULATOR_BASE_URL = "http://10.0.2.2:8000";

function resolveSpeechApiBaseUrl() {
  const configured = process.env.EXPO_PUBLIC_SPEECH_API_URL?.trim();
  const fallback = Platform.OS === "web" ? "http://localhost:8000" : EMULATOR_BASE_URL;
  const raw = (configured || fallback).replace(/\/+$/, "");

  if (Platform.OS === "web") return raw;

  const lanHost = Constants.expoConfig?.hostUri?.split(":")[0];
  if (!lanHost) return raw;

  try {
    const url = new URL(raw);
    if (
      url.hostname === "localhost" ||
      url.hostname === "127.0.0.1" ||
      url.hostname === "10.0.2.2"
    ) {
      url.hostname = lanHost;
    }
    return url.toString().replace(/\/+$/, "");
  } catch {
    return raw;
  }
}

export const BASE_URL = resolveSpeechApiBaseUrl();

function getAnalysisAuthHeaders() {
  const token = process.env.EXPO_PUBLIC_SPEECH_API_TOKEN?.trim();
  if (!token) {
    throw new Error("Set EXPO_PUBLIC_SPEECH_API_TOKEN in apps/mobile/.env to analyze audio.");
  }
  return { Authorization: `Bearer ${token}` };
}

export type AudioUploadInput = {
  uri: string;
  file?: Blob;
  name?: string;
  mimeType?: string;
};

function extensionFromUri(uri: string) {
  const cleanUri = uri.split("?")[0] ?? uri;
  const match = cleanUri.match(/\.([a-zA-Z0-9]+)$/);
  return match?.[1]?.toLowerCase() ?? "m4a";
}

function normalizeFileName(audio: AudioUploadInput) {
  if (audio.name && audio.name.includes(".")) {
    return audio.name;
  }

  const extension = extensionFromUri(audio.uri);
  return `speech-input.${extension}`;
}

function inferMimeType(fileName: string, provided?: string) {
  if (provided && provided.trim().length > 0) {
    return provided;
  }

  const extension = fileName.split(".").pop()?.toLowerCase();
  switch (extension) {
    case "m4a":
    case "mp4":
      // Android/Expo recordings are usually AAC in an MP4 container.
      return "audio/mp4";
    case "wav":
      return "audio/wav";
    case "mp3":
      return "audio/mpeg";
    case "webm":
      return "audio/webm";
    case "ogg":
      return "audio/ogg";
    case "aac":
      return "audio/aac";
    default:
      return "application/octet-stream";
  }
}

function buildUrl(path: string) {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${BASE_URL}${normalizedPath}`;
}

function parseApiErrorText(status: number, rawText: string) {
  const fallback = `Request failed (${status})`;
  try {
    const body = JSON.parse(rawText) as {
      detail?: unknown;
      error?: unknown;
      message?: unknown;
    };
    const detail =
      typeof body.detail === "string"
        ? body.detail
        : Array.isArray(body.detail)
          ? body.detail
              .map((item) => {
                if (!item || typeof item !== "object") return "";
                const message = (item as { msg?: unknown }).msg;
                return typeof message === "string" ? message : "";
              })
              .filter(Boolean)
              .join("; ")
          : "";
    if (detail) return detail;
    if (typeof body.error === "string") return body.error;
    if (typeof body.message === "string") return body.message;
    return fallback;
  } catch {
    return fallback;
  }
}

async function parseApiError(response: Response) {
  const rawText = await response.text().catch(() => "");
  return parseApiErrorText(response.status, rawText);
}

function record(value: unknown, path: string): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(`Analysis API returned an incompatible response: ${path} must be an object`);
  }
  return value as Record<string, unknown>;
}

function string(value: unknown, path: string): string {
  if (typeof value !== "string") {
    throw new Error(`Analysis API returned an incompatible response: ${path} must be a string`);
  }
  return value;
}

function number(value: unknown, path: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`Analysis API returned an incompatible response: ${path} must be a number`);
  }
  return value;
}

function optionalString(value: unknown, path: string) {
  if (value == null) return undefined;
  return string(value, path);
}

function array(value: unknown, path: string): unknown[] {
  if (!Array.isArray(value)) {
    throw new Error(`Analysis API returned an incompatible response: ${path} must be an array`);
  }
  return value;
}

function isSpeechEventType(value: string): value is SpeechAnalysisResponse["events"][number]["event_type"] {
  return value === "speech" || value === "filler" || value === "pause";
}

export function parseSpeechAnalysisResponse(value: unknown): SpeechAnalysisResponse {
  const root = record(value, "response");
  const summary = record(root.summary, "summary");
  const feedback = record(root.learning_feedback, "learning_feedback");
  const translationStatus = record(root.translation_status, "translation_status");
  const translationMode = string(translationStatus.mode, "translation_status.mode");
  if (translationMode !== "ai" && translationMode !== "fallback") {
    throw new Error("Analysis API returned an incompatible response: translation_status.mode is invalid");
  }
  const model = translationStatus.model;
  if (model !== null && typeof model !== "string") {
    throw new Error("Analysis API returned an incompatible response: translation_status.model is invalid");
  }
  const fallbackReason = translationStatus.fallback_reason;
  if (fallbackReason !== null && typeof fallbackReason !== "string") {
    throw new Error(
      "Analysis API returned an incompatible response: translation_status.fallback_reason is invalid",
    );
  }
  if (typeof translationStatus.validation_passed !== "boolean") {
    throw new Error(
      "Analysis API returned an incompatible response: translation_status.validation_passed must be a boolean",
    );
  }

  const speakerStats = array(root.speaker_stats, "speaker_stats").map((item, index) => {
    const path = `speaker_stats[${index}]`;
    const speaker = record(item, path);
    return {
      speaker_id: string(speaker.speaker_id, `${path}.speaker_id`),
      speech_duration_ms: number(speaker.speech_duration_ms, `${path}.speech_duration_ms`),
      occupancy_ratio: number(speaker.occupancy_ratio, `${path}.occupancy_ratio`),
    };
  });

  const topFillers = array(feedback.top_fillers, "learning_feedback.top_fillers").map(
    (item, index) => {
      const path = `learning_feedback.top_fillers[${index}]`;
      const filler = record(item, path);
      return {
        source_habit: string(filler.source_habit, `${path}.source_habit`),
        count: number(filler.count, `${path}.count`),
        english_equivalent: string(filler.english_equivalent, `${path}.english_equivalent`),
      };
    },
  );

  const tips = array(
    feedback.english_conversation_tips,
    "learning_feedback.english_conversation_tips",
  ).map((tip, index) => string(tip, `learning_feedback.english_conversation_tips[${index}]`));

  const events = array(root.events, "events").map((item, index) => {
    const path = `events[${index}]`;
    const event = record(item, path);
    const rawEventType = string(event.event_type, `${path}.event_type`);
    if (!isSpeechEventType(rawEventType)) {
      throw new Error(`Analysis API returned an incompatible response: ${path}.event_type is invalid`);
    }
    const eventType = rawEventType;

    let suggestion: SpeechAnalysisResponse["events"][number]["target_language_suggestion"];
    if (event.target_language_suggestion != null) {
      const rawSuggestion = record(event.target_language_suggestion, `${path}.target_language_suggestion`);
      const usageContext = optionalString(
        rawSuggestion.usage_context,
        `${path}.target_language_suggestion.usage_context`,
      );
      const breathingGuide = optionalString(
        rawSuggestion.breathing_guide,
        `${path}.target_language_suggestion.breathing_guide`,
      );
      const coachingTip = optionalString(
        rawSuggestion.coaching_tip,
        `${path}.target_language_suggestion.coaching_tip`,
      );
      const cleanExpression = optionalString(
        rawSuggestion.clean_expression,
        `${path}.target_language_suggestion.clean_expression`,
      );
      const koreanMeaning = optionalString(
        rawSuggestion.korean_meaning,
        `${path}.target_language_suggestion.korean_meaning`,
      );
      const validationPassed = rawSuggestion.validation_passed;
      if (validationPassed != null && typeof validationPassed !== "boolean") {
        throw new Error(
          `Analysis API returned an incompatible response: ${path}.target_language_suggestion.validation_passed must be a boolean`,
        );
      }
      suggestion = {
        expression: string(
          rawSuggestion.expression,
          `${path}.target_language_suggestion.expression`,
        ),
        ...(cleanExpression !== undefined ? { clean_expression: cleanExpression } : {}),
        ...(koreanMeaning !== undefined ? { korean_meaning: koreanMeaning } : {}),
        ...(usageContext !== undefined ? { usage_context: usageContext } : {}),
        ...(breathingGuide !== undefined ? { breathing_guide: breathingGuide } : {}),
        ...(coachingTip !== undefined ? { coaching_tip: coachingTip } : {}),
        ...(typeof validationPassed === "boolean" ? { validation_passed: validationPassed } : {}),
      };
    }

    return {
      speaker_id: string(event.speaker_id, `${path}.speaker_id`),
      event_type: eventType,
      start_ms: number(event.start_ms, `${path}.start_ms`),
      end_ms: number(event.end_ms, `${path}.end_ms`),
      duration_ms: number(event.duration_ms, `${path}.duration_ms`),
      raw_text: string(event.raw_text, `${path}.raw_text`),
      preserved_habit_tag: string(event.preserved_habit_tag, `${path}.preserved_habit_tag`),
      target_language_suggestion: suggestion ?? null,
      ...(typeof event.pause_context === "string" ? { pause_context: event.pause_context } : {}),
      ...(typeof event.next_speaker_id === "string"
        ? { next_speaker_id: event.next_speaker_id }
        : {}),
    };
  });

  const parsedSummary = {
    speech_count: number(summary.speech_count, "summary.speech_count"),
    filler_count: number(summary.filler_count, "summary.filler_count"),
    hesitation_count: number(summary.hesitation_count, "summary.hesitation_count"),
    short_pause_count: number(summary.short_pause_count, "summary.short_pause_count"),
    pause_count: number(summary.pause_count, "summary.pause_count"),
    total_silence_ms: number(summary.total_silence_ms, "summary.total_silence_ms"),
    total_events: number(summary.total_events, "summary.total_events"),
  };

  const cards = root.cards == null ? undefined : parseCards(root.cards);
  const cardStatus = root.card_status == null ? undefined : parseCardStatus(root.card_status);
  const cardInput = root.card_input == null ? undefined : record(root.card_input, "card_input");

  return {
    total_duration_ms: number(root.total_duration_ms, "total_duration_ms"),
    preserved_transcript: string(root.preserved_transcript, "preserved_transcript"),
    translation_status: {
      mode: translationMode,
      model,
      fallback_reason: fallbackReason,
      validation_passed: translationStatus.validation_passed,
    },
    speaker_stats: speakerStats,
    summary: parsedSummary,
    learning_feedback: {
      top_fillers: topFillers,
      average_hesitation_ms: number(
        feedback.average_hesitation_ms,
        "learning_feedback.average_hesitation_ms",
      ),
      hesitation_count: number(feedback.hesitation_count, "learning_feedback.hesitation_count"),
      english_conversation_tips: tips,
    },
    events,
    ...(cards !== undefined ? { cards } : {}),
    ...(cardStatus !== undefined ? { card_status: cardStatus } : {}),
    ...(cardInput !== undefined ? { card_input: cardInput } : {}),
  };
}

const HABIT_FUNCTIONS = ["time_buying", "reformulating", "softening"] as const;

function parseCards(value: unknown): RecommendationCard[] {
  return array(value, "cards").map((item, index) => {
    const path = `cards[${index}]`;
    const card = record(item, path);
    const fn = string(card.function, `${path}.function`);
    if (!(HABIT_FUNCTIONS as readonly string[]).includes(fn)) {
      throw new Error(`Analysis API returned an incompatible response: ${path}.function is invalid`);
    }
    return {
      card_id: string(card.card_id, `${path}.card_id`),
      function: fn as RecommendationCard["function"],
      evidence_utterance_ids: array(card.evidence_utterance_ids, `${path}.evidence_utterance_ids`).map(
        (id, i) => string(id, `${path}.evidence_utterance_ids[${i}]`),
      ),
      speaker_id: string(card.speaker_id, `${path}.speaker_id`),
      start_ms: number(card.start_ms, `${path}.start_ms`),
      end_ms: number(card.end_ms, `${path}.end_ms`),
      source_preserved: string(card.source_preserved, `${path}.source_preserved`),
      habit_text: string(card.habit_text, `${path}.habit_text`),
      reason_ko: string(card.reason_ko, `${path}.reason_ko`),
      native_expression: string(card.native_expression, `${path}.native_expression`),
      habit_phrase_en: string(card.habit_phrase_en, `${path}.habit_phrase_en`),
      clean_expression: string(card.clean_expression, `${path}.clean_expression`),
    };
  });
}

function nullableString(value: unknown, path: string): string | null {
  if (value == null) return null;
  return string(value, path);
}

const CARD_STATUS_VALUES: CardStatusValue[] = [
  "ok",
  "skipped",
  "error",
  "needs_speaker",
  "speaker_failed",
];

function parseCardStatus(value: unknown): CardStatus {
  const status = record(value, "card_status");
  const state = string(status.status, "card_status.status");
  if (!CARD_STATUS_VALUES.includes(state as CardStatusValue)) {
    throw new Error("Analysis API returned an incompatible response: card_status.status is invalid");
  }
  const excluded = status.excluded == null ? [] : array(status.excluded, "card_status.excluded");
  const speakers = status.speakers == null ? [] : array(status.speakers, "card_status.speakers");
  return {
    status: state as CardStatusValue,
    suggested_speaker:
      status.suggested_speaker == null
        ? null
        : nullableString(status.suggested_speaker, "card_status.suggested_speaker"),
    speakers: speakers.map((item, index) => {
      const path = `card_status.speakers[${index}]`;
      const entry = record(item, path);
      return {
        speaker: string(entry.speaker, `${path}.speaker`),
        total_ms: number(entry.total_ms, `${path}.total_ms`),
        sample_start_ms: number(entry.sample_start_ms, `${path}.sample_start_ms`),
        sample_end_ms: number(entry.sample_end_ms, `${path}.sample_end_ms`),
        sample_text: typeof entry.sample_text === "string" ? entry.sample_text : "",
      };
    }),
    reason: nullableString(status.reason, "card_status.reason"),
    self_speaker: nullableString(status.self_speaker, "card_status.self_speaker"),
    self_speaker_rule: nullableString(status.self_speaker_rule, "card_status.self_speaker_rule"),
    diarization_status: nullableString(status.diarization_status, "card_status.diarization_status"),
    excluded: excluded.map((item, index) => {
      const path = `card_status.excluded[${index}]`;
      const entry = record(item, path);
      const stage = string(entry.stage, `${path}.stage`);
      return {
        utterance_id: nullableString(entry.utterance_id, `${path}.utterance_id`),
        reason: string(entry.reason, `${path}.reason`),
        stage: stage === "code" ? "code" : "model",
      };
    }),
  };
}

/** '지금 말해보기' 녹음을 전사합니다. 실패하면 예외를 던지고, 무음이면 status: "empty"를 돌려줍니다. */
/** 진행자가 고른 본인 화자로 카드만 다시 고릅니다. 녹음을 다시 올리지 않습니다. */
export async function selectCardsForSpeaker(
  cardInput: Record<string, unknown>,
  selfSpeaker: string,
): Promise<CardSelection> {
  const response = await fetch(buildUrl("/api/v1/select-cards"), {
    method: "POST",
    headers: { ...getAnalysisAuthHeaders(), "Content-Type": "application/json" },
    body: JSON.stringify({ card_input: cardInput, self_speaker: selfSpeaker }),
  });
  const bodyText = await response.text();
  if (!response.ok) {
    throw new Error(parseApiErrorText(response.status, bodyText));
  }
  let parsed: Record<string, unknown>;
  try {
    parsed = record(JSON.parse(bodyText), "select-cards");
  } catch {
    throw new Error("Card selection API returned invalid JSON.");
  }
  return {
    cards: parseCards(parsed.cards ?? []),
    card_status: parseCardStatus(parsed.card_status),
  };
}

export async function transcribeAttempt(audio: AudioUploadInput): Promise<AttemptTranscription> {
  const fileName = normalizeFileName(audio);
  const mimeType = inferMimeType(fileName, audio.mimeType);
  let status: number;
  let bodyText: string;

  if (Platform.OS !== "web" && !audio.file) {
    const uploadResult = await uploadAsync(buildUrl("/api/v1/transcribe-attempt"), audio.uri, {
      httpMethod: "POST",
      uploadType: FileSystemUploadType.MULTIPART,
      fieldName: "file",
      mimeType,
      headers: getAnalysisAuthHeaders(),
    });
    status = uploadResult.status;
    bodyText = uploadResult.body;
  } else {
    const formData = new FormData();
    if (audio.file) {
      formData.append("file", audio.file, fileName);
    } else {
      const fileResponse = await fetch(audio.uri);
      if (!fileResponse.ok) throw new Error("Could not read the recorded audio.");
      formData.append("file", await fileResponse.blob(), fileName);
    }
    const response = await fetch(buildUrl("/api/v1/transcribe-attempt"), {
      method: "POST",
      headers: getAnalysisAuthHeaders(),
      body: formData,
    });
    status = response.status;
    bodyText = await response.text();
  }

  if (status < 200 || status >= 300) {
    throw new Error(parseApiErrorText(status, bodyText));
  }
  let parsed: Record<string, unknown>;
  try {
    parsed = record(JSON.parse(bodyText), "transcribe-attempt");
  } catch {
    throw new Error("Transcription API returned invalid JSON.");
  }
  const state = string(parsed.status, "status");
  if (state !== "ok" && state !== "empty") {
    throw new Error("Transcription API returned an invalid status.");
  }
  return {
    status: state,
    text: string(parsed.text, "text"),
    duration_ms: number(parsed.duration_ms, "duration_ms"),
    stt_source: string(parsed.stt_source, "stt_source"),
  };
}

export async function checkSpeechApiHealth(): Promise<HealthResponse> {
  const response = await fetch(buildUrl("/health"));
  if (!response.ok) {
    throw new Error(await parseApiError(response));
  }

  const body = record(await response.json(), "health");
  if (typeof body.status !== "string") {
    throw new Error("Speech API health response is missing its status");
  }
  if (body.whisper_loaded != null && typeof body.whisper_loaded !== "boolean") {
    throw new Error("Speech API health response has an invalid whisper_loaded value");
  }
  if (body.vad_loaded != null && typeof body.vad_loaded !== "boolean") {
    throw new Error("Speech API health response has an invalid vad_loaded value");
  }

  return {
    status: body.status,
    ...(typeof body.whisper_loaded === "boolean" ? { whisper_loaded: body.whisper_loaded } : {}),
    ...(typeof body.vad_loaded === "boolean" ? { vad_loaded: body.vad_loaded } : {}),
  };
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("음성 파일을 읽지 못했습니다."));
    reader.onloadend = () => {
      const result = typeof reader.result === "string" ? reader.result : "";
      const commaIndex = result.indexOf(",");
      const base64 = commaIndex >= 0 ? result.slice(commaIndex + 1) : result;
      if (!base64) {
        reject(new Error("음성 파일 데이터가 비어 있습니다."));
        return;
      }
      resolve(base64);
    };
    reader.readAsDataURL(blob);
  });
}

function readUriAsBlobViaXhr(uri: string): Promise<Blob> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.onload = () => resolve(xhr.response as Blob);
    xhr.onerror = () => reject(new Error("로컬 음성 파일을 읽지 못했습니다."));
    xhr.responseType = "blob";
    xhr.open("GET", uri, true);
    xhr.send(null);
  });
}

async function readNativeAudioBase64(uri: string): Promise<string> {
  // 1) expo-file-system v58 File API
  try {
    const expoFile = new ExpoFile(uri);
    const b64 = await expoFile.base64();
    if (b64 && b64.length > 0) return b64;
  } catch {
    // Fall through to fetch/XHR
  }

  // 2) React Native fetch(file:// or content://)
  try {
    const localResp = await fetch(uri);
    if (localResp.ok) {
      const blob = await localResp.blob();
      if (blob.size > 0) return await blobToBase64(blob);
    }
  } catch {
    // Fall through to XHR
  }

  // 3) XMLHttpRequest blob fallback (handles Android DocumentPicker cache / content:// URIs)
  const blob = await readUriAsBlobViaXhr(uri);
  if (!blob || blob.size === 0) {
    throw new Error("선택한 음성 파일을 읽지 못했습니다.");
  }
  return blobToBase64(blob);
}

async function analyzeViaBase64(options: {
  uri: string;
  fileName: string;
  mimeType: string;
  hesitationThresholdMs: number;
  targetLang: string;
}): Promise<SpeechAnalysisResponse> {
  const audioBase64 = await readNativeAudioBase64(options.uri);
  const response = await fetch(buildUrl("/api/v1/analyze-base64"), {
    method: "POST",
    headers: {
      ...getAnalysisAuthHeaders(),
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      filename: options.fileName,
      mime_type: options.mimeType,
      audio_base64: audioBase64,
      hesitation_threshold_ms: options.hesitationThresholdMs,
      target_lang: options.targetLang,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseApiError(response));
  }

  return parseSpeechAnalysisResponse(await response.json());
}

export async function analyzeSpeech(options: {
  audio: AudioUploadInput;
  hesitationThresholdMs?: number;
  targetLang?: string;
}): Promise<SpeechAnalysisResponse> {
  const {
    audio,
    hesitationThresholdMs = 500,
    targetLang = "en",
  } = options;
  const fileName = normalizeFileName(audio);
  const mimeType = inferMimeType(fileName, audio.mimeType);

  if (Platform.OS !== "web" && !audio.file) {
    // DocumentPicker 경로는 Expo Go legacy FileSystem scope 제한에 걸릴 수 있어 base64로 바로 전송
    const isDocumentPickerPath =
      audio.uri.includes("/DocumentPicker/") || audio.uri.startsWith("content://");

    if (!isDocumentPickerPath) {
      try {
        const uploadResult = await uploadAsync(buildUrl("/api/v1/analyze"), audio.uri, {
          httpMethod: "POST",
          uploadType: FileSystemUploadType.MULTIPART,
          fieldName: "file",
          mimeType,
          headers: getAnalysisAuthHeaders(),
          parameters: {
            hesitation_threshold_ms: String(hesitationThresholdMs),
            target_lang: targetLang,
          },
        });

        if (uploadResult.status < 200 || uploadResult.status >= 300) {
          throw new Error(parseApiErrorText(uploadResult.status, uploadResult.body));
        }

        let parsed: unknown;
        try {
          parsed = JSON.parse(uploadResult.body);
        } catch {
          throw new Error("Analysis API returned invalid JSON.");
        }
        return parseSpeechAnalysisResponse(parsed);
      } catch (uploadError) {
        const msg = uploadError instanceof Error ? uploadError.message : "";
        // 서버가 반환한 정상 HTTP 오류(4xx/5xx)가 아니라 로컬 파일 읽기 오류일 때만 base64 fallback
        if (!msg.includes("isn't readable") && !msg.includes("IOException") && !msg.includes("uploadAsync")) {
          throw uploadError;
        }
      }
    }

    return analyzeViaBase64({
      uri: audio.uri,
      fileName,
      mimeType,
      hesitationThresholdMs,
      targetLang,
    });
  }

  const formData = new FormData();
  formData.append("hesitation_threshold_ms", String(hesitationThresholdMs));
  formData.append("target_lang", targetLang);
  if (audio.file) {
    if (audio.file.size === 0) throw new Error("The audio file is empty.");
    formData.append("file", audio.file, fileName);
  } else {
    const fileResponse = await fetch(audio.uri);
    if (!fileResponse.ok) throw new Error("Could not read the selected audio file.");
    const file = await fileResponse.blob();
    if (file.size === 0) throw new Error("The audio file is empty.");
    formData.append("file", file, fileName);
  }

  const response = await fetch(buildUrl("/api/v1/analyze"), {
    method: "POST",
    headers: getAnalysisAuthHeaders(),
    body: formData,
  });

  if (!response.ok) {
    throw new Error(await parseApiError(response));
  }

  return parseSpeechAnalysisResponse(await response.json());
}
