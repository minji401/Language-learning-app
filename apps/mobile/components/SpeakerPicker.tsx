import { useState } from "react";
import { ActivityIndicator, Pressable, StyleSheet } from "react-native";

import { EvidencePlayer, formatClock } from "@/components/RecommendationCard";
import { Text, View } from "@/components/Themed";
import type { CardStatus } from "@/lib/types/speechAnalysis";

function speakerName(speaker: string) {
  const match = speaker.trim().toUpperCase().match(/^SPEAKER[_\s-]*([A-Z0-9]+)$/);
  return match?.[1] ? `화자 ${match[1]}` : speaker;
}

/**
 * 화자가 여럿인 녹음에서 진행자가 화자별 짧은 구간을 듣고 본인 화자를 지정합니다.
 * 가장 오래 말한 화자는 기본 제안으로만 표시하고, 고르기 전에는 카드를 만들지 않습니다.
 */
export function SpeakerPicker({
  status,
  audioUri,
  onPick,
  onMarkFailed,
}: {
  status: CardStatus;
  audioUri?: string;
  onPick: (speaker: string) => Promise<void>;
  onMarkFailed: () => Promise<void>;
}) {
  const [selected, setSelected] = useState<string | null>(status.suggested_speaker);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirm() {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      await onPick(selected);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function markFailed() {
    setBusy(true);
    setError(null);
    try {
      await onMarkFailed();
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={styles.box}>
      <Text style={styles.title}>본인 목소리를 골라 주세요</Text>
      <Text style={styles.body}>
        녹음에 여러 사람이 있어요. 화자마다 짧은 구간을 듣고 본인을 고르면 그 사람의 말로만 카드를 만들어요.
      </Text>
      {!audioUri ? (
        <Text style={styles.meta}>이 기록에는 원본 녹음이 없어 구간을 들을 수 없어요. 문장을 보고 골라 주세요.</Text>
      ) : null}

      {status.speakers.map((option) => {
        const isSelected = selected === option.speaker;
        const isSuggested = status.suggested_speaker === option.speaker;
        return (
          <Pressable
            key={option.speaker}
            accessibilityRole="radio"
            accessibilityState={{ selected: isSelected }}
            onPress={() => setSelected(option.speaker)}
            style={[styles.option, isSelected && styles.optionSelected]}
          >
            <View style={styles.optionHeader}>
              <Text style={styles.optionName}>
                {isSelected ? "● " : "○ "}
                {speakerName(option.speaker)}
              </Text>
              <Text style={styles.meta}>
                말한 시간 {Math.round(option.total_ms / 1000)}초{isSuggested ? " · 기본 제안" : ""}
              </Text>
            </View>
            {option.sample_text ? (
              <Text style={styles.sample} numberOfLines={2}>
                {formatClock(option.sample_start_ms)} · “{option.sample_text}”
              </Text>
            ) : null}
            {audioUri ? (
              <EvidencePlayer
                uri={audioUri}
                startMs={option.sample_start_ms}
                endMs={option.sample_end_ms}
                label="▶ 이 사람 구간 듣기"
              />
            ) : null}
          </Pressable>
        );
      })}

      {error ? <Text style={styles.error}>카드를 다시 고르지 못했어요: {error}</Text> : null}

      {busy ? (
        <ActivityIndicator color="#0E7C66" />
      ) : (
        <>
          <Pressable
            accessibilityRole="button"
            disabled={!selected}
            onPress={confirm}
            style={[styles.primaryButton, !selected && styles.disabled]}
          >
            <Text style={styles.primaryButtonText}>이 사람이 본인이에요</Text>
          </Pressable>
          <Pressable accessibilityRole="button" onPress={markFailed} style={styles.secondaryButton}>
            <Text style={styles.secondaryButtonText}>화자 구분이 맞지 않아요</Text>
          </Pressable>
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { borderRadius: 16, padding: 16, gap: 10, borderWidth: 1, borderColor: "#DCE4E0" },
  title: { fontSize: 17, fontWeight: "700" },
  body: { fontSize: 15, lineHeight: 22 },
  meta: { fontSize: 13, color: "#66736E" },
  error: { fontSize: 14, color: "#B4462F" },
  option: { borderRadius: 12, padding: 12, gap: 6, borderWidth: 1, borderColor: "#DCE4E0" },
  optionSelected: { borderColor: "#0E7C66", borderWidth: 2 },
  optionHeader: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  optionName: { fontSize: 15, fontWeight: "700" },
  sample: { fontSize: 14, lineHeight: 20 },
  primaryButton: { borderRadius: 12, paddingVertical: 14, alignItems: "center", backgroundColor: "#0E7C66" },
  primaryButtonText: { color: "#FFFFFF", fontWeight: "700", fontSize: 16 },
  disabled: { opacity: 0.4 },
  secondaryButton: {
    borderRadius: 12,
    paddingVertical: 12,
    alignItems: "center",
    borderWidth: 1,
    borderColor: "#C9D5D0",
  },
  secondaryButtonText: { fontWeight: "700", fontSize: 15 },
});
