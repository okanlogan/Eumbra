import { Sparkles } from "lucide-react";

interface PlaceholderPageProps {
  title: string;
  phase: string;
  subtitle: string;
  plannedFeatures: Array<{ name: string; detail: string }>;
}

export default function PlaceholderPage({
  title,
  phase,
  subtitle,
  plannedFeatures,
}: PlaceholderPageProps) {
  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <div className="rounded-2xl border border-[#362b24] bg-[#161210] p-6">
        <div className="inline-flex items-center gap-1.5 rounded-full bg-[#c68b59]/[0.18] px-3 py-1 text-xs font-semibold text-[#d9a06c]">
          <Sparkles className="h-3.5 w-3.5" />
          {phase} — Coming Soon
        </div>
        <h1 className="mt-3 text-2xl font-bold text-[#f2eae4]">{title}</h1>
        <p className="mt-1 text-sm text-[#b0a195]">{subtitle}</p>

        <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2">
          {plannedFeatures.map((feat) => (
            <div
              key={feat.name}
              className="rounded-xl border border-[#362b24] bg-[#0e0b0a] p-4"
            >
              <div className="text-sm font-semibold text-[#f2eae4]">{feat.name}</div>
              <div className="mt-1 text-xs text-[#b0a195] leading-relaxed">{feat.detail}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
