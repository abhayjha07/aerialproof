import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { StaticDemoSnapshot, ImageForensicsReport } from '../types/aerialproof';
import { ForensicsInspectorTab } from './tabs/ForensicsInspectorTab';

const snapshot = JSON.parse(readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../public/demo/demo_snapshot.json'), 'utf8')) as StaticDemoSnapshot;
const sample = snapshot.samples['smp-000']!;

function renderSample(
  credential: ImageForensicsReport['c2pa'],
  flags: ImageForensicsReport['flags'] = [],
) {
  render(<ForensicsInspectorTab
    samplesOverview={snapshot.mission_detail.samples_overview}
    samplesById={{
      [sample.sample_id]: {
        ...sample,
        confidence_map: { ...sample.confidence_map, decision: 'VERIFIED_FOR_REVIEW' },
        forensics: { ...sample.forensics, flags, c2pa: credential },
      },
    }}
    selectedSampleId={sample.sample_id}
    onSelectSample={vi.fn()}
  />);
  return within(screen.getByRole('complementary', { name: 'Image findings' }));
}

afterEach(cleanup);

describe('SRM findings', () => {
  const hint = {
    code: 'SRM_NOISE_INCONSISTENCY',
    severity: 'INFO',
    layer: 'spatial',
    message: 'Elevated SRM block noise variance inconsistency',
    metrics: {},
  } as const;

  it('shows the hint separately from a review flag', () => {
    const findings = renderSample(sample.forensics.c2pa, [hint]);
    const advisories = findings.getByRole('heading', { name: 'SRM advisory' }).parentElement!;
    expect(within(advisories).getByText(hint.message)).toBeTruthy();
    const review = findings.getByRole('heading', { name: 'Needs review' }).parentElement!;
    expect(within(review).getByText(/No review flags/)).toBeTruthy();
    expect(within(review).queryByText(hint.message)).toBeNull();
  });

  it('keeps a JPEG integrity finding in Needs review alongside the advisory', () => {
    const findings = renderSample(sample.forensics.c2pa, [hint, {
      code: 'JPEG_TRAILING_BYTES', severity: 'CRITICAL', layer: 'container', message: 'Trailing bytes', metrics: {},
    }]);
    const review = findings.getByRole('heading', { name: 'Needs review' }).parentElement!;
    expect(within(review).getByText(/extra data after the JPEG ends/)).toBeTruthy();
    expect(within(review).queryByText(hint.message)).toBeNull();
    expect(findings.getByText(hint.message)).toBeTruthy();
  });
});

describe('sample credential findings', () => {
  it('shows invalid credentials as an actionable finding even with no other flags', () => {
    const findings = renderSample({ status: 'invalid', detail: 'C2PA reader reported invalid manifest' });
    expect(findings.getByText('C2PA · Credential check failed')).toBeTruthy();
    expect(findings.getByText('C2PA reader reported invalid manifest')).toBeTruthy();
    expect(findings.getByText(/request the original image/)).toBeTruthy();
    expect(findings.queryByText(/No review flags/)).toBeNull();
  });

  it.each([
    [sample.forensics.c2pa, 'No credential found'],
    [undefined, 'Credential check unavailable'],
    [{ status: 'present_unvalidated', detail: 'Embedded JUMBF indicator only' }, 'Credential detected · validation or trust incomplete'],
    [{ status: 'present_unvalidated', detail: 'SDK did not establish signer trust' }, 'Credential detected · validation or trust incomplete'],
    [{ status: 'validated', detail: 'SDK verified embedded active manifest under configured trust policy' }, 'Validated under the configured trust policy'],
  ] as const)('shows the reported credential outcome without adding a review flag', (credential, label) => {
    const findings = renderSample(credential);
    expect(findings.getByText(`C2PA · ${label}`)).toBeTruthy();
    if (credential?.status === 'present_unvalidated') {
      expect(findings.getByText(credential.detail)).toBeTruthy();
    }
    expect(findings.getByText(/No review flags/)).toBeTruthy();
    expect(findings.queryByText(/Credential check failed/)).toBeNull();
  });
});
