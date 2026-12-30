/* Reading and writing preferences, in the one shape the server actually answers in. */

import { ApiError, api } from '$lib/api/client';
import { settingChanges } from '$lib/library/changes.svelte';
import { session } from '$lib/shell/session.svelte';

export interface AutomaticNumber {
	number: number;
	/** The largest of several, where each network share has its own. */
	highest?: number | null;
	/** Whether the benchmark measured it, rather than Sift estimating it. */
	measured?: boolean;
}

export interface SettingEntry {
	key: string;
	value: unknown;
	/* What the setting holds when nothing has been stored. */
	default?: unknown;
	label?: string;
	help?: string;
	/** Reference material, shown behind a "more" affordance rather than between two controls. */
	disclosure?: string;
	choices?: unknown[];
	/** What each of those choices is called on screen, in the same order. */
	choice_labels?: string[];
	/** A second line under each choice in the menu, in the same order; null where it has none. */
	choice_notes?: (string | null)[];
	minimum?: number;
	maximum?: number;
	/** The suffix a number is shown with. A unit of `%` is also what makes it a slider. */
	unit?: string;
	/** What zero is called, where zero means "work it out yourself" rather than none. */
	automatic_label?: string;
	/** What Automatic stands for now, beside a number a person may cap instead. */
	automatic?: AutomaticNumber;
	scope?: string;
}

export interface SettingSection {
	name: string;
	settings: SettingEntry[];
}

interface SettingsResponse {
	sections: SettingSection[];
}

/** What to tell somebody when a setting would not save: THE SERVER'S OWN SENTENCE, when sent. */
export function refusalOf(error: unknown): string {
	if (error instanceof ApiError && error.detail) return error.detail;
	return "That setting couldn't be saved.";
}

/* One read in the air at a time, shared by everyone who asks while it is. */
let inFlight: { read: Promise<SettingSection[]>; moved: number } | null = null;

/* The session's one copy of the answer: read once, and kept until a setting moves. */
let held: { sections: SettingSection[]; who: string; moved: number } | null = null;

/** Every setting this account may see, grouped as the settings screen draws them. */
export async function fetchSettings(): Promise<SettingSection[]> {
	const who = session.viewer?.id ?? null;
	// A copy each: a screen that changes what it was handed must not change another's.
	if (held !== null && held.who === who && held.moved === moved) {
		return structuredClone(held.sections);
	}
	const before = moved;
	let asking = inFlight;
	if (asking === null || asking.moved !== moved) {
		const read = api.get<SettingsResponse>('/settings').then((answer) => answer.sections ?? []);
		const mine = { read, moved };
		asking = inFlight = mine;
		const done = () => {
			if (inFlight === mine) inFlight = null;
		};
		read.then(done, done);
	}
	const sections = await asking.read;
	// Kept only where nothing moved while it was being read: a save or a bell meanwhile makes it stale.
	if (who !== null && moved === before && (session.viewer?.id ?? null) === who) {
		held = { sections: structuredClone(sections), who, moved };
	}
	return structuredClone(sections);
}

/** The same, flattened to a map of key to value. What a screen wanting one preference asks for. */
export async function fetchSettingValues(): Promise<Map<string, unknown>> {
	const sections = await fetchSettings();
	return new Map(
		sections.flatMap((section) => section.settings ?? []).map((one) => [one.key, one.value])
	);
}

/* Save a batch. All or none, decided by the server. */
export async function saveSettings(values: Record<string, unknown>): Promise<void> {
	// Counted BEFORE the request: a save that began at any point during the read makes it stale.
	written += 1;
	moved += 1;
	await api.put<void>('/settings', { body: { values } });
	// Everything that saves a setting comes through here, so this tells the rest of the app.
	for (const watch of watchers) watch(values);
}

type SettingsWatcher = (saved: Record<string, unknown>) => void;
const watchers = new Set<SettingsWatcher>();

/* How many settings this browser has written. Only ever compared with itself. */
let written = 0;

/* How many times the settings may have changed: a save from here, or a bell for one elsewhere. A
 * read or a copy from before the latest is never handed out. */
let moved = 0;

settingChanges.subscribe(() => {
	const writtenBefore = written;
	moved += 1;
	held = null;
	void fetchSettingValues()
		.then((values) => {
			/* Abandoned, not retried: the save that overtook this read announces itself. */
			if (written !== writtenBefore) return;
			const saved = Object.fromEntries(values);
			for (const watch of watchers) watch(saved);
		})
		.catch(() => {
			// Unreachable for a moment. The next announcement brings it back.
		});
});

/** Be told when settings are saved, with the batch that was saved. */
export function onSettingsSaved(watch: SettingsWatcher): void {
	watchers.add(watch);
}
