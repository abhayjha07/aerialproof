import { useId, useState } from 'react';
import type { ImageForensicsReport } from '../types/aerialproof';

const CREDENTIAL_LABELS = {
  absent: 'No credential found',
  present_unvalidated: 'Credential detected · validation or trust incomplete',
  validated: 'Validated under the configured trust policy',
} as const;

const SRM_CODES = new Set(['SRM_NOISE_INCONSISTENCY', 'SRM_KURTOSIS_ANOMALY']);

export function ImageFindings({
  review,
  advisories = [],
  checked,
  unavailable,
  credential,
  reviewFirst = false,
}: {
  review: string[];
  advisories?: string[];
  checked: string[];
  unavailable: string[];
  credential?: ImageForensicsReport['c2pa'];
  reviewFirst?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const moreId = useId();
  const failedCredential = credential?.status === 'invalid' ? credential : null;
  const findings = [...new Set(review)];
  const initialCount = failedCredential ? 3 : 4;
  const remaining = findings.slice(initialCount);
  const unavailableChecks = credential ? unavailable : ['C2PA · Credential check unavailable', ...unavailable];
  const ReviewHeading = reviewFirst ? 'h2' : 'h3';

  return (
    <aside aria-label="Image findings" className="min-w-0 space-y-4 rounded-lg border border-white/10 bg-[#0B1016] p-4 text-sm [overflow-wrap:anywhere]">
      <div className="assessment"><strong>{failedCredential||findings.length?'Review recommended':'Origin undetermined'}</strong>
        {failedCredential||findings.length?'Check the findings against the source file and its history.':'Available checks cannot establish how this image was created.'}</div>
      <details className="credential">
        <summary>Content credentials · {credential?.status==='validated'?'Trusted':credential?.status==='invalid'?'Check failed':credential?.status==='present_unvalidated'?'Indicator found':credential?'None detected':'Unavailable'}</summary>
        <p>Scope · {credential?.detail??'JPEG credential checks require the Python engine. Other formats are outside this check.'}</p>
        <p>{credential?.status==='validated'?'The embedded active manifest passed the configured signer trust policy.':'Signer trust has not been established. A JPEG APP11 marker alone cannot verify a signature.'}</p>
        <p>Missing credentials do not imply editing. A verified record cannot confirm that a depicted event occurred.</p>
      </details>
      <div>
        {!reviewFirst && <h2 className="font-display text-lg font-semibold">Findings</h2>}
        <ReviewHeading className={`mb-2 font-semibold ${reviewFirst ? 'font-display text-base' : 'mt-3 text-sm'} ${failedCredential || findings.length ? 'text-[#E6A74B]' : 'text-[#DCEAF2]'}`}>{failedCredential||findings.length?'Needs review':'Review flags'}</ReviewHeading>
        {failedCredential && (
          <div className="mb-2 rounded border border-[#E35D5B]/40 p-2">
            <p className="font-semibold text-[#E35D5B]">C2PA · Credential check failed</p>
            <p>{failedCredential.detail}</p>
            <p className="mt-1 text-xs text-[#A9B8C5]">Review the failure and request the original image if available.</p>
          </div>
        )}
        {findings.length > 0
          ? <FindingList items={findings.slice(0, initialCount)} />
          : !failedCredential && <p className="text-[#A9B8C5]">No review flags from the available checks.</p>}
        {remaining.length > 0 && (
          <>
            <button
              type="button"
              aria-expanded={expanded}
              aria-controls={moreId}
              onClick={() => setExpanded(value => !value)}
              className="my-2 min-h-10 rounded border border-[#13C8E8]/45 px-3 text-left text-xs text-[#83E8F8]"
            >
              {expanded ? 'Show fewer findings' : `Show ${remaining.length} more ${remaining.length === 1 ? 'finding' : 'findings'}`}
            </button>
            <FindingList id={moreId} hidden={!expanded} items={remaining} />
          </>
        )}
      </div>
      {advisories.length > 0 && (
        <div className="border-t border-white/10 pt-3">
          <h3 className="mb-1 font-semibold">SRM advisory</h3>
          <FindingList items={advisories} />
          <p className="mt-1 text-xs text-[#A9B8C5]">Use the noise residual overlay to inspect these patterns. The default policy does not escalate on these hints.</p>
        </div>
      )}
      <div className="border-t border-white/10 pt-3">
        <h3 className="mb-1 font-semibold">Checked</h3>
        <FindingList items={checked} />
        {credential && credential.status !== 'invalid' && (
          <p className="mt-2 text-[#A9B8C5]">C2PA · {CREDENTIAL_LABELS[credential.status]}</p>
        )}
        {credential?.status === 'present_unvalidated' && <p className="text-[#A9B8C5]">{credential.detail}</p>}
      </div>
      {unavailableChecks.length > 0 && (
        <div className="border-t border-white/10 pt-3">
          <h3 className="mb-1 font-semibold">Unavailable</h3>
          <FindingList items={unavailableChecks} />
        </div>
      )}
      <p className="border-t border-white/10 pt-3 text-xs leading-relaxed text-[#A9B8C5]">
        Use ELA and SRM to locate areas for review. The overlays highlight compression differences and noise patterns without establishing how or when an image was edited.
      </p>
    </aside>
  );
}

function FindingList({ items, id, hidden }: { items: string[]; id?: string; hidden?: boolean }) {
  return <ul id={id} hidden={hidden} className="list-disc space-y-1 pl-4 text-[#A9B8C5]">{items.map((item) => <li key={item}>{item}</li>)}</ul>;
}

export function reviewFlags(
  report: ImageForensicsReport,
  describe?: (flag: ImageForensicsReport['flags'][number]) => string | undefined,
) {
  return [...report.flags.filter(({ severity }) => severity === 'CRITICAL'), ...report.flags.filter(({ severity }) => severity === 'WARNING')]
    .map(flag => describe?.(flag) ?? (flag.code === 'ELA_SPLICE_ANOMALY'
      ? 'ELA found uneven JPEG recompression error. Ordinary re-encoding can trigger this warning. Compare with the original if available.'
      : flag.message));
}

export function srmAdvisories(report: ImageForensicsReport) {
  return report.flags
    .filter(({ code, severity }) => severity === 'INFO' && SRM_CODES.has(code))
    .map(({ message }) => message);
}
