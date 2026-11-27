import { Component, type ReactNode } from 'react';

interface State {
  failed: boolean;
}

/** A page that cannot load must not blank the window. No error details are shown or logged. */
export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  override state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="alert m-6">
        <p>This screen could not be shown. Your files were not changed. Choose another screen, or try again.</p>
        <button type="button" className="button" onClick={() => this.setState({ failed: false })}>Try again</button>
      </div>
    );
  }
}
