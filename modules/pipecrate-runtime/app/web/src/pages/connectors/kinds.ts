import type { ConnectorKind } from "../../api";

export const KINDS: Record<ConnectorKind, {
  title: string; singular: string; blurb: string; emptyText: string; pickBlurb: string;
  deleteNote: string;
}> = {
  sources: {
    title: "Sources",
    singular: "source",
    blurb: "Databases and apps your data comes from. PipeCrate only reads from them.",
    emptyText: "Connect the database or app your data comes from.",
    pickBlurb: "Pick where your data comes from.",
    deleteNote: "Removes it from PipeCrate. Nothing changes in the source itself.",
  },
  destinations: {
    title: "Destinations",
    singular: "destination",
    blurb: "Where your data lands. Connections load into one of these.",
    emptyText: "Add the database your reports will read from.",
    pickBlurb: "Pick where your data should land.",
    deleteNote: "Removes it from PipeCrate. Data already loaded stays in the database.",
  },
};
