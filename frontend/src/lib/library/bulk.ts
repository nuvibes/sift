// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a write over a selection left out, said once for the whole application. */

import { ApiError } from '$lib/api/client';
import { faultIn } from '$lib/api/fault';
import type { components } from '$lib/api/schema';
import { toasts } from '$lib/shell/toasts.svelte';
import { vaultPrompt } from '$lib/shell/vault.svelte';
import { counted } from '$lib/entity/entity-counts';
import {
	filesNamed,
	thing,
	type ToastPiece,
	type ToastWords
} from '$lib/components/common/toast-pieces';
import type { FilesAdded } from './files-added';

/** What every bulk write answers, from the schema the server publishes. */
export type BulkWriteDone = Pick<
	components['schemas']['BulkWriteStarted'],
	'changed' | 'skipped' | 'reason' | 'reason_many' | 'vault_locked'
>;

/** Say what a bulk write could not do, if it could not do all of it. */
/** The server's reason, worded for the number this screen is about to say. */
export function reasonFor(
	// The two wordings and nothing else, so anything answering in this shape can use it.
	said: Pick<BulkWriteDone, 'reason' | 'reason_many'>,
	of: number
): string | null {
	if (of === 1) return said.reason ?? null;
	return said.reason_many ?? said.reason ?? null;
}

/** One file a write left as it was, named by the server for the viewer who pressed. */
export type FileLeft = components['schemas']['FileLeft'];

type Words = (string | ToastPiece)[];

/** The files left, by name and linked, the rest a press away; `otherwise` where none can be named. */
export function leftNamed(left: readonly FileLeft[], total: number, otherwise: string): Words {
	const [first] = left;
	if (first === undefined) return [otherwise];
	/* Nothing more is known of the rest, so there is no list to open. */
	if (left.length === 1 && total > 1)
		return [thing('asset', first.asset_id, first.name), ` and ${counted(total - 1)} more`];
	return filesNamed(
		left.map((one) => ({ id: one.asset_id, name: one.name })),
		total
	);
}

/** Plain words where nothing in them is named. */
export function sayable(words: Words): ToastWords {
	return words.every((one) => typeof one === 'string') ? words.join('') : words;
}

export function announceSkipped(
	done: BulkWriteDone & Stopped & { left?: readonly FileLeft[] },
	noun = 'file',
	/** What the files could not be: a delete says removed, for either kind of delete. */
	unable: 'included' | 'removed' = 'included'
): void {
	if (done.skipped <= 0) return;
	const many = done.skipped === 1 ? `One ${noun}` : `${counted(done.skipped)} ${noun}s`;
	const reason = reasonFor(done, done.skipped);
	// How many were left stays said, so a fault adds its reference and not its whole sentence.
	const why = reason === faultIn(done.failure)?.said ? null : reason;
	const which = leftNamed(done.left ?? [], done.skipped, many);
	toasts.show(sayable([...which, ` couldn't be ${unable}.${why ? ` ${why}` : ''}`]), {
		// Red only where NOTHING landed. Where the rest of the work went through, painting the
		// whole thing as a failure says the write did not happen, and it did.
		tone: done.changed > 0 ? 'info' : 'error',
		partFailure: done.failure,
		// The one fact the tone cannot carry, which is what the icon override is for: this is a
		// lock, not a loss.
		icon: done.vault_locked ? 'lock' : undefined,
		// Only where unlocking would actually change the answer.
		action: done.vault_locked ? { label: 'Unlock', run: () => vaultPrompt.ask() } : undefined
	});
}

/** What files dropped on one thing did: `added`, or `already` where all that could be reached were
 * there. Where none could, only what was left out is said. */
export function announceDropped(
	done: BulkWriteDone & Stopped,
	asked: number,
	said: { added: ToastWords; already: ToastWords },
	noun?: string
): void {
	if (done.changed > 0 || done.skipped < asked)
		toasts.show(done.changed > 0 ? said.added : said.already, { tone: 'success' });
	announceSkipped(done, noun);
}

/** A delete's answer: the server's `DeleteDone`, which counts its refusals by kind and names the
 * task a large selection was handed to. */
export type DeleteDone = components['schemas']['DeleteDone'];

/** What a delete kept, by kind, in one toast: moved files, files a program has open, and
 * any other refusal in the server's words. */
export function announceKept(done: DeleteDone): void {
	if (done.skipped <= 0) return;
	const moved = done.moved ?? 0;
	const inUse = done.in_use ?? 0;
	const other = done.skipped - moved - inUse;
	if (moved === 0 && inUse === 0) {
		announceSkipped(done, 'file', 'removed');
		return;
	}
	const kept = done.left ?? [];
	const which = (why: (typeof kept)[number]['why'], total: number, otherwise: string) =>
		leftNamed(
			kept.filter((one) => one.why === why),
			total,
			otherwise
		);
	const said: Words[] = [];
	if (moved === 1)
		said.push([
			"Sift couldn't find ",
			...which('moved', 1, 'one file'),
			' in its folder. The next scan looks for it again.'
		]);
	else if (moved > 1)
		said.push([
			"Sift couldn't find ",
			...which('moved', moved, `${counted(moved)} files`),
			' in their folders. The next scan looks for them again.'
		]);
	if (inUse > 0)
		said.push([
			...which('in_use', inUse, inUse === 1 ? 'One file' : `${counted(inUse)} files`),
			`${inUse === 1 ? ' is' : ' are'} open in ${
				done.in_use_by_sift ? 'Sift, for a task or a player,' : 'another program,'
			} so Sift didn't remove ${inUse === 1 ? 'it' : 'them'}.${
				done.in_use_by_sift ? ' Try again in a moment.' : ''
			}`
		]);
	if (other > 0) {
		const why = reasonFor(
			{ reason: done.other_reason, reason_many: done.other_reason_many },
			other
		);
		said.push([
			...which('other', other, other === 1 ? 'One file' : `${counted(other)} files`),
			` couldn't be removed.${why ? ` ${why}` : ''}`
		]);
	}
	toasts.show(sayable(said.flatMap((one, at) => (at ? [' ', ...one] : one))), {
		tone: done.changed > 0 ? 'info' : 'error',
		action: done.vault_locked ? { label: 'Unlock', run: () => vaultPrompt.ask() } : undefined
	});
}

