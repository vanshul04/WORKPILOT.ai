export interface TimeSeriesPoint {
  label: string;
  total: number;
  completed: number;
  failed: number;
}

export function ExecutionTrendChart({ data }: { data: TimeSeriesPoint[] }) {
  if (data.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center text-xs text-slate-400">
        No workflow execution history recorded yet.
      </div>
    );
  }

  const maxTotal = Math.max(...data.map((d) => d.total), 1);

  return (
    <div className="space-y-3" aria-label="Execution count over time chart">
      <div className="flex h-40 items-end gap-2 border-b border-[#252C39] pb-2">
        {data.map((point) => {
          const heightPct = Math.max((point.total / maxTotal) * 100, 8);
          const completedPct =
            point.total > 0 ? (point.completed / point.total) * 100 : 0;
          return (
            <div
              key={point.label}
              className="group flex flex-1 flex-col items-center justify-end gap-1.5 h-full"
            >
              <span className="text-[10px] font-mono text-slate-400">
                {point.total}
              </span>
              <div
                className="relative flex w-full max-w-[38px] flex-col justify-end overflow-hidden rounded-t-md border border-[#252C39] bg-[#171D2B] transition-all group-hover:border-[#7C5CFF]/60"
                style={{ height: `${heightPct}%` }}
                title={`${point.label}: ${point.total} runs (${point.completed} completed, ${point.failed} failed)`}
              >
                <div
                  className="w-full bg-gradient-to-t from-[#7C5CFF] to-[#22D3EE]"
                  style={{ height: `${Math.max(completedPct, 18)}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
      <div className="flex items-center justify-between gap-2">
        {data.map((point) => (
          <span
            key={point.label}
            className="flex-1 truncate text-center font-mono text-[10px] text-slate-400"
          >
            {point.label}
          </span>
        ))}
      </div>
    </div>
  );
}

export function SuccessRateDonut({
  completed,
  total,
  waiting,
  failed
}: {
  completed: number;
  total: number;
  waiting: number;
  failed: number;
}) {
  const rate = total > 0 ? Math.round((completed / total) * 100) : 0;
  const radius = 44;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference - (rate / 100) * circumference;

  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row">
      <div className="relative h-28 w-28 shrink-0">
        <svg viewBox="0 0 110 110" className="h-full w-full -rotate-90">
          <circle
            cx="55"
            cy="55"
            r={radius}
            fill="none"
            stroke="#252C39"
            strokeWidth="10"
          />
          <circle
            cx="55"
            cy="55"
            r={radius}
            fill="none"
            stroke="#22D3EE"
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={dashOffset}
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-xl font-bold text-white">{rate}%</span>
          <span className="text-[10px] text-slate-400">Success</span>
        </div>
      </div>

      <dl className="grid w-full grid-cols-2 gap-2 text-xs">
        <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2">
          <dt className="text-slate-400">Completed</dt>
          <dd className="mt-0.5 font-mono text-sm font-semibold text-emerald-300">
            {completed}
          </dd>
        </div>
        <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2">
          <dt className="text-slate-400">Awaiting Approval</dt>
          <dd className="mt-0.5 font-mono text-sm font-semibold text-amber-300">
            {waiting}
          </dd>
        </div>
        <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2">
          <dt className="text-slate-400">Failed / Cancelled</dt>
          <dd className="mt-0.5 font-mono text-sm font-semibold text-rose-300">
            {failed}
          </dd>
        </div>
        <div className="rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2">
          <dt className="text-slate-400">Total Runs</dt>
          <dd className="mt-0.5 font-mono text-sm font-semibold text-white">
            {total}
          </dd>
        </div>
      </dl>
    </div>
  );
}

export interface DistributionItem {
  label: string;
  count: number;
  colorClass?: string;
}

export function DistributionBarList({
  items,
  emptyLabel = "No recorded items yet."
}: {
  items: DistributionItem[];
  emptyLabel?: string;
}) {
  if (items.length === 0) {
    return <p className="py-8 text-center text-xs text-slate-400">{emptyLabel}</p>;
  }

  const maxCount = Math.max(...items.map((item) => item.count), 1);

  return (
    <div className="space-y-3">
      {items.map((item) => {
        const widthPct = Math.max((item.count / maxCount) * 100, item.count > 0 ? 6 : 0);
        return (
          <div key={item.label} className="space-y-1">
            <div className="flex items-center justify-between text-xs">
              <span className="truncate font-mono text-slate-200">{item.label}</span>
              <span className="font-mono text-slate-400">{item.count}</span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-[#0B0D12]">
              <div
                className={`h-full rounded-full ${item.colorClass ?? "bg-[#7C5CFF]"}`}
                style={{ width: `${widthPct}%` }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}
