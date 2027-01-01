import { ApiError, api } from '$lib/api/client';
import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
import { onRecord } from '$lib/shell/when';
import { toasts } from '$lib/shell/toasts.svelte';
import type { components } from '$lib/api/schema';
import type { Verb } from '$lib/components/common/verbs';

export type EnrichmentState = components['schemas']['EnrichmentState'];
type EnrichmentRun = components['schemas']['EnrichmentRunView'];

type EnrichmentSubject = 'asset' | 'person' | 'site' | 'tag' | 'folder';

const ABOUT: Record<EnrichmentSubject, string> = {
	asset: 'this file',
	person: 'this Person',
	site: 'this Site',
	tag: 'this Tag',
	folder: 'the files in this folder'
};

export const KEPT_LOCAL_SAID = 'Lookups are turned off for this. Choose Allow enrichment first.';

export function sayKeptLocal(): true {
	toasts.show(KEPT_LOCAL_SAID, { tone: 'error', icon: 'shield' });
	return true;
}

export async function enrichmentOf(
	subject: EnrichmentSubject,
	id: string
): Promise<EnrichmentState | null> {
	try {
		return await api.get<EnrichmentState>(`/stash-boxes/enrichment/${subject}/${id}`);
	} catch {
		return null;
	}
}

export async function setKeptLocal(
	subject: EnrichmentSubject,
	id: string,
	keptLocal: boolean
): Promise<EnrichmentState | null> {
	try {
		const state = await api.put<EnrichmentState>(
			`/stash-boxes/enrichment/${subject}/${id}/keep-local`,
			{ body: { kept_local: keptLocal } }
		);
		toasts.show(
			keptLocal
				? `Sift won't look up ${ABOUT[subject]} on stash-boxes or other online services`
				: `Sift can look up ${ABOUT[subject]} on your stash-boxes again`,
			{ tone: 'success' }
		);
		return state;
	} catch (error) {
		toasts.show(
			error instanceof ApiError && error.detail
				? error.detail
				: "Sift couldn't change the enrichment choice",
			{ tone: 'error', failure: error }
		);
		return null;
	}
}

export function refusedOutside(state: EnrichmentState | null): {
	refused: boolean;
	why: string | undefined;
} {
	return { refused: state?.refused ?? false, why: state?.why || undefined };
}

export function lastEnriched(state: EnrichmentState | null): string | null {
	const run = state?.runs?.[0];
	if (!run) return null;
	const when = onRecord(run.at);
	return run.box_name ? `Last enriched ${when} from ${run.box_name}` : `Last enriched ${when}`;
}

let known = $state<{ word: string; name: string }[] | null>(null);
let asking: Promise<void> | null = null;

export function enrichBoxes(): readonly { word: string; name: string }[] {
	return known ?? [];
}

export function loadEnrichBoxes(): void {
	if (known !== null || asking !== null) return;
	asking = (async () => {
		try {
			const answer = await api.get<components['schemas']['BoxList']>('/stash-boxes');
			known = answer.boxes
				.filter((box) => box.enabled && box.slug)
				.map((box) => ({ word: String(box.slug), name: box.name }));
		} catch {
			known = [];
		} finally {
			asking = null;
		}
	})();
}

export function forgetEnrichBoxes(): void {
	known = null;
}

let lookup = $state<{ word: string; name: string; ready: boolean } | null>(null);
let lookupAsked = false;

export function songLookup(): { word: string; name: string; ready: boolean } | null {
	return lookup;
}

export function loadSongLookup(): void {
	if (lookupAsked) return;
	lookupAsked = true;
	void api.get<components['schemas']['LookupState']>('/music/lookup').then(
		(state) => (lookup = { word: state.source, name: state.label, ready: state.ready }),
		() => {
			lookup = null;
		}
	);
}

export const EVERY_BOX = 'all';

export function autoEnrichRows(
	boxes: readonly { word: string; name: string }[],
	run: (ids: string[], box: string) => void
): Verb[] {
	return [
		{
			id: 'enrich-all',
			label: 'All stash-boxes',
			icon: 'backlight_low',
			alone: true,
			run: (ids: string[]) => run(ids, EVERY_BOX)
		},
		...boxes.map((box) => ({
			id: `enrich-${box.word}`,
			label: box.name,
			icon: 'inventory_2' as const,
			alone: true,
			run: (ids: string[]) => run(ids, box.word)
		}))
	];
}

export function songLookupRow(
	found: { word: string; name: string },
	run: (ids: string[]) => void
): Verb {
	return {
		id: `enrich-${found.word}`,
		label: found.name,
		icon: 'music_note_2',
		alone: true,
		run
	};
}

export function songAgainRow(
	found: { word: string; name: string },
	run: (ids: string[]) => void
): Verb {
	return {
		id: `enrich-${found.word}-again`,
		label: `Ask ${found.name} again`,
		icon: 'music_note_2',
		alone: true,
		run
	};
}

export class EntityEnrichment {
	private readonly subject: EnrichmentSubject;
	private readonly asked = new Set<string>();
	private held = $state<Record<string, EnrichmentState>>({});

	constructor(subject: EnrichmentSubject) {
		this.subject = subject;
	}

	ask(id: string | undefined): void {
		if (id === undefined || this.asked.has(id)) return;
		this.asked.add(id);
		void enrichmentOf(this.subject, id).then((state) => {
			if (state) this.held[id] = state;
		});
	}

	follow(): void {
		whenChanged(libraryChanges, () => {
			const again = [...this.asked];
			this.asked.clear();
			for (const id of again) this.ask(id);
		});
	}

	of(id: string | undefined): EnrichmentState | null {
		return id === undefined ? null : (this.held[id] ?? null);
	}

	private reading(ids: readonly string[]): void {
		for (const id of ids) this.ask(id);
	}

	allKeptLocal(ids: readonly string[]): boolean {
		this.reading(ids);
		return ids.length > 0 && ids.every((id) => this.held[id]?.kept_local === true);
	}

	anyRefused(ids: readonly string[]): boolean {
		this.reading(ids);
		return ids.some((id) => this.held[id]?.refused === true);
	}

	why(ids: readonly string[]): string | undefined {
		this.reading(ids);
		for (const id of ids) {
			const said = this.held[id];
			if (said?.refused) return said.why || undefined;
		}
		return undefined;
	}

	mark(ids: readonly string[], state: EnrichmentState | null): void {
		if (!state) return;
		for (const id of ids) if (id === state.id) this.held[id] = state;
	}
}
