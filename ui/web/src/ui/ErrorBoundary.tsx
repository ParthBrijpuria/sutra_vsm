import { Component, type ErrorInfo, type ReactNode } from "react";
import { Callout } from "./Feedback";

/** Catches a render error in one region (a page or a run tab) so the rest of the app keeps
 *  working. Shows an err Callout with the message and a Retry button. Remount it with a `key`
 *  (e.g. the tab id) to reset it on navigation. */
export class ErrorBoundary extends Component<{ children: ReactNode; title?: string }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("UI error boundary:", error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <Callout
        tone="err"
        title={this.props.title ?? "This section failed to render"}
        action={<button type="button" className="ui-btn ui-btn-secondary ui-btn-sm" onClick={() => this.setState({ error: null })}>Retry</button>}
      >
        <span className="ui-mono">{error.message}</span>
      </Callout>
    );
  }
}
