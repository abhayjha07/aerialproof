import type { ImageForensicsReport } from '../types/aerialproof';

const CREDENTIAL_LABELS = {
  absent: 'No credential detected',
  invalid: 'Credential check failed',
  present_unvalidated: 'Present, unverified',
  validated: 'Credential validated',
} as const;

export function ImageFindings({
  review,
  checked,
  unavailable,
  credential,
}: {
  review: string[];
  checked: string[];
  unavailable: string[];
  credential?: ImageForensicsReport['c2pa'];
}) {
  return (
    <aside aria-label="Image findings" className="min-w-0 space-y-4 rounded-lg border border-white/10 bg-[#0B1016] p-4 text-sm [overflow-wrap:anywhere]">
      <div>
        <h2 className="font-display text-lg font-semibold">Findings</h2>
        <h3 className={`mb-1 mt-3 text-sm font-semibold ${review.length ? 'text-[#E6A74B]' : 'text-[#DCEAF2]'}`}>Needs review</h3>
        {review.length > 0
          ? <FindingList items={review} />
          : <p className="text-[#A9B8C5]">No review flags from the available checks.</p>}
      </div>
      <div className="border-t border-white/10 pt-3">
        <h3 className="mb-1 font-semibold">Checked</h3>
        <FindingList items={checked} />
        {credential && (
          <p className={`mt-2 ${credential.status === 'invalid' ? 'text-[#E35D5B]' : 'text-[#A9B8C5]'}`}>
            C2PA · {CREDENTIAL_LABELS[credential.status]}
          </p>
        )}
      </div>
      {unavailable.length > 0 && (
        <div className="border-t border-white/10 pt-3">
          <h3 className="mb-1 font-semibold">Unavailable</h3>
          <FindingList items={unavailable} />
        </div>
      )}
      <p className="border-t border-white/10 pt-3 text-xs leading-relaxed text-[#A9B8C5]">
        Use ELA and SRM to locate areas for review. The overlays highlight compression differences and noise patterns without establishing how or when an image was edited.
      </p>
    </aside>
  );
}

function FindingList({ items }: { items: string[] }) {
  return <ul className="list-disc space-y-1 pl-4 text-[#A9B8C5]">{items.map((item) => <li key={item}>{item}</li>)}</ul>;
}

export function reviewFlags(report: ImageForensicsReport) {
  return [...new Set(
    [...report.flags.filter(({ severity }) => severity === 'CRITICAL'), ...report.flags.filter(({ severity }) => severity === 'WARNING')]
      .map(({ message }) => message),
  )];
}
