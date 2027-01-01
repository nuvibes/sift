// SPDX-License-Identifier: AGPL-3.0-or-later

export interface Settled {
  ok: boolean;
  refusal: string | null;
}

export type SetupStep = "checking" | "starting";

export interface KnownLibrary {
  dataDir: string;
  cacheDir: string;
  name: string;
  lastOpened: number;
}

export interface LibraryList {
  current: string | null;
  libraries: KnownLibrary[];
}

export interface CaptureArea {
  x: number;
  y: number;
  width: number;
  height: number;
}
