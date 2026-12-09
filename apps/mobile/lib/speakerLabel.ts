import type { LearningSentence } from "@/lib/types";

export function speakerLabel(sentence: Pick<LearningSentence, "speaker" | "speakerRole">) {
  const letter = sentence.speaker ?? (sentence.speakerRole === "self" ? "A" : "B");
  const role = sentence.speakerRole === "self" || letter === "A" ? "나" : "현지인";
  return `화자 ${letter} · ${role}`;
}
