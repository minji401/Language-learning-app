import { Router } from "express";
import { z } from "zod";

import { getIncludeSelfUtterances } from "../data/profiles";
import {
  claimAutomaticReanalysis,
  createRecording,
  getRecording,
  listRecordings,
  listSentencesForRecording,
  replaceSentences,
  updateRecordingStatus,
} from "../data/recordings";
import { asyncHandler, HttpError } from "../http";
import { requireUser } from "../middleware/requireUser";
import { MIN_RECORDING_DURATION_MS } from "../shared";
import { analyzeTranscript } from "../services/analysis";
import { downloadRecording, transcribeAudio } from "../services/transcription";

const createSchema = z.object({
  title: z.string().trim().min(1).max(120).optional(),
  source: z.enum(["record", "upload"]),
  audioPath: z.string().trim().min(1),
  durationMs: z.number().int().nonnegative().optional(),
});

export const recordingsRouter = Router();

recordingsRouter.use(requireUser);

recordingsRouter.get(
  "/",
  asyncHandler(async (req, res) => {
    const recordings = await listRecordings(req.userId!);
    res.json({ recordings });
  }),
);

recordingsRouter.post(
  "/",
  asyncHandler(async (req, res) => {
    const input = createSchema.parse(req.body);
    const userId = req.userId!;
    if (!input.audioPath.startsWith(`${userId}/`)) {
      throw new HttpError(400, "audioPath must live under the signed-in user's folder");
    }
    if (input.durationMs != null && input.durationMs < MIN_RECORDING_DURATION_MS) {
      throw new HttpError(400, "Recording must be at least 1 second");
    }

    const recording = await createRecording(userId, input);
    res.status(201).json({ recording });
  }),
);

recordingsRouter.get(
  "/:id",
  asyncHandler(async (req, res) => {
    const userId = req.userId!;
    const recordingId = req.params.id;
    const [recording, sentences] = await Promise.all([
      getRecording(userId, recordingId),
      listSentencesForRecording(userId, recordingId),
    ]);
    res.json({ recording, sentences });
  }),
);

recordingsRouter.post(
  "/:id/process",
  asyncHandler(async (req, res) => {
    const userId = req.userId!;
    const recordingId = req.params.id;
    const recording = await getRecording(userId, recordingId);

    if (recording.status === "transcribing" || recording.status === "analyzing") {
      throw new HttpError(409, "This recording is already being processed");
    }
    if (recording.status === "ready") {
      const sentences = await listSentencesForRecording(userId, recordingId);
      res.json({ recording, sentences });
      return;
    }

    try {
      await updateRecordingStatus(userId, recordingId, {
        status: "transcribing",
        transcript: null,
        errorMessage: null,
      });

      const filename = recording.audioPath.split("/").pop() || "audio.m4a";
      const audio = await downloadRecording(recording.audioPath);
      const transcribed = await transcribeAudio(audio, filename);

      await updateRecordingStatus(userId, recordingId, {
        status: "analyzing",
        transcript: transcribed.text,
        speakerTranscript: transcribed.speakerTranscript || null,
        errorMessage: null,
      });

      const includeSelfUtterances = await getIncludeSelfUtterances(userId);
      const extracted = await analyzeTranscript(transcribed.speakerTranscript || transcribed.text, {
        includeSelfUtterances,
      });
      await replaceSentences(userId, recordingId, extracted.sentences);
      await updateRecordingStatus(userId, recordingId, {
        status: "ready",
        transcript: transcribed.text,
        speakerTranscript: transcribed.speakerTranscript || extracted.speakerTranscript,
        errorMessage: null,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Processing failed";
      await updateRecordingStatus(userId, recordingId, {
        status: "failed",
        errorMessage: message,
      });
      throw error;
    }

    const [updated, sentences] = await Promise.all([
      getRecording(userId, recordingId),
      listSentencesForRecording(userId, recordingId),
    ]);
    res.json({ recording: updated, sentences });
  }),
);

recordingsRouter.post(
  "/:id/reanalyze",
  asyncHandler(async (req, res) => {
    const userId = req.userId!;
    const recordingId = req.params.id;
    const recording = await getRecording(userId, recordingId);

    const source = recording.speakerTranscript || recording.transcript;
    if (!source) {
      throw new HttpError(400, "This recording has no transcript to analyze");
    }
    if (recording.status === "transcribing" || recording.status === "analyzing") {
      throw new HttpError(409, "This recording is already being processed");
    }

    const claimed = await claimAutomaticReanalysis(userId, recordingId);
    if (!claimed) {
      const [current, sentences] = await Promise.all([
        getRecording(userId, recordingId),
        listSentencesForRecording(userId, recordingId),
      ]);
      res.json({ recording: current, sentences });
      return;
    }

    try {
      await updateRecordingStatus(userId, recordingId, {
        status: "analyzing",
        errorMessage: null,
      });

      const includeSelfUtterances = await getIncludeSelfUtterances(userId);
      const extracted = await analyzeTranscript(source, { includeSelfUtterances });
      await replaceSentences(userId, recordingId, extracted.sentences);
      await updateRecordingStatus(userId, recordingId, {
        status: "ready",
        ...(recording.speakerTranscript ? {} : { speakerTranscript: extracted.speakerTranscript }),
        errorMessage: null,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : "Processing failed";
      await updateRecordingStatus(userId, recordingId, {
        status: recording.status === "ready" ? "ready" : "failed",
        errorMessage: recording.status === "ready" ? null : message,
      });
      throw error;
    }

    const [updated, sentences] = await Promise.all([
      getRecording(userId, recordingId),
      listSentencesForRecording(userId, recordingId),
    ]);
    res.json({ recording: updated, sentences });
  }),
);
