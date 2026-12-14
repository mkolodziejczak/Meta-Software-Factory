import { Component, type ErrorInfo, type ReactNode } from "react";

/** A page that throws shows what broke instead of a blank screen. */
export default class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null; stack: string }> {
  state = { error: null as Error | null, stack: "" };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    this.setState({ stack: info.componentStack ?? "" });
    console.error("page crashed", error, info.componentStack);
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null, stack: "" });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="p-6">
        <div className="mb-2 text-[15px] font-semibold text-err">This page crashed</div>
        <div className="mb-3 text-[12.5px] text-ink-2">Copy this and send it to whoever maintains the studio. The rest of the app still works.</div>
        <pre className="code select-all whitespace-pre-wrap text-[11px]">{String(this.state.error?.stack || this.state.error)}{"\n"}{this.state.stack}</pre>
        <button className="btn mt-3" onClick={() => this.setState({ error: null, stack: "" })}>try again</button>
      </div>
    );
  }
}
