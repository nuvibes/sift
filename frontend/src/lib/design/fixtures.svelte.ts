import { api } from '$lib/api/client';
import type { EditableAsset } from '$lib/edit/edit.svelte';
import type { MoveTarget } from '$lib/components/MoveDialog.svelte';
import type { ShareTarget } from '$lib/library/sharing';
import type { TileItem } from '$lib/components/Tile.svelte';
import type { components } from '$lib/api/schema';
import {
	LIVE,
	LOOKUP_KEY,
	LOOKUP_ROUTE_KEY,
	type LookupWire
} from '$lib/settings-ui/music-lookup.svelte';

/* LIVE: nothing moves it (the DESIGN GALLERY's samples, read once to draw its components with real data) */

interface Borrowed {
	assetId: string | null;
	personId: string | null;
	asked: boolean;
}

const found = $state<Borrowed>({ assetId: null, personId: null, asked: false });

let asking: Promise<void> | null = null;

async function ask(): Promise<void> {
	try {
		const assets = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
			query: { limit: 1, counted: 'false' }
		});
		found.assetId = assets.items[0]?.id ?? null;
	} catch {
		found.assetId = null;
	}
	try {
		const people = await api.get<components['schemas']['PeopleList']>('/people', {
			query: { limit: 1 }
		});
		found.personId = people.items[0]?.id ?? null;
	} catch {
		found.personId = null;
	}
	found.asked = true;
}

export function borrowed(): Borrowed {
	asking ??= ask();
	return found;
}

export const TILE: TileItem = {
	id: 'gallery-tile',
	media_type: 'video',
	duration_ms: 112_000,
	resume_ms: 40_000,
	shared: true,
	shared_here: true,
	views: 3
};

export const EDITABLE: EditableAsset = {
	id: 'gallery-tile',
	media_type: 'video',
	width: 1920,
	height: 1080,
	duration_ms: 112_000,
	filename: 'a clip you imported.mp4',
	art: null,
	sprite: null
};

export const FOLDERS: readonly MoveTarget[] = [
	{ id: 'one', name: 'Sift Downloads', path: '/media/downloads' },
	{ id: 'two', name: 'Imported', path: '/media/imported' }
];

export const SHARING: ShareTarget[] = [{ type: 'item', id: 'gallery-tile', label: 'One clip' }];

export const PEOPLE = [
	{ id: 'p1', name: 'Someone' },
	{ id: 'p2', name: 'Someone else' },
	{ id: 'p3', name: 'A third person' }
];

export const TAGS = [
	{ id: 't1', name: 'beach' },
	{ id: 't2', name: 'sunset' },
	{ id: 't3', name: 'portrait' }
];

export function lookupInMemory(): LookupWire {
	let held = { on: false, key_set: false, key_ready: false, route: null as string | null };
	const now = () => ({
		...held,
		owed: held.on && held.key_ready ? 3 : 0,
		not_known: 0,
		ask_again: 0,
		ask_again_after_days: 30,
		source: 'acoustid',
		label: 'AcoustID',
		ready: held.on && held.key_ready
	});
	return {
		read: async () => now(),
		declared: () => LIVE.declared(),
		save: async (values) => {
			if (LOOKUP_KEY in values) held = { ...held, on: values[LOOKUP_KEY] === true };
			if (LOOKUP_ROUTE_KEY in values) {
				const route = values[LOOKUP_ROUTE_KEY];
				held = { ...held, route: typeof route === 'string' ? route : null };
			}
		},
		setKey: async () => {
			held = { ...held, key_set: true, key_ready: true };
			return now();
		},
		deleteKey: async () => {
			held = { ...held, key_set: false, key_ready: false };
			return now();
		},
		test: async () => ({ ok: true, said: 'Nothing was sent. This is the gallery.' }),
		askAgain: async () => ({
			job_id: null,
			queued: 0,
			left_out: 0,
			said: 'Nothing was sent. This is the gallery.',
			pieces: []
		})
	};
}
