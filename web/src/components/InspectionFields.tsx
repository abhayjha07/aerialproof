export function Info({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div>
      <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8194A5]">{label}</div>
      <div className={`mt-0.5 break-all text-xs text-[#DCEAF2] ${mono ? 'font-mono-tech' : ''}`}>{value}</div>
    </div>
  );
}
export function Limitations({ items }: { items: string[] }) {
  return (
    <section className="rounded-lg border border-[#E6A74B]/25 bg-[#E6A74B]/5 p-4">
      <h3 className="mb-2 text-sm font-semibold text-[#E6A74B]">What This Check Does NOT Prove</h3>
      <ul className="list-disc space-y-1 pl-5 text-xs text-[#DCEAF2]">
        {items.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    </section>
  );
}
