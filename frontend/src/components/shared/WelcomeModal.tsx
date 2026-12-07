import { PlayCircle, ShieldCheck } from "lucide-react";
import { useNavigate } from "react-router-dom";

import { useViewMode } from "@/components/layout/ViewModeContext";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

export function WelcomeModal() {
  const { welcomeOpen, dismissWelcome } = useViewMode();
  const navigate = useNavigate();

  const handleStartDemo = () => {
    dismissWelcome();
    navigate("/demo");
  };

  return (
    <Dialog
      open={welcomeOpen}
      onOpenChange={(next) => {
        if (!next) dismissWelcome();
      }}
    >
      <DialogContent className="max-w-lg border-border bg-surface">
        <DialogHeader>
          <div className="mb-2 flex items-center gap-2 text-primary">
            <ShieldCheck className="h-5 w-5" />
            <span className="text-xs font-semibold uppercase tracking-wider">
              Welcome to MemoraX
            </span>
          </div>
          <DialogTitle className="text-xl text-foreground">
            AI memory that knows what&apos;s still true
          </DialogTitle>
          <DialogDescription className="text-sm text-muted-foreground">
            Three things MemoraX handles automatically when facts conflict:
          </DialogDescription>
        </DialogHeader>

        <ul className="space-y-3 py-2 text-sm text-foreground">
          <li className="rounded-lg border border-border bg-background/60 p-3">
            <strong className="text-emerald-300">
              1. Checks trust before overwriting:
            </strong>{" "}
            Verified logs replace or refine older values, while weak rumors are
            held in Needs Review.
          </li>
          <li className="rounded-lg border border-border bg-background/60 p-3">
            <strong className="text-sky-300">
              2. Keeps environments separate:
            </strong>{" "}
            Production and Staging stay true at the same time instead of clobbering
            each other.
          </li>
          <li className="rounded-lg border border-border bg-background/60 p-3">
            <strong className="text-purple-300">
              3. Preserves full timeline &amp; impact:
            </strong>{" "}
            Every update records history, flags dependent services, and can be
            rolled back safely.
          </li>
        </ul>

        <DialogFooter className="gap-2 sm:gap-2">
          <Button variant="outline" onClick={dismissWelcome}>
            Skip
          </Button>
          <Button onClick={handleStartDemo}>
            <PlayCircle className="h-4 w-4" />
            Start the demo
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
