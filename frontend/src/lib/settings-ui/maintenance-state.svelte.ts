import { api, ApiError, type ApiPath } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import * as facts from '$lib/library/facts';
import type { components } from '$lib/api/schema';
import { taskList } from '$lib/jobs/tasks.svelte';
import { vault } from '$lib/shell/vault.svelte';
import { asked, type PageAsk } from '$lib/grid/anchor';
import type { CardPaging } from '$lib/grid/cards.svelte';

const DUPLICATES_TASK = 'duplicates';

export const UNCOMPARED = 'fingerprints';

export type Copy = components['schemas']['CopyView'];

export type Redundancy = components['schemas']['RedundancyView'];

export type Group = components['schemas']['GroupView'];

export type GroupFile = components['schemas']['FileView'];

export type Choice = components['schemas']['ChoiceView'];

type KeepStrategy = 'larger' | 'smaller' | 'higher_res' | 'newer' | 'older';

function refusal(error: unknown): string {
	return error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
}

export interface QueueSummary {
	total: number;
	offset: number;
	needsYou: number;
	matching: number;
	pendingTotal: number;
	concealed: number;
	awaitingFingerprint: number;
	awaitingOne: { id: string; name: string } | null;
	cannotFingerprint: number;
	level: string;
	maxDurationGapMs: number | null;
	rule: KeepStrategy;
	rules: Choice[];
	levels: Choice[];
	maxDurationGapLimit: number;
	maxDurationGapWord: string | null;
}

const NOTHING_KNOWN: QueueSummary = {
	total: 0,
	offset: 0,
	needsYou: 0,
	matching: 0,
	pendingTotal: 0,
	concealed: 0,
	awaitingFingerprint: 0,
	awaitingOne: null,
	cannotFingerprint: 0,
	level: 'medium',
	maxDurationGapMs: null,
	rule: 'higher_res',
	rules: [],
	levels: [],
	maxDurationGapLimit: 3600,
	maxDurationGapWord: null
};

export interface Marked {
	group: Group;
	keep: string | null;
}

export interface Outcome {
	settled: number;
	removed: number;
	copies: number;
	refused: number;
	refusedFiles: string[];
	keptMissing: string[];
	unknown: number;
	decision: string | null;
	problem?: string;
}

const NOTHING_DONE: Outcome = {
	settled: 0,
	removed: 0,
	copies: 0,
	refused: 0,
	refusedFiles: [],
	keptMissing: [],
	unknown: 0,
	decision: null
};

export function keyOf(group: Group): string {
	return `${group.method}:${group.files[0]?.id ?? ''}`;
}

function markOf(group: Group, fileId: string): string {
	return `${group.method}:${fileId}`;
}

export function fetchGroup(method: string, first: string): Promise<Group> {
	return api.get<Group>(`/dedup/groups/${encodeURIComponent(method)}/${encodeURIComponent(first)}`);
}

export class Maintenance {
	groups = $state<Group[]>([]);
	chosen = $state<string[]>([]);
	redundancies = $state<Redundancy[]>([]);
	keptCopy = $state<Record<string, string>>({});
	totalReclaimable = $state(0);
	totalRedundant = $state(0);
	concealed = $state(0);
	reclaimOffset = $state(0);
	carry = $state<{ groups: number; files: number }>({ groups: 0, files: 0 });
	summary = $state<QueueSummary>({ ...NOTHING_KNOWN });
	get uncompared(): { id: string; name: string } | null {
		return this.#uncompared?.readAt === vault.generation ? this.#uncompared : null;
	}
	#uncompared = $state.raw<{ id: string; name: string; readAt: number } | null>(null);
	loaded = $state(false);
	loading = $state(false);
	problem = $state<string | null>(null);
	failure = $state<unknown>(null);
	busy = $state(false);

	get rereadProblem(): string | null {
		return this.loaded ? this.problem : null;
	}

