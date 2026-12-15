// QuestionCard (DESIGN.md §2): the questions a run is waiting on, one at a time on one card.
// "Question 2 of 4", the question as the title, an optional context line, an answer field
// (pre-filled with a suggested answer when the event data has one), Next question (blue; the
// last one says Send answers) and Decide the rest for me (fills what is left with a plain
// "use your judgement" answer and sends everything). Presentational: the caller sends the answers.
import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Button, Dot, Kbd, Textarea } from "../../ui";
import "./cards.css";

export interface CardQuestion {
  question: string;
  /** One short line under the question: where it comes from or why it is asked. */
  context?: string;
  /** A suggested answer, pre-filled in the field. */
  suggested?: string;
}

/** What "Decide the rest for me" answers for every question the person left empty. */
export const DECIDE_FOR_ME = "Use your judgement and pick the sensible default.";

export function QuestionCard({ questions, onSubmit, busy = false, error, id, className }: {
  questions: CardQuestion[];
  /** Called once, with one answer per question (same order). */
  onSubmit: (answers: string[]) => void | Promise<void>;
  busy?: boolean;
  error?: string | null;
  id?: string;
  className?: string;
}) {
  const [at, setAt] = useState(0);
  const [answers, setAnswers] = useState(() => questions.map((q) => q.suggested ?? ""));
  const field = useRef<HTMLTextAreaElement>(null);
  const titleId = useId();
  const key = questions.map((q) => q.question).join("\n");
  // A new set of questions (the run asked again) starts over.
  useEffect(() => {
    setAt(0);
    setAnswers(questions.map((q) => q.suggested ?? ""));
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  const n = questions.length;
  if (!n) return null;
  const i = Math.min(at, n - 1);
  const q = questions[i];
  const last = i === n - 1;
  const value = answers[i] ?? "";

  const setValue = (v: string) => setAnswers((a) => a.map((x, j) => (j === i ? v : x)));
  const focus = () => requestAnimationFrame(() => field.current?.focus());

  function next(e?: FormEvent) {
    e?.preventDefault();
    if (busy || !value.trim()) return;
    if (last) onSubmit(answers.map((a) => a.trim()));
    else { setAt(i + 1); focus(); }
  }
  function decideRest() {
    if (busy) return;
    const filled = answers.map((a) => a.trim() || DECIDE_FOR_ME);
    setAnswers(filled);
    onSubmit(filled);
  }
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) next();
  };

  return (
    <section className={"qc" + (className ? ` ${className}` : "")} id={id} aria-labelledby={titleId} aria-busy={busy || undefined}>
      <div className="qc-label">
        <Dot tone="warn" attention />
        <span>Question {i + 1} of {n}</span>
      </div>
      <h2 className="qc-title" id={titleId}>{q.question}</h2>
      {q.context && <p className="qc-context">{q.context}</p>}
      <form className="qc-form" onSubmit={next}>
        <Textarea
          ref={field}
          rows={2}
          label="Your answer"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={onKey}
          placeholder={q.suggested ? undefined : "Type your answer. The run goes on with it."}
          disabled={busy}
        />
        {error && <p className="qc-error" role="alert">{error}</p>}
        <div className="qc-actions">
          <Button type="submit" variant="primary" loading={busy && !!value.trim()} disabled={!value.trim()}>
            {last ? (n === 1 ? "Send answer" : "Send answers") : "Next question"}
          </Button>
          <Button type="button" onClick={decideRest} disabled={busy}>Decide the rest for me</Button>
          {i > 0 && <Button type="button" variant="ghost" onClick={() => { setAt(i - 1); focus(); }} disabled={busy}>Back</Button>}
          <span className="qc-hint"><Kbd keys={["Mod", "Enter"]} /> {last ? "to send" : "for the next question"}</span>
        </div>
      </form>
    </section>
  );
}

/** The answer API takes one text. One question: the answer itself. Several: each question with
 *  its answer, numbered, so the kernel reads which answer belongs to which question. */
export function joinAnswers(questions: { question: string }[], answers: string[]): string {
  if (questions.length <= 1) return (answers[0] ?? "").trim();
  return questions.map((q, i) => `${i + 1}. ${q.question}\n${(answers[i] ?? "").trim()}`).join("\n\n");
}
