/** Asking the stash-boxes about a selection of people, sites or tags. */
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

/** What the server said about a refusal, when it said something worth repeating. */
function why<T extends ToastWords>(error: unknown, fallback: T): string | T {
	return error instanceof ApiError && error.detail ? error.detail : fallback;
}

const WATCH = [' Follow it in ', place('Activity', '/settings/tasks?show=now'), '.'];

/** What kind of thing is being enriched. The server names the same three. */
export type EnrichSubject = 'person' | 'site' | 'tag';

/** One of them and several, where no name is in hand. */
const ABOUT: Record<EnrichSubject, [string, string]> = {
	person: ['this Person', 'these People'],
	site: ['this Site', 'these Sites'],
	tag: ['this Tag', 'these Tags']
};

/** Ask about these, say what happened, and answer whether they were asked about. */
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
			// The flyout's answer: a box's word, `EVERY_BOX` for every switched-on box, or nothing
			// for whatever Settings says ("Auto-enrich using").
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

/** Ask the stash-boxes about the FILES in one folder, and everything under it. */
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

/** The most files one press of the lookup names. The server refuses more, with the same figure. */
const LOOKED_UP_PER_ASK = 500;

/** Ask AcoustID which song each of these files is: the lookup task, pressed for THESE files;
 * answers whether every press was taken. */
export async function lookUpSongs(ids: string[], again = false): Promise<boolean> {
	if (ids.length === 0) return false;
	try {
		/* Five hundred a press, the route's own ceiling and every bulk write's: a bigger selection
		   is several presses, each its own walk on Activity, and each says what it queued. */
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

/** The most files one ask names: the route's own ceiling, the most one Select all picks. */
const NAMED_PER_ASK = 1000;

type Asked = Omit<components['schemas']['ScanStarted'], 'job_id' | 'started'>;

/** A selection of any size, asked about a thousand at a time and answered as one. */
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

/* The one file, by the name its screen shows it under. */
function theFile(ids: string[], name: string): string | ToastPiece {
	return name ? thing('asset', ids[0], name) : 'this file';
}

/** Ask the stash-boxes what these FILES are, by the fingerprints Sift already holds. */
export async function enrichFiles(
	ids: string[],
	{ quiet = false, box = '', auto = false, again = false, name = '' } = {}
): Promise<string | null> {
	if (ids.length === 0) return null;
	try {
		// `box` is the flyout's answer: this stash-box, or empty for every switched-on one.
		const started = await askInChunks(ids, {
			...(box ? { box } : {}),
			...(auto ? { auto } : {}),
			...(again ? { again } : {})
		});
		/* THE COUNT IS THE SERVER'S, AND SO IS WHAT WAS LEFT OUT. */
		const asked = started.asked || ids.length;
		if (started.skipped > 0 && started.reason) {
			// Worded for how many were LEFT OUT, not for how many went.
			const why = reasonFor(started, started.skipped) ?? started.reason;
			if (!quiet) {
				// Nothing failed where the vault or "Do not enrich" held a file back: each did
				// exactly what it was asked to do, the same reasoning `announceRefusal` gives for
				// its tone.
				const honoured = started.vault_locked || started.kept_local;
				// Grouped the way every other count a person reads is (`entity-counts`): "Asking
				// about 996 of 1000" beside a bar saying "1,000 files selected" would be the same
				// number written two ways on one screen.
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
			// Auto-enrich says what lands on its own and what waits; Enrich says everything waits.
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
