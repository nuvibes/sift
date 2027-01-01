// SPDX-License-Identifier: AGPL-3.0-or-later

import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import {
	fetchSettings,
	refusalOf,
	saveSettings,
	type SettingEntry
} from '$lib/settings-ui/settings';
import { UNREACHABLE } from '$lib/shell/unreachable';

type LookupState = components['schemas']['LookupState'];
type LookupChecked = components['schemas']['LookupChecked'];
type LookupPressed = components['schemas']['LookupPressed'];

export const LOOKUP_KEY = 'music.lookup';
export const LOOKUP_ROUTE_KEY = 'music.lookup_route';

const DRAWN_HERE: ReadonlySet<string> = new Set([LOOKUP_KEY, LOOKUP_ROUTE_KEY]);

export const COPY = {
	heading: 'Song names',
	status: {
		off: "Off. Sift doesn't send anything to AcoustID.",
		noKey: 'On, but you need to add your AcoustID key below.',
		locked: 'On, but your key is locked. Unlock it at the top of this page.',
		on: 'On. Sift looks up your files on AcoustID when the task below runs.'
	},
	key: {
		label: 'AcoustID key',
		help: 'Enter your AcoustID application key. Sift encrypts it.',
		save: 'Save',
		kept: 'Sift encrypts your key.',
		saved: 'Key saved',
		locked: 'Key locked',
		lockedSays:
			'Your key is locked because Sift restarted. Enter your password in Unlock at the top of this page to use it again.',
		delete: 'Delete key'
	},
	test: {
		label: 'Test the key',
		help: "Check that your key works. This doesn't send anything from your library.",
		action: 'Test',
		worked: 'Connected'
	},
	loadFailed: "Sift couldn't load these settings. Reload the page to try again."
} as const;

export interface LookupWire {
	read(): Promise<LookupState>;
	declared(): Promise<SettingEntry[]>;
	save(values: Record<string, unknown>): Promise<void>;
	setKey(key: string): Promise<LookupState>;
	deleteKey(): Promise<LookupState>;
	test(): Promise<LookupChecked>;
	askAgain(): Promise<LookupPressed>;
}

/* WHY NOT FOLLOWED: a store built once per screen. */
export const LIVE: LookupWire = {
	read: () => api.get<LookupState>('/music/lookup'),
	async declared() {
		const sections = await fetchSettings();
		return sections
			.flatMap((section) => section.settings ?? [])
			.filter((entry) => DRAWN_HERE.has(entry.key));
	},
	save: (values) => saveSettings(values),
	setKey: (key) => api.put<LookupState>('/music/lookup/key', { body: { key } }),
	deleteKey: () => api.del<LookupState>('/music/lookup/key'),
	test: () => api.post<LookupChecked>('/music/lookup/check'),
	askAgain: () => api.post<LookupPressed>('/music/lookup/again')
};

function said(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return UNREACHABLE;
}

export class MusicLookup {
	readonly #wire: LookupWire;
	#reads = 0;

	state = $state<LookupState | null>(null);
	entries = $state<Record<string, SettingEntry>>({});
	failed = $state(false);
	failure = $state<unknown>(null);
	problem = $state<string | null>(null);
	tested = $state<LookupChecked | null>(null);
	testing = $state(false);
	busy = $state(false);
	asking = $state(false);

	constructor(wire: LookupWire = LIVE) {
		this.#wire = wire;
	}

	async load(): Promise<void> {
		const mine = ++this.#reads;
		try {
			const [state, declared] = await Promise.all([this.#wire.read(), this.#wire.declared()]);
			if (mine !== this.#reads) return;
			this.state = state;
			this.entries = Object.fromEntries(declared.map((entry) => [entry.key, entry]));
			this.failed = false;
		} catch (error) {
			if (mine !== this.#reads) return;
			[this.failed, this.failure] = [true, error];
		}
	}

	async turn(on: boolean): Promise<void> {
		await this.#setting('on', LOOKUP_KEY, on);
	}

	async route(route: string | null): Promise<void> {
		await this.#setting('route', LOOKUP_ROUTE_KEY, route);
	}

	async setKey(key: string): Promise<boolean> {
		return this.#key(() => this.#wire.setKey(key));
	}

	async deleteKey(): Promise<boolean> {
		return this.#key(() => this.#wire.deleteKey());
	}

	async test(): Promise<void> {
		this.testing = true;
		try {
			this.tested = await this.#wire.test();
		} catch (error) {
			this.tested = { ok: false, said: said(error) };
		} finally {
			this.testing = false;
		}
	}

	async askAgain(): Promise<{ said: string; ok: boolean }> {
		this.asking = true;
		try {
			const pressed = await this.#wire.askAgain();
			return { said: pressed.said, ok: true };
		} catch (error) {
			return { said: said(error), ok: false };
		} finally {
			this.asking = false;
			void this.load();
		}
	}

	async #setting<K extends 'on' | 'route'>(
		field: K,
		key: string,
		value: LookupState[K]
	): Promise<void> {
		const state = this.state;
		if (!state) return;
		this.#reads += 1;
		const before = state[field];
		this.state = { ...state, [field]: value };
		this.problem = null;
		try {
			await this.#wire.save({ [key]: value });
		} catch (error) {
			if (this.state) this.state = { ...this.state, [field]: before };
			this.problem = refusalOf(error);
		}
	}

	async #key(write: () => Promise<LookupState>): Promise<boolean> {
		this.busy = true;
		this.problem = null;
		this.#reads += 1;
		try {
			this.state = await write();
			this.tested = null;
			return true;
		} catch (error) {
			this.problem = said(error);
			return false;
		} finally {
			this.busy = false;
		}
	}
}
