import { ApiError, api } from '$lib/api/client';
import { reasonFor } from '$lib/library/bulk';
import { filesSaid } from '$lib/entity/entity-counts';
import { toasts } from '$lib/shell/toasts.svelte';
import {
	place,
	thing,
	wordsOf,
	type ToastPiece,
	type ToastWords
} from '$lib/components/common/toast-pieces';
import type { components } from '$lib/api/schema';

function why<T extends ToastWords>(error: unknown, fallback: T): string | T {
	return error instanceof ApiError && error.detail ? error.detail : fallback;
}

const WATCH = [' Follow it in ', place('Activity', '/settings/tasks?show=now'), '.'];

export type EnrichSubject = 'person' | 'site' | 'tag';

const ABOUT: Record<EnrichSubject, [string, string]> = {
	person: ['this Person', 'these People'],
	site: ['this Site', 'these Sites'],
	tag: ['this Tag', 'these Tags']
};

export async function enrichMany(
	subject: EnrichSubject,
	ids: string[],
	box = '',
	name = ''
): Promise<boolean> {
	if (ids.length === 0) return false;
	const [one, several] = ABOUT[subject];
	try {
		const started = await api.post<components['schemas']['EnrichStarted']>('/stash-boxes/enrich', {
			body: { subject, ids, ...(box ? { box } : {}) }
		});
		const asked = started.asked ?? ids.length;
		const about =
			asked !== 1
				? asked.toLocaleString()
				: ids.length === 1 && name
					? thing(subject, ids[0], name)
					: one;
		toasts.show(['Looking up ', about, ' on your stash-boxes.', ...WATCH], { tone: 'success' });
		return true;
	} catch (error) {
		const named = name ? thing(subject, ids[0], name) : one;
		const about = ids.length === 1 ? named : several;
		toasts.show(why(error, ["Sift couldn't look up ", about, ' on your stash-boxes']), {
			tone: 'error',
			failure: error
		});
		return false;
	}
}

export async function enrichFolder(folderId: string, name: string): Promise<void> {
	const folder = thing('folder', folderId, name);
	try {
		await api.post('/stash-boxes/scan', { body: { folder: folderId, auto: true } });
		toasts.show(['Looking up the files in ', folder, ' on your stash-boxes.', ...WATCH], {
			tone: 'success'
		});
	} catch (error) {
		toasts.show(why(error, ["Sift couldn't look up ", folder]), {
			tone: 'error',
			failure: error
		});
	}
}

const LOOKED_UP_PER_ASK = 500;

export async function lookUpSongs(ids: string[], again = false): Promise<boolean> {
	if (ids.length === 0) return false;
	try {
		for (let start = 0; start < ids.length; start += LOOKED_UP_PER_ASK) {
			const pressed = await api.post<components['schemas']['LookupPressed']>(
				'/music/lookup/files',
				{
					body: {
						asset_ids: ids.slice(start, start + LOOKED_UP_PER_ASK),
						...(again ? { again: true } : {})
					}
				}
			);
			toasts.show(pressed.pieces?.length ? pressed.pieces : pressed.said, {
				tone: pressed.queued > 0 ? 'success' : 'info'
			});
		}
		return true;
	} catch (error) {
		toasts.show(why(error, "Sift couldn't look up those files on AcoustID"), {
			tone: 'error',
			failure: error
		});
		return false;
	}
}

const NAMED_PER_ASK = 1000;

type Asked = Omit<components['schemas']['ScanStarted'], 'job_id' | 'started'>;

async function askInChunks(ids: string[], options: object): Promise<Asked> {
	const done: Asked = {
		asked: 0,
		skipped: 0,
		reason: null,
		reason_many: null,
		vault_locked: false,
		kept_local: false
	};
	let refused: unknown = null;
	for (let at = 0; at < ids.length; at += NAMED_PER_ASK) {
		const part = ids.slice(at, at + NAMED_PER_ASK);
		try {
			const one = await api.post<components['schemas']['ScanStarted']>('/stash-boxes/scan', {
				body: { assets: part, ...options }
			});
			done.asked += one.asked || part.length;
			done.skipped += one.skipped;
			done.reason ??= one.reason;
			done.reason_many ??= one.reason_many;
			done.vault_locked ||= one.vault_locked;
			done.kept_local ||= one.kept_local;
		} catch (error) {
			refused ??= error;
			done.skipped += part.length;
			done.reason ??= why(error, "Sift couldn't look up those files on your stash-boxes");
			done.vault_locked ||= error instanceof ApiError && error.status === 423;
		}
	}
	if (done.asked === 0 && refused !== null) throw refused;
	return done;
}

function theFile(ids: string[], name: string): string | ToastPiece {
	return name ? thing('asset', ids[0], name) : 'this file';
}

export async function enrichFiles(
	ids: string[],
	{ quiet = false, box = '', auto = false, again = false, name = '' } = {}
): Promise<string | null> {
	if (ids.length === 0) return null;
	try {
		const started = await askInChunks(ids, {
			...(box ? { box } : {}),
			...(auto ? { auto } : {}),
			...(again ? { again } : {})
		});
		const asked = started.asked || ids.length;
		if (started.skipped > 0 && started.reason) {
			const why = reasonFor(started, started.skipped) ?? started.reason;
			if (!quiet) {
				const honoured = started.vault_locked || started.kept_local;
				toasts.show(
					`Looking up ${asked.toLocaleString()} of ${ids.length.toLocaleString()} files on your stash-boxes. ${why}`,
					{
						tone: honoured ? 'info' : 'error',
						icon: started.vault_locked ? 'lock' : started.kept_local ? 'shield' : undefined
					}
				);
			}
			return why;
		}
		if (!quiet) {
			const lands = auto
				? 'Sift applies exact matches automatically. You can review the rest in '
				: 'You can review the results in ';
			const about = asked === 1 ? theFile(ids, name) : filesSaid(asked);
			toasts.show(
				[
					'Looking up ',
					about,
					' on your stash-boxes. ',
					lands,
					place('Organize', '/organize'),
					'.'
				],
				{ tone: 'success' }
			);
		}
		return null;
	} catch (error) {
		const said: ToastWords = why(error, [
			"Sift couldn't look up ",
			ids.length === 1 ? theFile(ids, name) : 'those files',
			' on your stash-boxes'
		]);
		if (!quiet) toasts.show(said, { tone: 'error', failure: error });
		return wordsOf(said);
	}
}
