/* What a Theater cell plays: a file, or a Loop of one. A Loop is asked of the server by id, so its
 * ends and name are today's and it stays within what the account sees. */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import type { Loop } from '$lib/player/loop.svelte';
import type { Playable } from './cell.svelte';
import { keptFile } from './kept';

/** A Loop as a cell carries it: its ends in seconds, as every player holds a loop. */
export interface CarriedLoop {
	id: string;
	name: string | null;
	from: number;
	to: number;
}

export type Plays =
	{ kind: 'file'; file: Playable } | { kind: 'loop'; file: Playable; loop: CarriedLoop };

/** One thing handed to the Theater by id (Open in Theater). */
export type Handed = { kind: 'file'; id: string } | { kind: 'loop'; id: string };

export function asFile(file: Playable): Plays {
	return { kind: 'file', file };
}

export function handedFiles(ids: readonly string[]): Handed[] {
	return ids.map((id) => ({ kind: 'file', id }));
}

export function handedLoops(ids: readonly string[]): Handed[] {
	return ids.map((id) => ({ kind: 'loop', id }));
}

/** What tells two things on a wall apart: two Loops of one file are not the same thing. */
export function keyOf(plays: Plays): string {
	return plays.kind === 'loop' ? `loop:${plays.loop.id}` : plays.file.id;
}

export function isHanded(handed: Handed, plays: Plays): boolean {
	if (handed.kind !== plays.kind) return false;
	return plays.kind === 'loop' ? handed.id === plays.loop.id : handed.id === plays.file.id;
}

/** What a cell says it plays: a Loop's own name where it has one, else the file's. */
export function titleOf(plays: Plays): string | null {
	const named = plays.kind === 'loop' ? plays.loop.name?.trim() : '';
	return named || (plays.file.original_filename ?? null);
}

/**
 * What is carried now: a Loop only while its stretch is the one running, so a mark moved or cleared
 * in the cell leaves the file.
 */
export function carried(plays: Plays | null, marks: Loop): Plays | null {
	if (plays?.kind !== 'loop') return plays;
	const { file, loop } = plays;
	return marks.holds(file.id, loop.from, loop.to) ? plays : asFile(file);
}

/**
 * A Loop asked of the server, with its file as a cell knows one: null when the Loop was deleted,
 * is not shown to this account, or its file is gone or hidden (`keptFile`).
 */
export async function keptLoop(asked: string): Promise<Plays | null> {
	let found: components['schemas']['LoopSummary'];
	try {
		found = await api.get<components['schemas']['LoopSummary']>(`/loops/${asked}`);
	} catch {
		return null;
	}
	if (!(found.end_ms > found.start_ms)) return null;
	const file = await keptFile(found.asset_id);
	if (file === null) return null;
	const loop = {
		id: found.id,
		name: found.name ?? null,
		from: found.start_ms / 1000,
		to: found.end_ms / 1000
	};
	return { kind: 'loop', file, loop };
}

/** One handed thing as a cell plays it, or null where the account cannot have it. */
export async function keptPlays(handed: Handed): Promise<Plays | null> {
	if (handed.kind === 'loop') return keptLoop(handed.id);
	const file = await keptFile(handed.id);
	return file === null ? null : asFile(file);
}
