import { ApiError, api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { settingChanges } from '$lib/library/changes.svelte';
import { session } from '$lib/shell/session.svelte';

type Described = components['schemas']['SettingEntry'];

export type SettingEntry = Pick<Described, 'key' | 'value'> &
	Partial<Omit<Described, 'key' | 'value'>>;

export type SettingSection = Pick<components['schemas']['SettingSection'], 'name'> & {
	settings: SettingEntry[];
};

export function refusalOf(error: unknown): string {
	if (error instanceof ApiError && error.detail) return error.detail;
	return "Sift couldn't save that setting.";
}

let inFlight: { read: Promise<SettingSection[]>; moved: number } | null = null;

let held: { sections: SettingSection[]; who: string; moved: number } | null = null;

export async function fetchSettings(): Promise<SettingSection[]> {
	const who = session.viewer?.id ?? null;
	if (held !== null && held.who === who && held.moved === moved) {
		return structuredClone(held.sections);
	}
	const before = moved;
	let asking = inFlight;
	if (asking === null || asking.moved !== moved) {
		const read = api.get('/settings').then((answer) => answer.sections ?? []);
		const mine = { read, moved };
		asking = inFlight = mine;
		const done = () => {
			if (inFlight === mine) inFlight = null;
		};
		read.then(done, done);
	}
	const sections = await asking.read;
	if (who !== null && moved === before && (session.viewer?.id ?? null) === who) {
		held = { sections: structuredClone(sections), who, moved };
	}
	return structuredClone(sections);
}

export async function fetchSettingValues(): Promise<Map<string, unknown>> {
	const sections = await fetchSettings();
	return new Map(
		sections.flatMap((section) => section.settings ?? []).map((one) => [one.key, one.value])
	);
}

export async function saveSettings(values: Record<string, unknown>): Promise<void> {
	written += 1;
	moved += 1;
	await api.put('/settings', { body: { values } });
	for (const watch of watchers) watch(values);
}

type SettingsWatcher = (saved: Record<string, unknown>) => void;
const watchers = new Set<SettingsWatcher>();

let written = 0;

let moved = 0;

settingChanges.subscribe(() => {
	const writtenBefore = written;
	moved += 1;
	held = null;
	void fetchSettingValues()
		.then((values) => {
			if (written !== writtenBefore) return;
			const saved = Object.fromEntries(values);
			for (const watch of watchers) watch(saved);
		})
		.catch(() => {});
});

export function onSettingsSaved(watch: SettingsWatcher): void {
	watchers.add(watch);
}
