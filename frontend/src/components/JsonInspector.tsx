import { Check, Copy } from "lucide-react";
import { useState } from "react";

export function JsonInspector({
  label,
  data,
  maxHeightClass = "max-h-60"
}: {
  label?: string;
  data: unknown;
  maxHeightClass?: string;
}) {
  const [copied, setCopied] = useState(false);
  const formatted = JSON.stringify(data, null, 2) ?? "null";

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(formatted);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="overflow-hidden rounded-lg border border-[#252C39] bg-[#0B0D12]">
      {label && (
        <div className="flex items-center justify-between border-b border-[#252C39] bg-[#121722] px-3 py-1.5">
          <span className="text-[11px] font-medium text-slate-300">{label}</span>
          <button
            type="button"
            onClick={() => void handleCopy()}
            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-slate-400 transition hover:bg-[#171D2B] hover:text-slate-200"
          >
            {copied ? (
              <>
                <Check className="h-3 w-3 text-emerald-400" />
                Copied
              </>
            ) : (
              <>
                <Copy className="h-3 w-3" />
                Copy
              </>
            )}
          </button>
        </div>
      )}
      <pre
        className={`overflow-auto p-3 font-mono text-xs leading-relaxed text-slate-200 ${maxHeightClass}`}
      >
        {formatted}
      </pre>
    </div>
  );
}
