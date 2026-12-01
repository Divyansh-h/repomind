export function DashboardSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading repository dashboard">
      {/* Header skeleton */}
      <div className="animate-pulse rounded-xl border border-zinc-800/80 bg-zinc-900/50 p-5">
        <div className="h-7 w-64 rounded-md bg-zinc-800" />
        <div className="mt-3 h-4 w-full max-w-xl rounded bg-zinc-800/80" />
        <div className="mt-4 flex flex-wrap gap-4">
          <div className="h-4 w-24 rounded bg-zinc-800/70" />
          <div className="h-4 w-20 rounded bg-zinc-800/70" />
          <div className="h-4 w-20 rounded bg-zinc-800/70" />
          <div className="h-4 w-24 rounded bg-zinc-800/70" />
        </div>
      </div>

      {/* Metrics skeleton */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }).map((_, idx) => (
          <div
            key={idx}
            className="h-24 animate-pulse rounded-xl border border-zinc-800/80 bg-zinc-900/50 p-4"
          >
            <div className="h-3.5 w-24 rounded bg-zinc-800" />
            <div className="mt-3 h-7 w-16 rounded bg-zinc-800/90" />
          </div>
        ))}
      </div>

      {/* Main grid skeleton */}
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="h-80 animate-pulse rounded-xl border border-zinc-800/80 bg-zinc-900/50 lg:col-span-2" />
        <div className="h-80 animate-pulse rounded-xl border border-zinc-800/80 bg-zinc-900/50" />
      </div>
    </div>
  );
}
