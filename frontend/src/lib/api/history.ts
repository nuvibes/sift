/* Asking the server what happened to one thing, and taking one of those things back. */
import { api } from './client';
import type { HistoryEvent } from '$lib/components/common/history';
import type { components } from './schema';

/** One page of a file's History and how many lines there are in all: the server's `FileHistoryPage`. */
export type FileHistoryPage = components['schemas']['FileHistoryPage'];

/** What happened to a file, oldest first, with the total the tab wears. */
export async function historyOfAsset(assetId: string, limit?: number): Promise<FileHistoryPage> {
	return api.get<FileHistoryPage>(`/assets/${encodeURIComponent(assetId)}/history`, {
		query: { limit }
	});
}

/** What happened to a person, oldest first. The same shape and the same bounds as a file's. */
export async function historyOfPerson(personId: string, limit?: number): Promise<HistoryEvent[]> {
	return api.get<HistoryEvent[]>(`/people/${encodeURIComponent(personId)}/history`, {
		query: { limit }
	});
}

/** What happened to one site, oldest first. */
export async function historyOfSite(siteId: string, limit?: number): Promise<HistoryEvent[]> {
	return api.get<HistoryEvent[]>(`/sites/${encodeURIComponent(siteId)}/history`, {
		query: { limit }
	});
}

/** What happened to one tag, oldest first. Its arrival, the files it has been put on (counted per
 * day and per whatever decided it) and a stash-box link. */
export async function historyOfTag(tagId: string, limit?: number): Promise<HistoryEvent[]> {
	return api.get<HistoryEvent[]>(`/tags/${encodeURIComponent(tagId)}/history`, {
		query: { limit }
	});
}

/** What happened to one collection, oldest first. */
export async function historyOfCollection(
	collectionId: string,
	limit?: number
): Promise<HistoryEvent[]> {
	return api.get<HistoryEvent[]>(`/collections/${encodeURIComponent(collectionId)}/history`, {
		query: { limit }
	});
}

/** What happened to one Photo Set, oldest first. */
export async function historyOfPhotoSet(
	photoSetId: string,
	limit?: number
): Promise<HistoryEvent[]> {
	return api.get<HistoryEvent[]>(`/photo-sets/${encodeURIComponent(photoSetId)}/history`, {
		query: { limit }
	});
}

/** What happened to one song, oldest first. */
export async function historyOfSong(songId: string, limit?: number): Promise<HistoryEvent[]> {
	return api.get<HistoryEvent[]>(`/songs/${encodeURIComponent(songId)}/history`, {
		query: { limit }
	});
}

/** A page of the files one press on many files named, those this account may see: the server's
 * `PressFilesPage`. */
export type PressFilesPage = components['schemas']['PressFilesPage'];

/** The next page of a press's files, from `offset`, for a line's "Show each". */
export async function pressFiles(eventId: string, offset: number): Promise<PressFilesPage> {
	return api.get<PressFilesPage>(`/ledger/${encodeURIComponent(eventId)}/files`, {
		query: { offset }
	});
}

/** A page of the files one press on a page's history named, those this account may see: the
 * server's `HistoryFilesPage`. */
export type HistoryFilesPage = components['schemas']['HistoryFilesPage'];

/** Where each page that pages its own lines' files lives. */
const PRESSED_ON = {
	collection: 'collections',
	photo_set: 'photo-sets',
	site: 'sites',
	song: 'songs'
} as const;

/** The next page of a press's files from `offset`, asked of the page it was done with, so the
 * answer is this account's own files only. */
export async function pressFilesOn(
	on: keyof typeof PRESSED_ON,
	id: string,
	eventId: string,
	offset: number
): Promise<HistoryFilesPage> {
	return api.get<HistoryFilesPage>(
		`/${PRESSED_ON[on]}/${encodeURIComponent(id)}/history/${encodeURIComponent(eventId)}/files`,
		{ query: { offset } }
	);
}

/** Take one workbench decision back, by its own id. */
export async function undoDecision(
	decisionId: string
): Promise<components['schemas']['UndoneView']> {
	return api.post<components['schemas']['UndoneView']>(
		`/workbench/decisions/${encodeURIComponent(decisionId)}/undo`,
		{}
	);
}

/** Take one event back, through whichever door recorded it; what `undoAt` answers. */
export async function undoHistoryEvent(event: HistoryEvent): Promise<string | null> {
	return event.undo ? await undoAt(event.undo) : null;
}

/** Take one act back through its door. Answers the server's words for any part it could not put
 *  back; null where the act went back whole. */
export async function undoAt(door: NonNullable<HistoryEvent['undo']>): Promise<string | null> {
	const id = encodeURIComponent(door.id);
	if (door.kind === 'move') {
		await api.post(`/moves/${id}/undo`, {});
		return null;
	}
	/* A rename, given back its old name by the thing's own slice. */
	if (door.kind === 'tag_rename') {
		await api.post(`/tags/renames/${id}/undo`, {});
		return null;
	}
	/* A Photo Set's rename, files, cover or details, each back through the set's own slice. */
	if (door.kind === 'photo_set_change') {
		const done = await api.post<components['schemas']['PhotoSetUndone']>(
			`/photo-sets/changes/${id}/undo`,
			{}
		);
		return done?.said ?? null;
	}
	return (await undoDecision(door.id))?.said ?? null;
}
