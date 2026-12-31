/* Walking the folders Sift has (its library folders and the ones given to it), so a folder, or a
   file in one, can be chosen by pressing it. */

import { api, ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import type { components } from '$lib/api/schema';

/* LIVE: nothing moves it (a folder on the server's disk, read again at every step of the browse; the disk announces nothing) */

export type Entry = components['schemas']['BrowseEntry'];

/** What a chooser's grey press waits for, on the list of folders with none open. */
export const PICK_A_FOLDER = 'Select a folder in the list to open it.';

/** What the list of folders says while Sift has none. */
export const NO_FOLDERS_YET =
	"You haven't added any folders yet. Click Browse the computer running Sift to find one.";

export type Listing = components['schemas']['BrowseView'];

export interface Chosen {
	path: string;
	/** The folder's own name on disk. Sift uses it as-is: there is nothing to type. */
	name: string;
	writable: boolean;
	checked: boolean;
}

/** How long a listing is waited for before the picker says it is reading, and how long before it
 * says the reading is slow. A disk that answers draws no word between two folders. */
export const READING_AFTER_MS = 400;
export const SLOW_AFTER_MS = 10_000;

/** Which set of folders is being walked. See the note at the top of this file. */
export type Scope = 'granted' | 'machine';

export class Picker {
	/* Held rather than passed, because every step down, back up and the write-check ask it. */
	scope = $state<Scope>('granted');
	entries = $state<Entry[]>([]);
	breadcrumb = $state<Entry[]>([]);
	/** Where the picker is standing. The empty string until the first listing arrives. */
	path = $state('');
	fileCount = $state(0);
	/** Nobody has handed Sift a folder at all, so there is nothing to pick. */
	nothingGranted = $state(false);
	/** Whether Sift could change files in the folder being looked at. */
	writable = $state(false);
	/** Told apart from `writable`: a read-only folder and one with no permission read
	   differently. */
	readOnlyMount = $state(false);
	loading = $state(true);
	/** How far past its usual moment the listing being waited for is. */
	late = $state<'no' | 'reading' | 'slow'>('no');
	failed = $state<string | null>(null);

	/** The folders ticked to be added, so folders in different places can be chosen together. */
	chosen = $state<Chosen[]>([]);

	/** For a chooser of a FILE: the names it offers (patterns, any case); none chooses a folder. */
	names = $state<string[]>([]);
	/** The files here whose names match `names`. */
	files = $state<Entry[]>([]);
	/** The file chosen, in a chooser of a file. */
	file = $state<Entry | null>(null);

	/** Whether there is anywhere to go back to. False only at the list of granted folders. */
	get canGoUp(): boolean {
		return this.breadcrumb.length > 0;
	}

	/** The folder a chooser takes: the one the picker stands in. None on the list of folders. */
	get selected(): Entry | null {
		return this.breadcrumb.at(-1) ?? null;
	}

	/* Standing on the LIST of folders Sift was given, rather than inside one of them. */
	get atTopLevel(): boolean {
		return this.breadcrumb.length === 0;
	}

	/* Raised by every listing asked for, so a slow one cannot land over a later one. */
	#opening = 0;
	#clocks: ReturnType<typeof setTimeout>[] = [];

	/** Start the wait for one listing, or with false end it. */
	#wait(waiting: boolean): void {
		for (const clock of this.#clocks) clearTimeout(clock);
		this.late = 'no';
		this.#clocks = waiting
			? [
					setTimeout(() => (this.late = 'reading'), READING_AFTER_MS),
					setTimeout(() => (this.late = 'slow'), SLOW_AFTER_MS)
				]
			: [];
	}

	async open(path?: string): Promise<void> {
		const mine = ++this.#opening;
		this.loading = true;
		this.#wait(true);
		try {
			/* The address and what filters it, kept apart. */
			const query = { scope: this.scope, ...(path ? { path } : {}) };
			const listing = await api.get<Listing>('/library/browse', {
				query: this.names.length > 0 ? { ...query, files: this.names } : query
			});
			if (mine !== this.#opening) return;
			this.entries = listing.entries;
			// None from a server older than the chooser of a file.
			this.files = listing.files ?? [];
			// A file chosen elsewhere is not one of these.
			if (!this.files.some((one) => one.path === this.file?.path)) this.file = null;
			this.breadcrumb = listing.breadcrumb;
			this.path = listing.path;
			this.fileCount = listing.file_count ?? 0;
			this.nothingGranted = listing.nothing_granted;
			this.writable = listing.writable;
			this.readOnlyMount = listing.read_only_mount;
			this.failed = null;
		} catch (error) {
			if (mine !== this.#opening) return;
			// Left where it was rather than emptied.
			this.failed = error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
		} finally {
			if (mine === this.#opening) {
				this.loading = false;
				this.#wait(false);
			}
		}
	}

	/** The top list, for a sheet about to be shown: settles once the list is in, so nothing grows
	 * under the pointer, or once it is late, so the press shows a sheet that says it is reading. */
	async openForSheet(): Promise<void> {
		let clock: ReturnType<typeof setTimeout> | undefined;
		const late = new Promise<void>((settle) => {
			clock = setTimeout(settle, READING_AFTER_MS);
		});
		await Promise.race([this.open(), late]);
		clearTimeout(clock);
		if (!this.loading) return;
		// Not the folder it stood in last time, which the list on its way replaces.
		this.#leave();
	}

	/** Stand in a folder chosen before, or on the list of folders for an empty path. One that won't
	 * open leaves the list with nothing chosen, never the folder stood in until now, and what
	 * stopped it is returned. */
	async standIn(path: string): Promise<string | null> {
		await this.open(path || undefined);
		// Still loading means a later press moved it on.
		if (this.loading || this.failed === null) return null;
		const why = this.failed;
		this.#leave();
		await this.open();
		return why;
	}

	#leave(): void {
		this.entries = [];
		this.files = [];
		this.breadcrumb = [];
		this.path = '';
	}

	/** Back one level: from the outermost granted folder that means the LIST, asked with no path. */
	async up(): Promise<void> {
		// Already at the list of granted folders: there is nothing above it.
		if (this.atTopLevel) return;
		if (this.breadcrumb.length === 1) {
			await this.open();
			return;
		}
		const parent = this.breadcrumb.at(-2);
		if (parent) await this.open(parent.path);
	}

	/** Switch which set is being walked, and go back to the top of it. */
	async look(scope: Scope): Promise<void> {
		if (this.scope === scope) return;
		this.scope = scope;
		await this.open();
	}

	/** Choose a file, in a chooser of a file. */
	pick(entry: Entry): void {
		this.file = entry;
	}

	/** Whether this folder is one of the ticked ones. */
	isChosen(path: string): boolean {
		return this.chosen.some((folder) => folder.path === path);
	}

	/** Tick a folder, or untick it if it is already ticked. */
	async choose(entry: Entry): Promise<void> {
		if (this.isChosen(entry.path)) {
			this.unchoose(entry.path);
			return;
		}
		// Unanswered, not read-only. See `Chosen.checked`.
		this.chosen = [
			...this.chosen,
			{ path: entry.path, name: entry.name, writable: false, checked: false }
		];
		let writable = false;
		let checked = true;
		try {
			const listing = await api.get<Listing>('/library/browse', {
				query: { path: entry.path, scope: this.scope }
			});
			writable = listing.writable;
		} catch {
			// A folder that will not list cannot be vouched for as writable; the pick stands,
			// read-only.
			writable = false;
			checked = false;
		}
		// It may have been unticked while the request was out.
		if (!this.isChosen(entry.path)) return;
		this.chosen = this.chosen.map((folder) =>
			folder.path === entry.path ? { ...folder, writable, checked } : folder
		);
	}

	/** Untick a folder, from the list or from the picker. */
	unchoose(path: string): void {
		this.chosen = this.chosen.filter((folder) => folder.path !== path);
	}
}
