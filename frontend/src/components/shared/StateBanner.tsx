import { AlertCircle, CheckCircle2, Info, WifiOff } from "lucide-react";

import { cn } from "@/lib/utils";

type BannerTone = "error" | "offline" | "warning" | "info" | "success";

interface StateBannerProps {
  tone: BannerTone;
  title: string;
  description?: string;
  className?: string;
}

const TONE_STYLES: Record<BannerTone, string> = {
  error: "border-rose-500/40 bg-rose-500/10 text-rose-200",
  offline: "border-rose-500/40 bg-rose-500/10 text-rose-200",
  warning: "border-amber-500/40 bg-amber-500/10 text-amber-200",
  info: "border-primary/40 bg-primary/10 text-slate-100",
  success: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200",
};

export function StateBanner({
  tone,
  title,
  description,
  className,
}: StateBannerProps) {
  const Icon =
    tone === "offline"
      ? WifiOff
      : tone === "success"
        ? CheckCircle2
        : tone === "info"
          ? Info
          : AlertCircle;

  return (
    <div
      role={tone === "error" || tone === "offline" ? "alert" : "status"}
      className={cn(
        "flex items-start gap-3 rounded-lg border px-4 py-3 text-sm",
        TONE_STYLES[tone],
        className,
      )}
    >
      <Icon className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1 space-y-0.5">
        <p className="font-medium leading-snug">{title}</p>
        {description && (
          <p className="text-xs opacity-90 break-words">{description}</p>
        )}
      </div>
    </div>
  );
}