	async fillGroups(paging: CardPaging, needsYou: boolean): Promise<boolean> {
		return await this.#filling(async () => {
			const page = await paging.fill(
				needsYou ? 'needs-you' : 'every',
				() => this.groups,
				(query) => this.#asking(() => this.#askGroups(query, needsYou)),
				(queue) => ({ rows: queue.groups, total: queue.total ?? 0, offset: queue.offset ?? 0 })
			);
			if (page === null) return false;
			if (page.answer) {
				this.#takeGroups(page.answer);
				void this.#nameUncompared();
			}
			paging.land(page.offset);
			return true;
		});
	}

	async fillReclaim(paging: CardPaging): Promise<boolean> {
		return await this.#filling(async () => {
			const page = await paging.fill(
				'copies',
				() => this.redundancies,
				(query) => this.#asking(() => this.#askReclaim(query)),
				(reclaim) => ({
					rows: reclaim.assets,
					total: reclaim.total ?? 0,
					offset: reclaim.offset ?? 0
				})
			);
			if (page === null) return false;
			if (page.answer) this.#takeReclaim(page.answer);
			paging.land(page.offset);
			return true;
		});
	}

	async #asking<T>(ask: () => Promise<T>): Promise<T> {
		this.loading = true;
		return await ask();
	}

	async #filling(work: () => Promise<boolean>): Promise<boolean> {
		this.problem = null;
		try {
			if (!(await work())) return false;
			this.loaded = true;
			this.loading = false;
			return true;
		} catch (error) {
			[this.problem, this.failure] = [refusal(error), error];
			this.loading = false;
			return false;
		}
	}

	async #askGroups(query: PageAsk, needsYou: boolean): Promise<components['schemas']['GroupList']> {
		return await api.get<components['schemas']['GroupList']>('/dedup/groups', {
			query: { ...asked(query), needs_you: String(needsYou) }
		});
	}

	async #nameUncompared(): Promise<void> {
		this.#uncompared = null;
		const { summary } = this;
		const readAt = vault.generation;
		if (summary.cannotFingerprint !== 1) return;
		try {
			const { items } = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
				query: { left_out: UNCOMPARED, limit: 1 }
			});
			const [one] = items;
			if (this.summary !== summary || !one?.original_filename) return;
			this.#uncompared = { id: one.id, name: one.original_filename, readAt };
		} catch {}
	}

	#takeGroups(queue: components['schemas']['GroupList']): void {
		this.groups = queue.groups;
		this.summary = {
			total: queue.total ?? 0,
			offset: queue.offset ?? 0,
			needsYou: queue.needs_you ?? 0,
			matching: queue.matching ?? 0,
			pendingTotal: queue.pending_total ?? 0,
			concealed: queue.concealed ?? 0,
			awaitingFingerprint: queue.awaiting_fingerprint ?? 0,
			awaitingOne: queue.awaiting_one ?? null,
			cannotFingerprint: queue.cannot_fingerprint ?? 0,
			level: queue.level ?? NOTHING_KNOWN.level,
			maxDurationGapMs: queue.max_duration_gap_ms ?? null,
			rule: (queue.rule ?? NOTHING_KNOWN.rule) as KeepStrategy,
			rules: queue.rules ?? [],
			levels: queue.levels ?? [],
			maxDurationGapLimit: queue.max_duration_gap_limit ?? NOTHING_KNOWN.maxDurationGapLimit,
			maxDurationGapWord: queue.max_duration_gap_word ?? null
		};
	}

	async #askReclaim(query: PageAsk): Promise<components['schemas']['ReclaimView']> {
		return await api.get<components['schemas']['ReclaimView']>('/reclaim', {
			query: asked(query)
		});
	}

	#takeReclaim(reclaim: components['schemas']['ReclaimView']): void {
		this.redundancies = reclaim.assets;
		this.keptCopy = {};
		this.reclaimOffset = reclaim.offset ?? 0;
		this.totalRedundant = reclaim.total ?? 0;
		this.totalReclaimable = reclaim.total_reclaimable_bytes;
		this.concealed = reclaim.concealed ?? 0;
	}

	async scanNow(): Promise<string | undefined> {
		this.busy = true;
		try {
			await taskList.run(DUPLICATES_TASK, 'now');
			return undefined;
		} catch (error) {
			return refusal(error);
		} finally {
			this.busy = false;
		}
	}

	keeperOf(group: Group): string | null {
		const mine = group.files.filter((one) => this.chosen.includes(markOf(group, one.id)));
		if (mine.length > 0) return mine.length === 1 ? mine[0].id : null;
		return group.keeper ?? null;
	}

	choose(group: Group, fileId: string): void {
		const others = group.files.map((one) => markOf(group, one.id));
		this.chosen = [...this.chosen.filter((one) => !others.includes(one)), markOf(group, fileId)];
	}

	copyKeeperOf(asset: Redundancy): string | null {
		const mine = this.keptCopy[asset.asset_id];
		if (mine && asset.copies.some((one) => one.location_id === mine)) return mine;
		let kept: Copy | null = null;
		for (const copy of asset.copies) {
			if (!kept || (copy.size_bytes ?? 0) > (kept.size_bytes ?? 0)) kept = copy;
		}
		return kept?.location_id ?? null;
	}

	chooseCopy(asset: Redundancy, locationId: string): void {
		this.keptCopy = { ...this.keptCopy, [asset.asset_id]: locationId };
	}

	markedIn(group: Group): Marked {
		return { group, keep: this.keeperOf(group) };
	}

	get marked(): Marked[] {
		return this.groups
			.filter((one) => !one.too_big)
			.map((one) => this.markedIn(one))
			.filter((one) => one.keep !== null);
	}

	goingFrom(marked: Marked[]): GroupFile[] {
		return marked.flatMap(({ group, keep }) => group.files.filter((one) => one.id !== keep));
	}

	async confirmMarked(marked: Marked[]): Promise<Outcome> {
		return this.#pressing('/dedup/groups/confirm', marked);
	}

	async missingFrom(group: Group): Promise<string[] | null> {
		this.busy = true;
		try {
			const [method, first] = [group.method, group.files[0].id].map(encodeURIComponent);
			const answer = await api.get<components['schemas']['GroupMissing']>(
				`/dedup/groups/${method}/${first}/missing`
			);
			return answer.missing ?? [];
		} catch {
			return null;
		} finally {
			this.busy = false;
		}
	}

	async dismissGroup(group: Group): Promise<Outcome> {
		return this.#pressing('/dedup/groups/dismiss', [this.markedIn(group)]);
	}

	async #pressing(where: ApiPath, marked: Marked[]): Promise<Outcome> {
		if (marked.length === 0) return NOTHING_DONE;
		this.busy = true;
		try {
			const answer = await api.post<components['schemas']['GroupSettleResult']>(where, {
				body: {
					groups: marked.map(({ group, keep }) => ({
						ids: group.files.map((one) => one.id),
						keep
					}))
				}
			});
			return {
				settled: answer.settled ?? 0,
				removed: answer.removed ?? 0,
				copies: answer.copies ?? 0,
				refused: answer.refused ?? 0,
				refusedFiles: answer.refused_files ?? [],
				keptMissing: answer.kept_missing ?? [],
				unknown: answer.unknown ?? 0,
				decision: answer.decision_ids?.[0] ?? null
			};
		} catch (error) {
			return { ...NOTHING_DONE, problem: refusal(error) };
		} finally {
			this.busy = false;
		}
	}

	async loadCarry(): Promise<void> {
		try {
			const totals = await api.get<components['schemas']['CarryTotals']>('/dedup/carry');
			this.carry = { groups: totals.groups, files: totals.files };
		} catch (error) {
			[this.problem, this.failure] = [refusal(error), error];
		}
	}

	async carryEverywhere(): Promise<{ files: number } | string> {
		this.busy = true;
		try {
			const done = await api.post<components['schemas']['CarryResult']>('/dedup/carry/all');
			await this.loadCarry();
			return { files: done.files };
		} catch (error) {
			return refusal(error) ?? "Sift couldn't copy details to those copies. Try again.";
		} finally {
			this.busy = false;
		}
	}

	async releaseMany(
		releases: { asset_id: string; location_id: string }[]
	): Promise<components['schemas']['Released'] | string> {
		if (releases.length === 0) return { released: 0, refused: 0, refused_copies: [] };
		this.busy = true;
		try {
			const done = await api.post<components['schemas']['Released']>('/reclaim/release-many', {
				body: { releases }
			});
			return done;
		} catch (error) {
			return refusal(error) ?? "Sift couldn't delete those copies.";
		} finally {
			this.busy = false;
		}
	}

	async release(assetId: string, locationId: string): Promise<string | undefined> {
		this.busy = true;
		try {
			await api.post(`/reclaim/${assetId}/release`, { body: { location_id: locationId } });
			return undefined;
		} catch (error) {
			return refusal(error);
		} finally {
			this.busy = false;
		}
	}
}

export function formatBytes(bytes: number | null | undefined): string {
	return facts.size(bytes) ?? 'unknown';
}

export function formatDuration(ms: number | null): string {
	return facts.length(ms) ?? '';
}

export function formatDimensions(
	width: number | null | undefined,
	height: number | null | undefined
): string {
	return facts.dimensions(width, height) ?? '';
}

export function describeCloseness(candidate: { method: string; distance: number }): string {
	return HOW_ALIKE[rungOf(candidate)];
}

const HOW_ALIKE = ['Looks the same', 'Almost identical', 'Very similar', 'Similar'] as const;

const TURNS_OVER = [0, 2, 4] as const;

function rungOf({ distance }: { method: string; distance: number }): number {
	for (const [rung, edge] of TURNS_OVER.entries()) {
		if (distance <= edge) return rung;
	}
	return HOW_ALIKE.length - 1;
}
