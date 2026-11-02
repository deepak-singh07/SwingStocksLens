import { Component, type ReactNode } from "react";

/** Last line of defence: if a page throws while drawing, say so and offer a reload
 * instead of leaving a blank screen. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="app">
        <p className="banner bad" role="alert">
          Something went wrong showing this page. Your picks are safe on the server.{" "}
          <button className="link" onClick={() => window.location.reload()}>Reload</button>
        </p>
      </div>
    );
  }
}
