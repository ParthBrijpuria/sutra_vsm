// The QuestionCard bound to a run that waits for a human: the unit's open questions, sent through
// the existing answer API (POST /api/runs/<id>/answer, one text; see joinAnswers), then the page
// follows the same run again (resume), exactly as the old live-bar Answer form did.
import { useState } from "react";
import { api, type Unit } from "../../api";
import { toast } from "../../ui";
import { QuestionCard, joinAnswers, type CardQuestion } from "./QuestionCard";

/** The element id the header's Answer button focuses. */
export const QUESTION_CARD_ID = "rp-question";

type RawQuestion = Unit["questions"][number] & Record<string, unknown>;

const SOURCE_CONTEXT: Record<string, string> = {
  alarm: "An alarm reached the top of the run. It needs your call to go on.",
  s5: "This touches what the run is for, so it needs your call.",
  chooser: "A unit could not choose how to do its work and asks you.",
  restructure: "A change to the organisation needs your approval.",
  worker: "The worker asked this while working. Its work is kept and goes on after your answer.",
};

/** One card question from the kernel's question: the question, where it comes from, and a
 *  suggested answer when the event data carries one. */
export function toCardQuestion(q: RawQuestion): CardQuestion {
  const suggested = [q.suggested_answer, q.suggested, q.suggestion, q.default].find((v) => typeof v === "string" && v.trim()) as string | undefined;
  const src = (q.from === "worker" ? "worker" : q.source) ?? "";
  const context = SOURCE_CONTEXT[src] ?? (src ? `From the goal: ${src}` : undefined);
  return { question: q.question, context, suggested: suggested?.trim() };
}

export function RunQuestions({ id, unit, resume }: { id: string; unit: Unit | null | undefined; resume: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!unit || unit.status !== "needs_human" || !unit.questions?.length) return null;
  const questions = unit.questions.map((q) => toCardQuestion(q as RawQuestion));

  async function send(answers: string[]) {
    setBusy(true);
    setError(null);
    try {
      await api.answer(id, joinAnswers(questions, answers));
      toast({ title: "Answer sent", description: "The run goes on from where it stopped.", tone: "ok" });
      resume();
    } catch (err) {
      const msg = String((err as Error).message ?? err);
      setError(msg);
      toast({ title: "Couldn’t send the answer", description: msg, tone: "err" });
    } finally {
      setBusy(false);
    }
  }

  return <QuestionCard id={QUESTION_CARD_ID} questions={questions} onSubmit={send} busy={busy} error={error} />;
}
