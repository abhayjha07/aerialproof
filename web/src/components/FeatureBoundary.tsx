import { Component, type ReactNode } from 'react';

// A missing optional chunk must not discard the open image. React caches rejected lazy imports.
export default class FeatureBoundary extends Component<{
  children: ReactNode;
  feature: string;
  dismiss?: () => void;
}> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div
        role="alert"
        className={
          this.props.dismiss ? 'fixed inset-x-4 top-4 z-50 rounded-lg bg-slate-900 p-4 text-white' : 'p-3'
        }
      >
        {this.props.feature} unavailable. Save your work and reload when connected.{' '}
        {this.props.dismiss && (
          <button className="underline" onClick={this.props.dismiss}>
            Dismiss
          </button>
        )}
      </div>
    );
  }
}
