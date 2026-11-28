import type { ConnectorKind } from "../../api";

export const KINDS: Record<ConnectorKind, {
  title: string; singular: string; blurb: string; emptyText: string; pickBlurb: string;
  deleteNote: string; testLabel: string; okTitle: string; failTitle: string;
  namePlaceholder: string;
}> = {
  sources: {
    title: "Sources",
    singular: "source",
    blurb: "Databases and apps your data comes from. PipeCrate only reads from them.",
    emptyText: "Connect the database or app your data comes from.",
    pickBlurb: "Pick where your data comes from.",
    deleteNote: "Removes it from PipeCrate. Nothing changes in the source itself.",
    testLabel: "Test connection",
    okTitle: "Connection works",
    failTitle: "Connection test failed",
    namePlaceholder: "Shop database",
  },
  destinations: {
    title: "Destinations",
    singular: "destination",
    blurb: "Where your data lands. Connections load into one of these.",
    emptyText: "Add the database your reports will read from.",
    pickBlurb: "Pick where your data should land.",
    deleteNote: "Removes it from PipeCrate. Data already loaded stays in the database.",
    testLabel: "Test connection",
    okTitle: "Connection works",
    failTitle: "Connection test failed",
    namePlaceholder: "Main warehouse",
  },
  channels: {
    title: "Notifications",
    singular: "channel",
    blurb: "PipeCrate messages every channel here when a connection starts failing, and "
      + "once more when it works again.",
    emptyText: "Add an email address, a Slack channel or a Telegram chat to hear about "
      + "failed runs.",
    pickBlurb: "Pick where failure messages should go.",
    deleteNote: "Stops messages to this channel. Nothing else changes.",
    testLabel: "Check settings",
    okTitle: "Settings work",
    failTitle: "Settings check failed",
    namePlaceholder: "Data team",
  },
};
