/* Asking the server what happened to one thing, and taking one of those things back. */
import { api } from './client';
import type { HistoryEvent } from '$lib/components/common/history';
import { undoneOf, type ToastWords } from '$lib/components/common/toast-pieces';
import type { components } from './schema';

/** One page of a file's History and how many lines there are in all: the server's `FileHistoryPage`. */
export type FileHistoryPage = components['schemas']['FileHistoryPage'];

/** What happened to a file, oldest first, with the total the tab wears. */
export async function historyOfAsset(
	assetId: string,
	ask: HistoryAsk = {}
): Promise<FileHistoryPage> {
	return api.get<FileHistoryPage>(`/assets/${encodeURIComponent(assetId)}/history`, {
		query: { ...ask }
	});
}

/** A page of one thing's History, oldest first, and how many lines it has in all: the server's
 * `HistoryPage`. */
export type HistoryPage = components['schemas']['HistoryPage'];

/** Which page: how many of the newest lines come after it, and how many lines it holds. */
export interface HistoryAsk {
	offset?: number;
	limit?: number;
	/** Words to find, in the whole of it. */
	q?: string;
}

/** What happened to a person: a page of it, oldest first, and how many lines there are in all. */
export async function historyOfPerson(
	personId: string,
	ask: HistoryAsk = {}
): Promise<HistoryPage> {
	return api.get<HistoryPage>(`/people/${encodeURIComponent(personId)}/history`, {
		query: { ...ask }
	});
}

/** What happened to one site, oldest first. */
export async function historyOfSite(siteId: string, ask: HistoryAsk = {}): Promise<HistoryPage> {
	return api.get<HistoryPage>(`/sites/${encodeURIComponent(siteId)}/history`, {
		query: { ...ask }
	});
}

/** What happened to one tag, oldest first. Its arrival, the files it has been put on (counted per
 * day and per whatever decided it) and a stash-box link. */
export async function historyOfTag(tagId: string, ask: HistoryAsk = {}): Promise<HistoryPage> {
	return api.get<HistoryPage>(`/tags/${encodeURIComponent(tagId)}/history`, {
		query: { ...ask }
	});
}

/** What happened to one collection, oldest first. */
export async function historyOfCollection(
	collectionId: string,
	ask: HistoryAsk = {}
): Promise<HistoryPage> {
	return api.get<HistoryPage>(`/collections/${encodeURIComponent(collectionId)}/history`, {
		query: { ...ask }
	});
}

/** What happened to one Photo Set, oldest first. */
export async function historyOfPhotoSet(
	photoSetId: string,
	ask: HistoryAsk = {}
): Promise<HistoryPage> {
	return api.get<HistoryPage>(`/photo-sets/${encodeURIComponent(photoSetId)}/history`, {
		query: { ...ask }
	});
}

/** What happened to one song, oldest first. */
export async function historyOfSong(songId: string, ask: HistoryAsk = {}): Promise<HistoryPage> {
	return api.get<HistoryPage>(`/songs/${encodeURIComponent(songId)}/history`, {
		query: { ...ask }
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
	person: 'people',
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

/** How one act is taken back: which door recorded it, and its id there. */
export type UndoDoor = NonNullable<HistoryEvent['undo']>;

/** The line an Undo was pressed on: what a toast says went back. */
export type UndoneLine = Parameters<typeof undoneOf>[0];

/** What an Undo of several acts says where some of them could not go back. */
export function undoneOfRun(undone: number, of: number): string | null {
	if (undone === of) return null;
	return `${undone.toLocaleString()} of ${of.toLocaleString()} undone. ${(of - undone).toLocaleString()} couldn't be undone`;
}

/** Take one act back through its door, and answer what a toast says of it: the line it was pressed
 *  on, or the server's words where part of the act could not go back or a rule leaves the file alone. */
export async function undoAt(door: UndoDoor, line: UndoneLine): Promise<ToastWords> {
	return (await leftBy(door)) ?? undoneOf(line);
}

/** Take the act back. The server's words where it has any; null where the act went back whole. */
async function leftBy(door: UndoDoor): Promise<ToastWords | null> {
	const id = encodeURIComponent(door.id);
	if (door.kind === 'move') {
		const done = await api.post<components['schemas']['OrganizeDone']>(`/moves/${id}/undo`, {});
		return done?.said ?? null;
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
	/* Every act of one press, as Undo all on its App History line. */
	if (door.kind === 'press') {
		const done = await api.post<components['schemas']['UndoneFoldView']>(
			`/ledger/${id}/undo-all`,
			{}
		);
		return undoneOfRun(done.undone, done.of);
	}
	/* One run's matches of a person, each put back through its own undo. */
	if (door.kind === 'recognized_run') {
		const done = await api.post<components['schemas']['UndoneFoldView']>(
			`/ledger/${id}/undo-run`,
			{}
		);
		return done ? undoneOfRun(done.undone, done.of) : null;
	}
	const done = await undoDecision(door.id);
	if (done.pieces?.length) return done.pieces;
	return done.said ?? (done.undone ? null : 'There was nothing left to undo');
}
