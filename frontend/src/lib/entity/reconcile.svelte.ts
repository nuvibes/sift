import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type Disagreement = components['schemas']['DisagreementView'];

export type Settled = components['schemas']['Settled'];

function said(error: unknown): string {
	return error instanceof ApiError && error.detail
		? error.detail
		: "Sift couldn't save your answer. Try again.";
}

export async function disagreements(signal?: AbortSignal): Promise<Disagreement[]> {
	const answer = await api.get<components['schemas']['DisagreementList']>(
		'/stash-boxes/disagreements',
		{ signal }
	);
	return answer.disagreements;
}

export async function disagreementsOf(subject: string, localId: string): Promise<Disagreement[]> {
	const answer = await api.get<components['schemas']['DisagreementList']>(
		`/stash-boxes/disagreements/${encodeURIComponent(subject)}/${encodeURIComponent(localId)}`
	);
	return answer.disagreements;
}

export function waitingText(waiting: number, boxes: readonly string[] = []): string {
	const who = boxes.length > 0 ? andList(boxes) : 'a stash-box';
	const verb = boxes.length > 1 ? 'disagree' : 'disagrees';
	return waiting === 1 ? `One field ${who} ${verb} with` : `${waiting} fields ${who} ${verb} with`;
}

export function boxesOf(rows: readonly Pick<Disagreement, 'box_name'>[]): string[] {
	return [...new Set(rows.map((row) => row.box_name).filter((name): name is string => !!name))];
}

function andList(names: readonly string[]): string {
	if (names.length <= 1) return names.join('');
	return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

export async function settle(one: Disagreement, takeTheirs: boolean): Promise<Settled> {
	return await api.post<Settled>('/stash-boxes/disagreements/settle', {
		body: {
			subject: one.subject,
			local_id: one.local_id,
			box_id: one.box_id,
			key: one.key,
			take_theirs: takeTheirs
		}
	});
}

export function pageOf(one: Disagreement): string {
	if (one.subject === 'asset') return `/asset/${one.local_id}`;
	if (one.subject === 'person') return `/people/${one.local_id}`;
	if (one.subject === 'site') return `/sites/${one.local_id}`;
	return `/tags/${one.local_id}`;
}

export function problemFrom(error: unknown): string {
	return said(error);
}
