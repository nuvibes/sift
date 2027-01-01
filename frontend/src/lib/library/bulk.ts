// SPDX-License-Identifier: AGPL-3.0-or-later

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

export type BulkWriteDone = Pick<
	components['schemas']['BulkWriteStarted'],
	'changed' | 'skipped' | 'reason' | 'reason_many' | 'vault_locked'
>;

export function reasonFor(
	said: Pick<BulkWriteDone, 'reason' | 'reason_many'>,
	of: number
): string | null {
	if (of === 1) return said.reason ?? null;
	return said.reason_many ?? said.reason ?? null;
}

export type FileLeft = components['schemas']['FileLeft'];

type Words = (string | ToastPiece)[];

export function leftNamed(left: readonly FileLeft[], total: number, otherwise: string): Words {
	const [first] = left;
	if (first === undefined) return [otherwise];
	if (left.length === 1 && total > 1)
		return [thing('asset', first.asset_id, first.name), ` and ${counted(total - 1)} more`];
	return filesNamed(
		left.map((one) => ({ id: one.asset_id, name: one.name })),
		total
	);
}

export function sayable(words: Words): ToastWords {
	return words.every((one) => typeof one === 'string') ? words.join('') : words;
}

export function announceSkipped(
	done: BulkWriteDone & Stopped & { left?: readonly FileLeft[] },
	noun = 'file',
	unable: 'included' | 'removed' = 'included'
): void {
	if (done.skipped <= 0) return;
	const many = done.skipped === 1 ? `One ${noun}` : `${counted(done.skipped)} ${noun}s`;
	const reason = reasonFor(done, done.skipped);
	const why = reason === faultIn(done.failure)?.said ? null : reason;
	const which = leftNamed(done.left ?? [], done.skipped, many);
	toasts.show(sayable([...which, ` couldn't be ${unable}.${why ? ` ${why}` : ''}`]), {
		tone: done.changed > 0 ? 'info' : 'error',
		partFailure: done.failure,
		icon: done.vault_locked ? 'lock' : undefined,
		action: done.vault_locked ? { label: 'Unlock', run: () => vaultPrompt.ask() } : undefined
	});
}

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

export type DeleteDone = components['schemas']['DeleteDone'];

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
			'. The next scan looks for it again.'
		]);
	else if (moved > 1)
		said.push([
			"Sift couldn't find ",
			...which('moved', moved, `${counted(moved)} files`),
			'. The next scan looks for them again.'
		]);
	if (inUse > 0)
		said.push([
			...which('in_use', inUse, inUse === 1 ? 'One file' : `${counted(inUse)} files`),
			`${inUse === 1 ? ' is' : ' are'} open in ${
				done.in_use_by_sift ? 'Sift, for a task or a player,' : 'another app,'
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

export function mergeBulk(results: (FilesAdded & Stopped)[]): FilesAdded & Stopped {
	const stopped = results.find((done) => done.skipped > 0);
	const added = results.filter((done) => done.changed > 0);
	const only = added.every((done) => done.only?.id === added[0].only?.id) ? added[0]?.only : null;
	return {
		changed: results.reduce((total, done) => total + done.changed, 0),
		skipped: stopped?.skipped ?? 0,
		reason: stopped?.reason ?? null,
		reason_many: stopped?.reason_many ?? null,
		vault_locked: stopped?.vault_locked ?? false,
		...(only === undefined ? {} : { only }),
		...(stopped?.failure === undefined ? {} : { failure: stopped.failure })
	};
}

const VAULT_LOCKED = 423;

export function announceRefusal(caught: unknown, fallback = "Sift couldn't save the change"): void {
	const locked = caught instanceof ApiError && caught.status === VAULT_LOCKED;
	if (!locked) {
		toasts.show(fallback, { tone: 'error', failure: caught });
		return;
	}
	toasts.show(caught.detail ?? 'This item is hidden. Unlock Hidden to include it.', {
		tone: 'info',
		icon: 'lock',
		action: { label: 'Unlock', run: () => vaultPrompt.ask() }
	});
}

export const MOST_PER_WRITE = 500;

export function inChunks(ids: readonly string[]): string[][] {
	const chunks: string[][] = [];
	for (let at = 0; at < ids.length; at += MOST_PER_WRITE)
		chunks.push(ids.slice(at, at + MOST_PER_WRITE));
	return chunks;
}

export interface Stopped {
	failure?: unknown;
}

export type Files =
	readonly string[] | { readonly asked: Extract<FilesAsked, { selection: unknown }>['selection'] };

export type FilesAsked =
	{ asset_ids: string[] } | { selection: { id: string; except_ids: string[] } };

export type FilesWritten = FilesAdded & Stopped & { job_id?: string | null };

export async function overFiles(
	files: Files,
	send: (files: FilesAsked) => Promise<FilesAdded>
): Promise<FilesWritten> {
	if ('asked' in files) return await send({ selection: files.asked });
	return await overChunks(files, (chunk) => send({ asset_ids: chunk }));
}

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
			done.skipped += ids.length - at;
			const stopped =
				failure instanceof ApiError ? failure.message : "Sift couldn't finish. Try again.";
			done.reason ??= stopped;
			done.reason_many ??= stopped;
			done.failure = failure;
			return done;
		}
		if (answer.changed > 0) done.only = done.changed === 0 ? answer.only : null;
		done.changed += answer.changed;
		done.skipped += answer.skipped;
		done.reason ??= answer.reason;
		done.reason_many ??= answer.reason_many;
		done.vault_locked ||= answer.vault_locked;
	}
	return done;
}
