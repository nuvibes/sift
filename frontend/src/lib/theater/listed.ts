import type { MediaKind } from './cell.svelte';
import { isHanded, keptPlays, type Handed, type Plays } from './plays';

export const MOST_HANDED = 1000;

const LISTED_PAGE = 12;

export function dealt<T>(handed: readonly T[], at: number, cells: number): T[] {
	const mine: T[] = [];
	for (let next = at; next < Math.min(handed.length, MOST_HANDED); next += cells)
		mine.push(handed[next]);
	return mine;
}

export function playsAs(kind: MediaKind, mediaType: string): boolean {
	return kind === 'all' || mediaType === 'video' || mediaType === 'gif';
}

export async function listedPage(
	handed: readonly Handed[],
	from: number,
	kind: MediaKind
): Promise<{ items: Plays[]; read: number }> {
	const asked = handed.slice(from, from + LISTED_PAGE);
	const found = await Promise.all(asked.map((one) => keptPlays(one)));
	const items = found.filter(
		(one): one is Plays => one !== null && playsAs(kind, one.file.media_type)
	);
	return { items, read: asked.length };
}

export function listAfter(handed: readonly Handed[], now: Plays | null): Handed[] {
	const at = now === null ? -1 : handed.findIndex((one) => isHanded(one, now));
	return [...handed.slice(at + 1), ...handed.slice(0, at + 1)];
}

export function shuffled<T>(handed: readonly T[]): T[] {
	const out = [...handed];
	for (let at = out.length - 1; at > 0; at -= 1) {
		const other = Math.floor(Math.random() * (at + 1));
		[out[at], out[other]] = [out[other], out[at]];
	}
	return out;
}
