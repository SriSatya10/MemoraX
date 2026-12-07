import { useEffect, useRef, useState, type ReactNode } from "react";
import { Loader2, ShieldCheck } from "lucide-react";

import { useAuth } from "@/components/auth/AuthContext";
import { StateBanner } from "@/components/shared/StateBanner";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

interface GoogleAccountsId {
  initialize: (options: {
    client_id: string;
    callback: (response: { credential?: string }) => void;
  }) => void;
  renderButton: (
    parent: HTMLElement,
    options: {
      theme?: "outline" | "filled_blue" | "filled_black";
      size?: "large" | "medium" | "small";
      text?: "signin_with" | "signup_with" | "continue_with";
      width?: number;
    },
  ) => void;
}

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: GoogleAccountsId;
      };
    };
  }
}

const GIS_SCRIPT_SRC = "https://accounts.google.com/gsi/client";

export function GoogleSignInGate({ children }: { children: ReactNode }) {
  const {
    loading,
    authEnabled,
    googleClientId,
    user,
    error,
    signInWithGoogleCredential,
  } = useAuth();
  const buttonContainerRef = useRef<HTMLDivElement | null>(null);
  const [scriptError, setScriptError] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState(false);

  useEffect(() => {
    if (!authEnabled || user || !googleClientId) {
      return;
    }

    let cancelled = false;

    const renderGoogleButton = () => {
      if (cancelled || !buttonContainerRef.current) {
        return;
      }
      const gsi = window.google?.accounts?.id;
      if (!gsi) {
        return;
      }
      gsi.initialize({
        client_id: googleClientId,
        callback: (response) => {
          if (!response.credential) {
            setScriptError("Google did not return a sign-in credential.");
            return;
          }
          setSigningIn(true);
          void signInWithGoogleCredential(response.credential).finally(() => {
            if (!cancelled) {
              setSigningIn(false);
            }
          });
        },
      });
      buttonContainerRef.current.innerHTML = "";
      gsi.renderButton(buttonContainerRef.current, {
        theme: "filled_black",
        size: "large",
        text: "continue_with",
        width: 280,
      });
    };

    if (window.google?.accounts?.id) {
      renderGoogleButton();
      return () => {
        cancelled = true;
      };
    }

    const existingScript = document.querySelector<HTMLScriptElement>(
      `script[src="${GIS_SCRIPT_SRC}"]`,
    );
    const script = existingScript ?? document.createElement("script");
    if (!existingScript) {
      script.src = GIS_SCRIPT_SRC;
      script.async = true;
      script.defer = true;
      document.head.appendChild(script);
    }

    const handleLoad = () => {
      if (!cancelled) {
        setScriptError(null);
        renderGoogleButton();
      }
    };
    const handleError = () => {
      if (!cancelled) {
        setScriptError(
          "Could not load Google Sign-In script. Check your internet connection or ad blocker.",
        );
      }
    };

    script.addEventListener("load", handleLoad);
    script.addEventListener("error", handleError);

    return () => {
      cancelled = true;
      script.removeEventListener("load", handleLoad);
      script.removeEventListener("error", handleError);
    };
  }, [authEnabled, googleClientId, signInWithGoogleCredential, user]);

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-muted-foreground">
        <div className="flex items-center gap-2.5 text-sm">
          <Loader2 className="h-4 w-4 animate-spin text-primary" />
          Checking session…
        </div>
      </div>
    );
  }

  if (!authEnabled || user) {
    return <>{children}</>;
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4 text-foreground">
      <Card className="w-full max-w-md border-border bg-surface">
        <CardHeader className="space-y-3 text-center">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-lg border border-primary/40 bg-primary/15 font-mono text-sm font-bold text-primary">
            MX
          </div>
          <div className="space-y-1">
            <CardTitle className="text-xl">Sign in to MemoraX</CardTitle>
            <CardDescription>
              Use your Google account to access saved facts, timeline history,
              and governance controls.
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {!googleClientId ? (
            <StateBanner
              tone="warning"
              title="Google Sign-In Not Configured"
              description="GOOGLE_AUTH_ENABLED is true, but GOOGLE_CLIENT_ID is missing on the backend."
            />
          ) : (
            <div className="flex flex-col items-center gap-3 py-2">
              <div
                ref={buttonContainerRef}
                className="flex min-h-[44px] items-center justify-center"
              />
              {signingIn && (
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
                  Verifying Google account…
                </div>
              )}
            </div>
          )}

          {(error || scriptError) && (
            <StateBanner
              tone="error"
              title="Sign-In Failed"
              description={error ?? scriptError ?? "Unable to sign in."}
            />
          )}

          <div className="flex items-center justify-center gap-1.5 pt-2 text-[11px] text-muted-foreground">
            <ShieldCheck className="h-3.5 w-3.5 text-primary" />
            Verified via Google ID token &amp; signed session
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
