import { tryFormatKeyIdFingerprint } from './cryptoVerify';
import type { SignerKeySource, VerificationCheckStatus } from '../types/aerialproof';

export function formatCheckStatus(status: VerificationCheckStatus): string {
  switch (status) {
    case 'pass':
      return 'PASS';
    case 'fail':
      return 'FAIL';
    case 'not_run':
      return 'Not run';
    case 'unavailable':
      return 'Unavailable';
  }
}

export function formatZipSafetyBadge(status: VerificationCheckStatus): string {
  switch (status) {
    case 'pass':
      return 'PASSED';
    case 'fail':
      return 'REJECTED';
    case 'not_run':
      return 'Not run';
    case 'unavailable':
      return 'Unavailable';
  }
}

export function formatVerifiedCountRow(
  status: VerificationCheckStatus,
  verifiedCount: number | null,
  totalCount: number | null,
  mode: 'verified' | 'fraction',
): string {
  if (verifiedCount === null || (mode === 'fraction' && totalCount === null)) {
    return formatCheckStatus(status);
  }
  if (mode === 'fraction') {
    const base = `${verifiedCount}/${totalCount}`;
    return status === 'fail' ? `${base} · FAIL` : base;
  }
  if (totalCount !== null && verifiedCount !== totalCount) {
    return `${verifiedCount}/${totalCount} verified · FAIL`;
  }
  return status === 'fail' ? `${verifiedCount} verified · FAIL` : `${verifiedCount} verified`;
}

export function formatSignerKeySource(source: SignerKeySource): string {
  switch (source) {
    case 'embedded':
      return 'Embedded in bundle';
    case 'trusted_file':
      return 'Supplied trusted key';
    case 'not_checked':
      return 'Not checked';
    case 'unavailable':
      return 'Unavailable';
  }
}

export function formatSignerFingerprintDisplay(
  fingerprint: string | null | undefined,
  keyId: string | null | undefined,
): string {
  return fingerprint ?? tryFormatKeyIdFingerprint(keyId) ?? 'Unavailable';
}
