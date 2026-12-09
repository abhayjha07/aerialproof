import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { StaticDemoSnapshot } from '../../types/aerialproof';
import { BenchmarkPolicyTab } from './BenchmarkPolicyTab';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SNAPSHOT_PATH = path.resolve(__dirname, '../../../public/demo/demo_snapshot.json');
const EVAL_REPORT_PATH = path.resolve(__dirname, '../../../public/demo/evaluation_report.json');

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === 'undefined') {
    globalThis.ResizeObserver = class ResizeObserver {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  }
});

beforeEach(() => {
  const measure = Element.prototype.getBoundingClientRect;
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    return this.classList.contains('recharts-responsive-container')
      ? new DOMRect(0, 0, 640, 320)
      : measure.call(this);
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function loadSnapshot(): StaticDemoSnapshot {
  return JSON.parse(readFileSync(SNAPSHOT_PATH, 'utf8')) as StaticDemoSnapshot;
}

describe('BenchmarkPolicyTab (AP-19 multi-seed & fallback)', () => {
  it('loads precomputed ap19.v1 report lazily, distinguishes unavailable from zero, and matches splice JSON rows', async () => {
    const snap = loadSnapshot();
    const evalJsonText = readFileSync(EVAL_REPORT_PATH, 'utf8');
    const evalJson = JSON.parse(evalJsonText);
    const spliceFromJson = evalJson.statistical_detection.find(
      (item: { attack_name: string }) => item.attack_name === 'splice',
    );

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(evalJsonText, { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );

    render(
      <BenchmarkPolicyTab
        mode="STATIC DEMO"
        benchmark={snap.benchmark}
        policy={snap.policy}
        policyDigest={snap.policy_digest}
        onRunBenchmark={vi.fn()}
        busyAction={null}
      />,
    );

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain('evaluation_report.json');
    expect(await screen.findByText(/Precomputed multi-seed evaluation \(ap19\.v1/)).toBeTruthy();
    expect(screen.getByText('Local fixture benchmark')).toBeTruthy();
    expect(screen.getByText('ap19.v1')).toBeTruthy();
    expect(screen.getByText(String(evalJson.population.independent_source_count))).toBeTruthy();
    expect(screen.getByText(String(evalJson.population.total_derived_samples_across_seeds))).toBeTruthy();
    expect(screen.getAllByText(/Held-out predictive metrics unavailable/).length).toBeGreaterThanOrEqual(1);

    // Spot-check splice detector row & policy escalation row against actual JSON values.
    const detTable = screen.getByRole('table', { name: 'Multi-seed per-image detector performance' });
    const spliceDetRow = within(detTable).getByRole('row', { name: /splice/i });
    expect(within(spliceDetRow).getByText(`${spliceFromJson.detector_denominators.positive_denominator} pos / ${spliceFromJson.detector_denominators.negative_denominator} neg`)).toBeTruthy();
    expect(within(spliceDetRow).getAllByText(`${spliceFromJson.detector.precision.toFixed(3)} (n=${spliceFromJson.detector_denominators.precision_denominator})`).length).toBeGreaterThanOrEqual(1);
    expect(within(spliceDetRow).getAllByText(`${spliceFromJson.detector.recall.toFixed(3)} (n=${spliceFromJson.detector_denominators.recall_denominator})`).length).toBeGreaterThanOrEqual(1);
    expect(within(spliceDetRow).getByText(`${spliceFromJson.uncertainty.independent_units} eligible orig / ${spliceFromJson.uncertainty.total_observations} obs`)).toBeTruthy();
    expect(within(spliceDetRow).getByText('Unavailable')).toBeTruthy();

    const polTable = screen.getByRole('table', { name: 'Multi-seed per-image policy escalation' });
    const splicePolRow = within(polTable).getByRole('row', { name: /^splice/i });
    expect(within(splicePolRow).getByText(`${spliceFromJson.policy_denominators.positive_denominator} pos / ${spliceFromJson.policy_denominators.negative_denominator} neg`)).toBeTruthy();
    expect(within(splicePolRow).getByText(`${spliceFromJson.policy_escalation.precision.toFixed(3)} (n=${spliceFromJson.policy_denominators.precision_denominator})`)).toBeTruthy();
    expect(within(splicePolRow).getByText(`${spliceFromJson.policy_escalation.recall.toFixed(3)} (n=${spliceFromJson.policy_denominators.recall_denominator})`)).toBeTruthy();

    // Toggle to single-seed view and back cleanly.
    fireEvent.click(screen.getByRole('button', { name: /Show single-seed/i }));
    expect(screen.getByTestId('benchmark-report-label').textContent).toContain('Single-seed synthetic benchmark');
    fireEvent.click(screen.getByRole('button', { name: /Show multi-seed/i }));
    expect(screen.getByTestId('benchmark-report-label').textContent).toContain('Precomputed multi-seed evaluation');
  });

  it('distinguishes undefined null precision/intervals from numeric zero', async () => {
    const snap = loadSnapshot();
    const evalJson = JSON.parse(readFileSync(EVAL_REPORT_PATH, 'utf8'));
    evalJson.statistical_detection[0] = {
      ...evalJson.statistical_detection[0],
      detector: {
        true_positives: 0,
        false_positives: 0,
        false_negatives: 3,
        true_negatives: 33,
        precision: null,
        recall: 0.0,
        f1: 0.0,
      },
      detector_denominators: {
        positive_denominator: 3,
        negative_denominator: 33,
        precision_denominator: 0,
        recall_denominator: 3,
      },
    };
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify(evalJson), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );

    render(
      <BenchmarkPolicyTab
        mode="STATIC DEMO"
        benchmark={snap.benchmark}
        policy={snap.policy}
        policyDigest={snap.policy_digest}
        onRunBenchmark={vi.fn()}
        busyAction={null}
      />,
    );

    const detTable = await screen.findByRole('table', { name: 'Multi-seed per-image detector performance' });
    const spliceDetRow = within(detTable).getByRole('row', { name: /splice/i });
    expect(within(spliceDetRow).getAllByText('Unavailable').length).toBeGreaterThanOrEqual(2);
    expect(within(spliceDetRow).getByText('0.000 (n=3)')).toBeTruthy();
    expect(within(spliceDetRow).getByText('0.000')).toBeTruthy();
  });

  it('preserves single-seed view when multi-seed evaluation report is unavailable', async () => {
    const snap = loadSnapshot();
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('Not found', { status: 404 }));

    render(
      <BenchmarkPolicyTab
        mode="STATIC DEMO"
        benchmark={snap.benchmark}
        policy={snap.policy}
        policyDigest={snap.policy_digest}
        onRunBenchmark={vi.fn()}
        busyAction={null}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId('benchmark-report-label').textContent).toContain(
        'Multi-seed report unavailable',
      );
    });
    expect(screen.getByRole('table', { name: 'Synthetic per-image detector performance' })).toBeTruthy();
  });
});
