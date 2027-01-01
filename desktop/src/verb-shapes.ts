import type { LibraryList, Settled, SetupStep } from '../../shared/bridge';

import type { Browser } from './browsers';

export interface Suggested {
	path: string;
	existing: boolean;
}

export interface Setup {
	mode(chosen: 'standalone' | 'client'): Promise<Settled>;
	suggested(): Promise<Suggested>;
	library(pick: boolean, told: (step: SetupStep) => void): Promise<Settled>;
	back(): Promise<Settled>;
}

export interface LibraryBook {
	list(): LibraryList;
	open(dataDir: string): Promise<Settled>;
	add(): Promise<Settled>;
	forget(dataDir: string): LibraryList;
}

export interface SavedServer {
	label: string;
	origin: string;
}

export interface ConnectState {
	last: string | null;
	problem: string | null;
	servers: SavedServer[];
}

export interface ServerBook {
	remember(origin: string): Promise<string | null>;
	last(): string | null;
	problem(): string | null;
	saved(): SavedServer[];
	forget(origin: string): SavedServer[];
}

export type DragOutcome = 'dragged' | 'unavailable';

export interface ShellLog {
	lines: string[];
	path: string;
	size: number;
	present: boolean;
}

export interface DownloadFolder {
	path: string;
	chosen: boolean;
}

export interface BrowserChoice {
	chosen: string | null;
	browsers: Browser[];
}
