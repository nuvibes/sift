import { api, ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import type { components } from '$lib/api/schema';

/* LIVE: nothing moves it (a folder on the server's disk, read again at every step of the browse; the disk announces nothing) */

export type Entry = components['schemas']['BrowseEntry'];

export const PICK_A_FOLDER = 'Select a folder in the list to open it.';

export const NO_FOLDERS_YET =
	"You haven't added any folders yet. Click Browse the computer running Sift to find one.";

export type Listing = components['schemas']['BrowseView'];

export interface Chosen {
	path: string;
	name: string;
	writable: boolean;
	checked: boolean;
}

export const READING_AFTER_MS = 400;
export const SLOW_AFTER_MS = 10_000;

export type Scope = 'granted' | 'machine';

export class Picker {
	scope = $state<Scope>('granted');
	entries = $state<Entry[]>([]);
	breadcrumb = $state<Entry[]>([]);
	path = $state('');
	fileCount = $state(0);
	nothingGranted = $state(false);
	writable = $state(false);
	readOnlyMount = $state(false);
	loading = $state(true);
	late = $state<'no' | 'reading' | 'slow'>('no');
	failed = $state<string | null>(null);

	chosen = $state<Chosen[]>([]);

	names = $state<string[]>([]);
	files = $state<Entry[]>([]);
	file = $state<Entry | null>(null);

	get canGoUp(): boolean {
		return this.breadcrumb.length > 0;
	}

	get selected(): Entry | null {
		return this.breadcrumb.at(-1) ?? null;
	}

	get atTopLevel(): boolean {
		return this.breadcrumb.length === 0;
	}

	#opening = 0;
	#clocks: ReturnType<typeof setTimeout>[] = [];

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
			const query = { scope: this.scope, ...(path ? { path } : {}) };
			const listing = await api.get<Listing>('/library/browse', {
				query: this.names.length > 0 ? { ...query, files: this.names } : query
			});
			if (mine !== this.#opening) return;
			this.entries = listing.entries;
			this.files = listing.files ?? [];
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
			this.failed = error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
		} finally {
			if (mine === this.#opening) {
				this.loading = false;
				this.#wait(false);
			}
		}
	}

	async openForSheet(): Promise<void> {
		let clock: ReturnType<typeof setTimeout> | undefined;
		const late = new Promise<void>((settle) => {
			clock = setTimeout(settle, READING_AFTER_MS);
		});
		await Promise.race([this.open(), late]);
		clearTimeout(clock);
		if (!this.loading) return;
		this.#leave();
	}

	async standIn(path: string): Promise<string | null> {
		await this.open(path || undefined);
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

	async up(): Promise<void> {
		if (this.atTopLevel) return;
		if (this.breadcrumb.length === 1) {
			await this.open();
			return;
		}
		const parent = this.breadcrumb.at(-2);
		if (parent) await this.open(parent.path);
	}

	async look(scope: Scope): Promise<void> {
		if (this.scope === scope) return;
		this.scope = scope;
		await this.open();
	}

	pick(entry: Entry): void {
		this.file = entry;
	}

	isChosen(path: string): boolean {
		return this.chosen.some((folder) => folder.path === path);
	}

	async choose(entry: Entry): Promise<void> {
		if (this.isChosen(entry.path)) {
			this.unchoose(entry.path);
			return;
		}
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
			writable = false;
			checked = false;
		}
		if (!this.isChosen(entry.path)) return;
		this.chosen = this.chosen.map((folder) =>
			folder.path === entry.path ? { ...folder, writable, checked } : folder
		);
	}

	unchoose(path: string): void {
		this.chosen = this.chosen.filter((folder) => folder.path !== path);
	}
}
