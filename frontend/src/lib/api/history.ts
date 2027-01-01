import { api } from './client';
import type { HistoryEvent } from '$lib/components/common/history';
import { undoneOf, type ToastWords } from '$lib/components/common/toast-pieces';
import type { components } from './schema';

export type FileHistoryPage = components['schemas']['FileHistoryPage'];

export async function historyOfAsset(
	assetId: string,
	ask: HistoryAsk = {}
): Promise<FileHistoryPage> {
	return api.get(`/assets/${encodeURIComponent(assetId)}/history`, {
		query: { ...ask }
	});
}

export type HistoryPage = components['schemas']['HistoryPage'];

export interface HistoryAsk {
	offset?: number;
	limit?: number;
	q?: string;
}

export async function historyOfPerson(
	personId: string,
	ask: HistoryAsk = {}
): Promise<HistoryPage> {
	return api.get(`/people/${encodeURIComponent(personId)}/history`, {
		query: { ...ask }
	});
}

export async function historyOfSite(siteId: string, ask: HistoryAsk = {}): Promise<HistoryPage> {
	return api.get(`/sites/${encodeURIComponent(siteId)}/history`, {
		query: { ...ask }
	});
}

export async function historyOfTag(tagId: string, ask: HistoryAsk = {}): Promise<HistoryPage> {
	return api.get(`/tags/${encodeURIComponent(tagId)}/history`, {
		query: { ...ask }
	});
}

export async function historyOfCollection(
	collectionId: string,
	ask: HistoryAsk = {}
): Promise<HistoryPage> {
	return api.get(`/collections/${encodeURIComponent(collectionId)}/history`, {
		query: { ...ask }
	});
}

export async function historyOfPhotoSet(
	photoSetId: string,
	ask: HistoryAsk = {}
): Promise<HistoryPage> {
	return api.get(`/photo-sets/${encodeURIComponent(photoSetId)}/history`, {
		query: { ...ask }
	});
}

export async function historyOfSong(songId: string, ask: HistoryAsk = {}): Promise<HistoryPage> {
	return api.get(`/songs/${encodeURIComponent(songId)}/history`, {
		query: { ...ask }
	});
}

export type PressFilesPage = components['schemas']['PressFilesPage'];

export async function pressFiles(eventId: string, offset: number): Promise<PressFilesPage> {
	return api.get(`/ledger/${encodeURIComponent(eventId)}/files`, {
		query: { offset }
	});
}

export type HistoryFilesPage = components['schemas']['HistoryFilesPage'];

const PRESSED_ON = {
	collection: 'collections',
	person: 'people',
	photo_set: 'photo-sets',
	site: 'sites',
	song: 'songs'
} as const;

export async function pressFilesOn(
	on: keyof typeof PRESSED_ON,
	id: string,
	eventId: string,
	offset: number
): Promise<HistoryFilesPage> {
	return api.get(
		`/${PRESSED_ON[on]}/${encodeURIComponent(id)}/history/${encodeURIComponent(eventId)}/files`,
		{ query: { offset } }
	);
}

export async function undoDecision(
	decisionId: string
): Promise<components['schemas']['UndoneView']> {
	return api.post(`/workbench/decisions/${encodeURIComponent(decisionId)}/undo`, {});
}

export type UndoDoor = NonNullable<HistoryEvent['undo']>;

export type UndoneLine = Parameters<typeof undoneOf>[0];

export function undoneOfRun(undone: number, of: number): string | null {
	if (undone === of) return null;
	return `${undone.toLocaleString()} of ${of.toLocaleString()} undone. ${(of - undone).toLocaleString()} couldn't be undone`;
}

export async function undoAt(door: UndoDoor, line: UndoneLine): Promise<ToastWords> {
	return (await leftBy(door)) ?? undoneOf(line);
}

async function leftBy(door: UndoDoor): Promise<ToastWords | null> {
	const id = encodeURIComponent(door.id);
	if (door.kind === 'move') {
		const done = await api.post(`/moves/${id}/undo`, {});
		return done?.said ?? null;
	}
	if (door.kind === 'tag_rename') {
		await api.post(`/tags/renames/${id}/undo`, {});
		return null;
	}
	if (door.kind === 'photo_set_change') {
		const done = await api.post(`/photo-sets/changes/${id}/undo`, {});
		return done?.said ?? null;
	}
	if (door.kind === 'press') {
		const done = await api.post(`/ledger/${id}/undo-all`, {});
		return undoneOfRun(done.undone, done.of);
	}
	if (door.kind === 'recognized_run') {
		const done = await api.post(`/ledger/${id}/undo-run`, {});
		return done ? undoneOfRun(done.undone, done.of) : null;
	}
	const done = await undoDecision(door.id);
	if (done.pieces?.length) return done.pieces;
	return done.said ?? (done.undone ? null : 'There was nothing left to undo');
}
