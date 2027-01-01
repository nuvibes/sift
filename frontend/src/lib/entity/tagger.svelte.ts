import { api, ApiError } from '$lib/api/client';
import type { FoundRecord } from '$lib/settings-ui/stash-boxes.svelte';
import type { components } from '$lib/api/schema';
import { asked, type PageAsk } from '$lib/grid/anchor';

export type Missing = components['schemas']['MissingRef'];

export type Grade = 'certain' | 'likely' | 'unsure';

export type Answer = 'mine' | 'theirs' | 'both';

export type FieldChange = components['schemas']['FieldChange'];

export type Settled = components['schemas']['SettleField'];

export type Match = components['schemas']['MatchView'];

type MatchPage = components['schemas']['MatchList'];

export type Applied = components['schemas']['Applied'];

export const PAGE = 24;

function said(error: unknown): string {
	return error instanceof ApiError && error.detail
		? error.detail
		: "Sift couldn't save the match. Try again.";
}

export async function waitingFor(assetId: string, limit = PAGE): Promise<MatchPage> {
	return await api.get<MatchPage>('/stash-boxes/matches', { query: { limit, asset: assetId } });
}

export async function answeredFor(assetId: string, limit = PAGE): Promise<MatchPage> {
	return await api.get<MatchPage>('/stash-boxes/matches', {
		query: { limit, asset: assetId, state: 'answered' }
	});
}

export type MatchState = 'waiting' | 'answered';

export async function waiting(query: PageAsk, state: MatchState = 'waiting'): Promise<MatchPage> {
	return await api.get<MatchPage>('/stash-boxes/matches', {
		query: { ...asked(query), state }
	});
}

export async function apply(
	matches: Match[],
	create: Missing[],
	settle: Settled[] = []
): Promise<Applied> {
	return await api.post<Applied>('/stash-boxes/matches/apply', {
		body: { matches: matches.map(one), create, settle }
	});
}

export function toSettle(
	matches: Match[],
	answers: Record<string, Record<string, Answer>>
): Settled[] {
	const out: Settled[] = [];
	for (const match of matches) {
		const mine = answers[matchKey(match)] ?? {};
		for (const [key, take] of Object.entries(mine)) {
			if (take === 'mine') continue;
			out.push({ asset_id: match.asset_id, box_id: match.box_id, key, take });
		}
	}
	return out;
}

export function matchKey(match: Match): string {
	return `${match.asset_id}:${match.box_id}`;
}

export async function refuse(matches: Match[]): Promise<Applied> {
	return await api.post<Applied>('/stash-boxes/matches/refuse', {
		body: { matches: matches.map(one), create: [] }
	});
}

function one(match: Match): { asset_id: string; box_id: string } {
	return { asset_id: match.asset_id, box_id: match.box_id };
}

export function problemFrom(error: unknown): string {
	return said(error);
}

export function rowKey(one: Missing): string {
	return `${one.kind}:${one.name}`;
}

export function wouldCreate(matches: Match[]): Missing[] {
	const seen = new Map<string, Missing>();
	for (const match of matches) {
		for (const one of match.creates) if (!seen.has(rowKey(one))) seen.set(rowKey(one), one);
	}
	return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}

export function wouldWrite(matches: Match[], making: readonly Missing[]): number {
	const ticked = new Set(making.map(rowKey));
	return matches.reduce(
		(total, match) =>
			total +
			match.changes.filter(
				(one) =>
					one.outcome === 'write' &&
					(one.stands !== false || (one.needs ?? []).some((need) => ticked.has(rowKey(need))))
			).length,
		0
	);
}
