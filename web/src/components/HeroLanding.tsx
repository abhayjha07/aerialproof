import { ArrowRight, FileSearch, ShieldCheck } from 'lucide-react';
import type { UploadIntent } from './tabs/LiveInspectTab';

export function HeroLanding({
  onOpenUpload,
  onExploreMission,
}: {
  onOpenUpload: (intent: UploadIntent) => void;
  onExploreMission: () => void;
}) {
  return (
    <div className="min-h-screen bg-[#0B1016] text-[#EDF3F8]">
      <header className="border-b border-white/10">
        <div className="mx-auto flex max-w-[1320px] items-center gap-2.5 px-5 py-5 sm:px-8 lg:px-12">
          <ShieldCheck className="h-5 w-5 text-[#13C8E8]" aria-hidden="true" />
          <span className="font-display text-lg font-bold">AerialProof</span>
        </div>
      </header>

      <main className="mx-auto grid max-w-[1320px] items-center gap-9 px-5 py-9 sm:px-8 sm:py-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.04fr)] lg:gap-12 lg:px-12 lg:py-14">
        <div>
          <h1 id="landing-title" tabIndex={-1} className="font-display max-w-[12ch] text-[clamp(2.65rem,4.6vw,4.5rem)] leading-[1.04] font-bold tracking-[-0.04em]">
            Inspect and verify aerial imagery
          </h1>
          <p className="mt-5 max-w-[42ch] text-base leading-relaxed text-[#A9B8C5] sm:text-lg">
            Examine image metadata and forensic overlays, or check the integrity of a signed AerialProof bundle.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => onOpenUpload('image')}
              className="inline-flex min-h-12 items-center gap-2 rounded-md bg-[#13C8E8] px-4 text-sm font-semibold text-[#07151A] hover:bg-[#70E1F3]"
            >
              <FileSearch className="h-4 w-4" aria-hidden="true" />
              Inspect image
            </button>
            <button
              type="button"
              onClick={() => onOpenUpload('bundle')}
              className="inline-flex min-h-12 items-center gap-2 rounded-md border border-[#13C8E8]/45 px-4 text-sm font-semibold text-[#DCEAF2] hover:bg-[#13C8E8]/10"
            >
              <ShieldCheck className="h-4 w-4 text-[#13C8E8]" aria-hidden="true" />
              Verify evidence bundle
            </button>
          </div>
          <a
            href="#sample-mission"
            onClick={(event) => {
              event.preventDefault();
              onExploreMission();
            }}
            className="mt-5 inline-flex min-h-10 items-center gap-2 text-sm font-medium text-[#A9B8C5] underline decoration-white/25 underline-offset-4 hover:text-[#13C8E8]"
          >
            Explore a sample mission <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </a>
        </div>

        <figure className="overflow-hidden rounded-xl border border-white/10 bg-[#111923]">
          <img
            src="./images/ontario-interchange.jpg"
            alt="Aerial view of the Highway 401, 403 and 410 interchange in Ontario"
            width={640}
            height={480}
            className="aspect-[5/4] w-full object-cover"
          />
          <figcaption className="flex flex-wrap justify-between gap-x-4 gap-y-1 px-4 py-3 text-xs text-[#A9B8C5]">
            <span>Highways 401, 403 and 410 · Ontario</span>
            <span>
              <a className="underline underline-offset-2 hover:text-[#13C8E8]" href="https://commons.wikimedia.org/wiki/File:Aerial_View_of_Interchange_Between_Ontario_Highways_401,_403,_and_410.jpg">Coolcaesar</a>
              {' · '}
              <a className="underline underline-offset-2 hover:text-[#13C8E8]" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>
              {' · Cropped'}
            </span>
          </figcaption>
        </figure>
      </main>
    </div>
  );
}
