import { router, Stack, useLocalSearchParams, type Href } from "expo-router";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Platform, Pressable, ScrollView, Share, StyleSheet } from "react-native";
import {
  AudioModule,
  RecordingPresets,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
} from "expo-audio";

import { FUNCTION_LABEL } from "@/components/RecommendationCard";
import { Text, View } from "@/components/Themed";
import { loadAnalysisHistoryItem } from "@/lib/analysisStore";
import {
  exportPracticeAttempts,
  startPracticeAttempt,
  updatePracticeAttempt,
  type PracticeAttempt,
} from "@/lib/practiceLog";
import { transcribeAttempt } from "@/lib/services/speechApi";
import { MIN_RECORDING_DURATION_MS } from "@/lib/types";
import type { RecommendationCard } from "@/lib/types/speechAnalysis";

type Phase = "ready" | "recording" | "transcribing" | "done";

type LastRecording = { uri: string; mimeType: string; name: string };

function paramValue(value: string | string[] | undefined) {
  return Array.isArray(value) ? value[0] : value;
}

export default function PracticeScreen() {
  const params = useLocalSearchParams<{ historyId?: string; cardId?: string }>();
  const historyId = paramValue(params.historyId) ?? "";
  const cardId = paramValue(params.cardId) ?? "";

  const recorder = useAudioRecorder({ ...RecordingPresets.HIGH_QUALITY, directory: "document" });
  const recorderState = useAudioRecorderState(recorder);

  const [card, setCard] = useState<RecommendationCard | null>(null);
  const [loading, setLoading] = useState(true);
  const [phase, setPhase] = useState<Phase>("ready");
  const [attempt, setAttempt] = useState<PracticeAttempt | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showClean, setShowClean] = useState(false);
  const lastRecording = useRef<LastRecording | null>(null);

  useEffect(() => {
    let active = true;
    loadAnalysisHistoryItem(historyId)
      .then((item) => {
        if (!active) return;
        const found = item?.result.cards?.find((c) => c.card_id === cardId) ?? null;
        setCard(found);
      })
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [historyId, cardId]);

  async function startRecording() {
    if (!card) return;
    setNotice(null);
    const permission = await AudioModule.requestRecordingPermissionsAsync();
    if (!permission.granted) {
      setNotice("마이크 권한이 있어야 말해볼 수 있어요.");
      return;
    }
    await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: true });
    await recorder.prepareToRecordAsync();
    // 시도 기록은 녹음 시작 시점에 만든다. 말을 했는지는 진행자가 확인한다.
    const created = await startPracticeAttempt({
      historyId,
      cardId: card.card_id,
      cardFunction: card.function,
    });
    setAttempt(created);
    recorder.record();
    setPhase("recording");
  }

  async function stopRecording() {
    if (!attempt) return;
    const durationMs = recorder.getStatus().durationMillis;
    await recorder.stop();
    const uri = recorder.uri;
    const recordingCompleted = Boolean(uri) && durationMs >= MIN_RECORDING_DURATION_MS;

    if (!uri || !recordingCompleted) {
      const updated = await updatePracticeAttempt(attempt.attemptId, {
        recordingCompleted: false,
        durationMs,
        transcriptStatus: "empty",
      });
      setAttempt(updated);
      setPhase("ready");
      setNotice("1초 이상 말한 뒤 멈춰 주세요.");
      return;
    }

    const onWeb = Platform.OS === "web";
    lastRecording.current = {
      uri,
      mimeType: onWeb ? "audio/webm" : "audio/m4a",
      name: onWeb ? "attempt.webm" : "attempt.m4a",
    };
    const updated = await updatePracticeAttempt(attempt.attemptId, { recordingCompleted: true, durationMs });
    setAttempt(updated);
    await runTranscription(attempt.attemptId, 0);
  }

  async function runTranscription(attemptId: string, retries: number) {
    const recording = lastRecording.current;
    if (!recording) return;
    setPhase("transcribing");
    setNotice(null);
    try {
      const result = await transcribeAttempt(recording);
      const updated = await updatePracticeAttempt(attemptId, {
        transcriptStatus: result.status,
        transcriptText: result.text || null,
        errorMessage: null,
        transcribeRetries: retries,
      });
      setAttempt(updated);
    } catch (err) {
      const updated = await updatePracticeAttempt(attemptId, {
        transcriptStatus: "failed",
        errorMessage: err instanceof Error ? err.message : String(err),
        transcribeRetries: retries,
      });
      setAttempt(updated);
    } finally {
      setPhase("done");
    }
  }

  function retryTranscription() {
    if (!attempt) return;
    // 같은 녹음 파일을 다시 보낸다. 새 시도를 만들지 않는다.
    runTranscription(attempt.attemptId, attempt.transcribeRetries + 1);
  }

  function speakAgain() {
    lastRecording.current = null;
    setAttempt(null);
    setNotice(null);
    setPhase("ready");
  }

  async function shareLog() {
    const json = await exportPracticeAttempts();
    await Share.share({ message: json, title: "practice-attempts.json" });
  }

  if (loading) {
    return (
      <View style={styles.center}>
        <Stack.Screen options={{ title: "지금 말해보기" }} />
        <ActivityIndicator />
      </View>
    );
  }

  if (!card) {
    return (
      <View style={styles.center}>
        <Stack.Screen options={{ title: "지금 말해보기" }} />
        <Text style={styles.body}>이 카드를 찾지 못했어요.</Text>
        <Pressable style={styles.secondaryButton} onPress={() => router.back()}>
          <Text style={styles.secondaryButtonText}>돌아가기</Text>
        </Pressable>
      </View>
    );
  }

  const status = attempt?.transcriptStatus;
  const recordingSeconds = Math.floor(recorderState.durationMillis / 1000);

  return (
    <ScrollView contentContainerStyle={styles.content}>
      <Stack.Screen options={{ title: "지금 말해보기" }} />

      <View style={styles.card}>
        <Text style={styles.tag}>{FUNCTION_LABEL[card.function]}</Text>
        <Text style={styles.body}>{card.reason_ko}</Text>
      </View>

      <View style={styles.card}>
        <Text style={styles.label}>이 상황에서 이렇게 말해보세요</Text>
        <Text style={styles.expression}>{card.native_expression}</Text>
        {card.clean_expression ? (
          <Pressable onPress={() => setShowClean((v) => !v)}>
            <Text style={styles.link}>{showClean ? "깔끔한 버전 숨기기" : "깔끔한 버전 보기"}</Text>
          </Pressable>
        ) : null}
        {showClean && card.clean_expression ? <Text style={styles.body}>{card.clean_expression}</Text> : null}
      </View>

      {phase === "ready" ? (
        <Pressable style={styles.primaryButton} onPress={startRecording}>
          <Text style={styles.primaryButtonText}>녹음 시작</Text>
        </Pressable>
      ) : null}

      {phase === "recording" ? (
        <Pressable style={[styles.primaryButton, styles.stopButton]} onPress={stopRecording}>
          <Text style={styles.primaryButtonText}>멈추기 · {recordingSeconds}초</Text>
        </Pressable>
      ) : null}

      {phase === "transcribing" ? (
        <View style={styles.row}>
          <ActivityIndicator />
          <Text style={styles.body}>말한 내용을 글로 옮기는 중이에요</Text>
        </View>
      ) : null}

      {notice ? <Text style={styles.notice}>{notice}</Text> : null}

      {phase === "done" && attempt ? (
        <View style={styles.compare}>
          <View style={[styles.card, styles.half]}>
            <Text style={styles.label}>내가 한 말</Text>
            {status === "ok" ? <Text style={styles.body}>{attempt.transcriptText}</Text> : null}
            {status === "empty" ? <Text style={styles.muted}>말소리가 들리지 않았어요.</Text> : null}
            {status === "failed" ? (
              <Text style={styles.muted}>녹음은 저장됐어요. 글로 옮기지는 못했어요.</Text>
            ) : null}
          </View>
          <View style={[styles.card, styles.half]}>
            <Text style={styles.label}>추천 표현</Text>
            <Text style={styles.body}>{card.native_expression}</Text>
          </View>
        </View>
      ) : null}

      {phase === "done" ? (
        <View style={styles.actions}>
          {status === "failed" ? (
            <Pressable style={styles.secondaryButton} onPress={retryTranscription}>
              <Text style={styles.secondaryButtonText}>다시 전사</Text>
            </Pressable>
          ) : null}
          <Pressable style={styles.secondaryButton} onPress={speakAgain}>
            <Text style={styles.secondaryButtonText}>다시 말하기</Text>
          </Pressable>
          <Pressable style={styles.secondaryButton} onPress={() => router.back()}>
            <Text style={styles.secondaryButtonText}>카드로 돌아가기</Text>
          </Pressable>
        </View>
      ) : null}

      <Pressable onPress={shareLog} style={styles.logButton}>
        <Text style={styles.muted}>진행자용 시도 기록 내보내기</Text>
      </Pressable>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: "center", justifyContent: "center", gap: 12, padding: 20 },
  content: { padding: 20, gap: 14 },
  card: { borderRadius: 14, padding: 16, gap: 8, borderWidth: 1, borderColor: "#DCE4E0" },
  tag: { fontSize: 13, fontWeight: "700", color: "#2F6F5E" },
  label: { fontSize: 13, fontWeight: "700", color: "#66736E" },
  body: { fontSize: 15, lineHeight: 22 },
  expression: { fontSize: 18, fontWeight: "700", lineHeight: 26 },
  link: { fontSize: 14, color: "#2F6F5E", fontWeight: "600" },
  muted: { fontSize: 14, color: "#7A8682" },
  notice: { fontSize: 14, color: "#B4462F" },
  row: { flexDirection: "row", alignItems: "center", gap: 10 },
  compare: { flexDirection: "row", gap: 10 },
  half: { flex: 1 },
  actions: { gap: 10 },
  primaryButton: { borderRadius: 12, paddingVertical: 14, alignItems: "center", backgroundColor: "#2F6F5E" },
  stopButton: { backgroundColor: "#B4462F" },
  primaryButtonText: { color: "#FFFFFF", fontWeight: "700", fontSize: 16 },
  secondaryButton: {
    borderRadius: 12,
    paddingVertical: 12,
    alignItems: "center",
    borderWidth: 1,
    borderColor: "#C9D5D0",
  },
  secondaryButtonText: { fontWeight: "700", fontSize: 15 },
  logButton: { alignItems: "center", paddingVertical: 8 },
});
