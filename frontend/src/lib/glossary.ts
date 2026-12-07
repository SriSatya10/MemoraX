export interface GlossaryEntry {
  term: string;
  title: string;
  definition: string;
}

export const GLOSSARY: Record<string, GlossaryEntry> = {
  bitemporal: {
    term: "bitemporal",
    title: "Two Clocks (Bitemporal)",
    definition:
      "Tracks two separate timelines: when a fact was actually true in the real world, and when MemoraX learned or corrected it.",
  },
  lineage: {
    term: "lineage",
    title: "Fact History Chain (Lineage)",
    definition:
      "A connected family of versions for the same fact and context over time (for example, Python 3.10 -> 3.12 -> 3.12.4).",
  },
  provenance: {
    term: "provenance",
    title: "Source Proof (Provenance)",
    definition:
      "The record of where a claim came from — who reported it, what kind of proof they gave, and whether sources are independent.",
  },
  "correlated evidence": {
    term: "correlated evidence",
    title: "Repeated / Forwarded Proof",
    definition:
      "Multiple messages that trace back to the same origin (such as two users forwarding the same Slack rumor). Counted once, never as independent confirmation.",
  },
  quarantine: {
    term: "quarantine",
    title: "Needs Review Queue (Quarantine)",
    definition:
      "A safe holding area for weak, unverified, or ambiguous claims so they never silently overwrite trusted memory.",
  },
  supersede: {
    term: "supersede",
    title: "Archived as History (Superseded)",
    definition:
      "Marked as no longer the current value because a newer verified update replaced it — preserved permanently for audits and time travel.",
  },
};