/** One answer out of several, for a screen that sends one request per destination. */
export function mergeBulk(results: (FilesAdded & Stopped)[]): FilesAdded & Stopped {
	const stopped = results.find((done) => done.skipped > 0);
	/* Named only while every call that added a file added that one alone. */
	const added = results.filter((done) => done.changed > 0);
	const only = added.every((done) => done.only?.id === added[0].only?.id) ? added[0]?.only : null;
	return {
		changed: results.reduce((total, done) => total + done.changed, 0),
		skipped: stopped?.skipped ?? 0,
		reason: stopped?.reason ?? null,
		// Taken from the SAME answer as the sentence beside it.
		reason_many: stopped?.reason_many ?? null,
		vault_locked: stopped?.vault_locked ?? false,
		...(only === undefined ? {} : { only }),
		...(stopped?.failure === undefined ? {} : { failure: stopped.failure })
	};
}

/* The status a write gets when the asker's OWN vault is concealing the one file it named. */
const VAULT_LOCKED = 423;

/** Say why ONE write was refused, and offer the way through when there is one. */
export function announceRefusal(caught: unknown, fallback = "Sift couldn't save the change"): void {
	const locked = caught instanceof ApiError && caught.status === VAULT_LOCKED;
	if (!locked) {
		toasts.show(fallback, { tone: 'error', failure: caught });
		return;
	}
	toasts.show(caught.detail ?? 'This item is in Hidden. Unlock Hidden to include it.', {
		// Not an error. Nothing failed: the vault did exactly what it was asked to do, and the same
		// reasoning `announceSkipped` gives for its own tone applies with more force here.
		tone: 'info',
		icon: 'lock',
		action: { label: 'Unlock', run: () => vaultPrompt.ask() }
	});
}

/** The most ids one write may carry. The server's own cap, declared in five slices as 500 and
 * repeated here so a client that would be refused never sends the request. */
export const MOST_PER_WRITE = 500;

/** The ids as however many requests they take. */
export function inChunks(ids: readonly string[]): string[][] {
	const chunks: string[][] = [];
	for (let at = 0; at < ids.length; at += MOST_PER_WRITE)
		chunks.push(ids.slice(at, at + MOST_PER_WRITE));
	return chunks;
}

/** What was caught where a request of the write failed outright, for the toast that says so. */
export interface Stopped {
	failure?: unknown;
}

/** The files a write is over: some by id, or everything a wall matches (`Everything`). */
export type Files =
	readonly string[] | { readonly asked: Extract<FilesAsked, { selection: unknown }>['selection'] };

/** How a request names its files: one or the other, never both. */
export type FilesAsked =
	{ asset_ids: string[] } | { selection: { id: string; except_ids: string[] } };

/** What a write over `Files` came to, or the task that a selection of everything was handed to. */
export type FilesWritten = FilesAdded & Stopped & { job_id?: string | null };

/** One bulk write over files named either way: the one place a request is told which. A refusal of a
 * selection of everything is thrown, since none of it was done. */
export async function overFiles(
	files: Files,
	send: (files: FilesAsked) => Promise<FilesAdded>
): Promise<FilesWritten> {
	if ('asked' in files) return await send({ selection: files.asked });
	return await overChunks(files, (chunk) => send({ asset_ids: chunk }));
}

/** Run one bulk write over a selection of any size, as however many requests it takes. */
export async function overChunks(
	ids: readonly string[],
	send: (chunk: string[]) => Promise<FilesAdded>
): Promise<FilesAdded & Stopped> {
	const done: FilesAdded & Stopped = {
		changed: 0,
		skipped: 0,
		reason: null,
		reason_many: null,
		vault_locked: false
	};
	for (let at = 0; at < ids.length; at += MOST_PER_WRITE) {
		const chunk = ids.slice(at, at + MOST_PER_WRITE);
		let answer: FilesAdded;
		try {
			answer = await send(chunk);
		} catch (failure) {
			// Everything from this chunk onwards, because none of it was attempted.
			done.skipped += ids.length - at;
			// One wording for both numbers: a request that failed outright names no count, so the
			// same sentence is true of the one file left and of the four thousand.
			const stopped =
				failure instanceof ApiError
					? failure.message
					: 'Sift stopped before it finished. Try again.';
			done.reason ??= stopped;
			done.reason_many ??= stopped;
			done.failure = failure;
			return done;
		}
		/* Named only while it is the one file added across every chunk. */
		if (answer.changed > 0) done.only = done.changed === 0 ? answer.only : null;
		done.changed += answer.changed;
		done.skipped += answer.skipped;
		// The FIRST reason and the first flag, kept rather than replaced.
		done.reason ??= answer.reason;
		done.reason_many ??= answer.reason_many;
		done.vault_locked ||= answer.vault_locked;
	}
	return done;
}
