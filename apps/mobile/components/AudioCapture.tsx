import { router, type Href } from "expo-router";
import { useEffect, useState } from "react";
import { ActivityIndicator, Alert, Platform, Pressable, StyleSheet } from "react-native";
import {
  AudioModule,
  RecordingPresets,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
} from "expo-audio";
import * as DocumentPicker from "expo-document-picker";

import { Text, View } from "@/components/Themed";
import { persistAnalysisAudio, saveAnalysisHistory } from "@/lib/analysisStore";
import {
  contentTypeForExtension,
  extensionFromName,
  submitAudio,
} from "@/lib/recordings";
import { analyzeSpeech, BASE_URL, checkSpeechApiHealth } from "@/lib/services/speechApi";
import { MIN_RECORDING_DURATION_MS, type RecordingSource } from "@/lib/types";

function formatDuration(durationMillis: number) {
  const totalSeconds = Math.floor(durationMillis / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${seconds.toString().padStart(2, "0")}`;
}

function defaultHistoryTitle(source: RecordingSource, name?: string) {
  if (name && name.trim().length > 0) {
    return name.replace(/\.[^.]+$/, "");
  }
  const now = new Date();
  const hh = String(now.getHours()).padStart(2, "0");
  const mm = String(now.getMinutes()).padStart(2, "0");
  return source === "record" ? `음성 녹음 · ${hh}:${mm}` : `업로드 파일 · ${hh}:${mm}`;
}

export function AudioCapture({
  onComplete,
  mode = "analysis",
}: {
  onComplete?: () => void;
  mode?: "recording" | "analysis";
}) {
  const recorder = useAudioRecorder({
    ...RecordingPresets.HIGH_QUALITY,
    directory: "document",
  });
  const recorderState = useAudioRecorderState(recorder);
  const [phase, setPhase] = useState<"idle" | "uploading" | "analyzing">("idle");
  const [error, setError] = useState<string | null>(null);
  const [healthLabel, setHealthLabel] = useState<"checking" | "online" | "offline">("checking");
  const busy = phase !== "idle";

  const checkHealth = () => {
    setHealthLabel("checking");
    checkSpeechApiHealth()
      .then(() => {
        setHealthLabel("online");
      })
      .catch(() => {
        setHealthLabel("offline");
      });
  };

  useEffect(() => {
    if (mode !== "analysis") return;

    let active = true;

    checkSpeechApiHealth()
      .then(() => {
        if (active) setHealthLabel("online");
      })
      .catch(() => {
        if (active) setHealthLabel("offline");
      });

    return () => {
      active = false;
    };
  }, [mode]);

  async function send(input: {
    uri: string;
    file?: Blob;
    source: RecordingSource;
    extension: string;
    name?: string;
    contentType: string;
    durationMs?: number;
  }) {
    setError(null);
    setPhase(mode === "analysis" ? "analyzing" : "uploading");
    try {
      if (mode === "analysis") {
        const result = await analyzeSpeech({
          audio: {
            uri: input.uri,
            file: input.file,
            name: input.name ?? `speech-input.${input.extension}`,
            mimeType: input.contentType,
          },
        });

        const token = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
        const audioUri = await persistAnalysisAudio(token, input.uri, input.extension);
        await saveAnalysisHistory({
          id: token,
          title: defaultHistoryTitle(input.source, input.name),
          source: input.source,
          result,
          audioUri,
        });
        onComplete?.();
        router.push((`/analysis-result?token=${encodeURIComponent(token)}` as Href));
        return;
      }

      const recordingId = await submitAudio({
        uri: input.uri,
        file: input.file,
        source: input.source,
        extension: input.extension,
        contentType: input.contentType,
        durationMs: input.durationMs,
        onPhase: setPhase,
      });
      onComplete?.();
      router.push(`/recording/${recordingId}` as Href);
    } catch (caught) {
      const message =
        caught instanceof Error ? caught.message : "Could not process this recording";
      setError(message);
      if (mode === "analysis") {
        Alert.alert("분석에 실패했습니다", message);
      }
    } finally {
      setPhase("idle");
    }
  }

  async function startRecording() {
    setError(null);
    const permission = await AudioModule.requestRecordingPermissionsAsync();
    if (!permission.granted) {
      setError("Microphone access is required to record.");
      return;
    }

    await setAudioModeAsync({
      playsInSilentMode: true,
      allowsRecording: true,
    });
    await recorder.prepareToRecordAsync();
    recorder.record();
  }

  async function stopRecording() {
    const durationMillis = recorder.getStatus().durationMillis;
    await recorder.stop();
    const uri = recorder.uri;
    if (!uri || durationMillis < MIN_RECORDING_DURATION_MS) {
      setError("Record for at least a second, then stop.");
      return;
    }

    const recordedOnWeb = Platform.OS === "web";
    const extension = recordedOnWeb ? "webm" : extensionFromName(uri, "m4a");
    await send({
      uri,
      source: "record",
      extension,
      contentType: recordedOnWeb ? "audio/webm" : contentTypeForExtension(extension),
      durationMs: durationMillis,
    });
  }

  async function pickAudioFile() {
    setError(null);
    const picked = await DocumentPicker.getDocumentAsync({
      type: "audio/*",
      copyToCacheDirectory: true,
      base64: false,
    });
    if (picked.canceled) return;

    const asset = picked.assets[0];
    const extension = extensionFromName(asset.name, "m4a");
    await send({
      uri: asset.uri,
      file: asset.file,
      source: "upload",
      extension,
      name: asset.name,
      contentType: asset.mimeType ?? contentTypeForExtension(extension),
    });
  }

  const status = recorderState.isRecording
    ? `Recording ${formatDuration(recorderState.durationMillis)}`
    : phase === "uploading"
      ? "Uploading audio..."
      : phase === "analyzing"
        ? "분석 중..."
        : null;

  return (
    <View style={styles.wrap}>
      {mode === "analysis" ? (
        <Pressable style={styles.healthCard} onPress={checkHealth}>
          <View
            style={[
              styles.healthBadge,
              healthLabel === "online"
                ? styles.healthOnline
                : healthLabel === "offline"
                  ? styles.healthOffline
                  : styles.healthChecking,
            ]}
          />
          <View style={styles.healthCopy}>
            <Text style={styles.healthLabel}>
              분석 서버:{" "}
              {healthLabel === "online"
                ? "연결됨"
                : healthLabel === "offline"
                  ? "오프라인 (눌러서 다시 확인)"
                  : "확인 중"}
            </Text>
            <Text style={styles.healthUrl}>{BASE_URL}</Text>
          </View>
        </Pressable>
      ) : null}
      <View style={styles.actions}>
        <Pressable
          style={[styles.primary, (busy || recorderState.isRecording) && styles.disabled]}
          disabled={busy || recorderState.isRecording}
          onPress={() => {
            startRecording().catch((caught: unknown) => {
              setError(caught instanceof Error ? caught.message : "Could not start recording");
            });
          }}>
          <Text style={styles.primaryLabel}>Record conversation</Text>
        </Pressable>
        {recorderState.isRecording ? (
          <Pressable style={styles.stop} onPress={() => {
            stopRecording().catch((caught: unknown) => {
              setError(caught instanceof Error ? caught.message : "Could not stop recording");
            });
          }}>
            <Text style={styles.primaryLabel}>Stop and analyze</Text>
          </Pressable>
        ) : (
          <Pressable
            style={[styles.secondary, busy && styles.disabled]}
            disabled={busy}
            onPress={() => {
              pickAudioFile().catch((caught: unknown) => {
                setError(caught instanceof Error ? caught.message : "Could not open the audio file");
              });
            }}>
            <Text style={styles.secondaryLabel}>Upload audio</Text>
          </Pressable>
        )}
      </View>
      {status ? (
        <View style={styles.statusRow}>
          {busy ? <ActivityIndicator color="#0E7C66" /> : null}
          <Text style={styles.status}>{status}</Text>
        </View>
      ) : null}
      {error ? <Text style={styles.error}>{error}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    gap: 12,
    backgroundColor: "transparent",
  },
  healthCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    borderRadius: 14,
    padding: 14,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#C9D5D0",
  },
  healthBadge: {
    width: 10,
    height: 10,
    borderRadius: 999,
  },
  healthOnline: {
    backgroundColor: "#0E9F6E",
  },
  healthOffline: {
    backgroundColor: "#D64545",
  },
  healthChecking: {
    backgroundColor: "#D2A431",
  },
  healthCopy: {
    flex: 1,
    gap: 2,
    backgroundColor: "transparent",
  },
  healthLabel: {
    fontSize: 14,
    fontWeight: "600",
  },
  healthUrl: {
    fontSize: 12,
    opacity: 0.65,
  },
  actions: {
    gap: 10,
  },
  primary: {
    backgroundColor: "#0E7C66",
    borderRadius: 14,
    paddingVertical: 16,
    alignItems: "center",
  },
  stop: {
    backgroundColor: "#9B3A3A",
    borderRadius: 14,
    paddingVertical: 16,
    alignItems: "center",
  },
  primaryLabel: {
    color: "#fff",
    fontSize: 16,
    fontWeight: "600",
  },
  secondary: {
    borderRadius: 14,
    paddingVertical: 16,
    alignItems: "center",
    borderWidth: 1,
    borderColor: "#0E7C66",
  },
  secondaryLabel: {
    color: "#0E7C66",
    fontSize: 16,
    fontWeight: "600",
  },
  disabled: {
    opacity: 0.45,
  },
  statusRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    backgroundColor: "transparent",
  },
  status: {
    fontSize: 15,
  },
  error: {
    color: "#9B3A3A",
    lineHeight: 20,
  },
});
