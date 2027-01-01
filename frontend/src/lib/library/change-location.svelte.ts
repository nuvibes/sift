/* LIVE: nothing moves it (a running check is asked again on a timer, and the dialog reads the last change each time it opens) */

import { api, ApiError, request } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { UNREACHABLE } from '$lib/shell/unreachable';

type PlannedFolder = components['schemas']['PlannedFolderView'];
type LocationPlan = components['schemas']['LocationPlanView'];
export type FolderCheck = components['schemas']['FolderCheckView'];
export type LocationCheck = components['schemas']['LocationCheckView'];
export type LocationChanged = components['schemas']['LocationChanged'];
type LastChange = components['schemas']['LastLocationChange'];

const BASE = '/library/roots/change-location';

export const POLL_MS = 700;

export class ChangeLocation {
	oldStart = $state('');
	newStart = $state('');
	planned = $state<PlannedFolder[] | null>(null);
	chosen = $state<string[]>([]);
	check = $state<LocationCheck | null>(null);
	goOn = $state(false);
	busy = $state(false);
	refusal = $state<string | null>(null);
	last = $state<LastChange | null>(null);
	private timer: ReturnType<typeof setTimeout> | null = null;
	private generation = 0;

	ready = $derived.by(() => {
		const check = this.check;
		if (!check || check.state !== 'done') return false;
		const chosen = check.folders.filter((one) => this.chosen.includes(one.root_id));
		if (chosen.length === 0 || chosen.some((one) => one.verdict === 'refused')) return false;
		return this.goOn || !chosen.some((one) => one.verdict === 'some_missing');
	});

	someMissing = $derived(
		(this.check?.folders ?? []).some(
			(one) => this.chosen.includes(one.root_id) && one.verdict === 'some_missing'
		)
	);

	async loadLast(): Promise<void> {
		try {
			this.last = await api.get<LastChange | null>(`${BASE}/last`);
		} catch {
			this.last = null;
		}
	}

	async plan(preselect?: string[]): Promise<void> {
		this.stop();
		this.check = null;
		this.goOn = false;
		await this.ask(async (current) => {
			const answer = await api.post<LocationPlan>(`${BASE}/plan`, {
				body: { old_start: this.oldStart, new_start: this.newStart }
			});
			if (!current()) return;
			this.planned = answer.folders;
			const ids = answer.folders.map((one) => one.root_id);
			this.chosen = preselect ? ids.filter((id) => preselect.includes(id)) : ids;
		});
	}

	toggle(rootId: string, on: boolean): void {
		this.chosen = on
			? [...this.chosen.filter((id) => id !== rootId), rootId]
			: this.chosen.filter((id) => id !== rootId);
	}

	async startCheck(): Promise<void> {
		await this.ask(async (current) => {
			const started = await api.post<LocationCheck>(`${BASE}/check`, {
				body: { old_start: this.oldStart, new_start: this.newStart, root_ids: this.chosen }
			});
			if (!current()) return;
			this.check = started;
			this.follow();
		});
	}

	private follow(): void {
		if (!this.check || this.check.state !== 'running') {
			this.dropRefused();
			return;
		}
		const id = this.check.id;
		const current = this.sitting();
		this.timer = setTimeout(async () => {
			try {
				const answer = await api.get<LocationCheck>(`${BASE}/check/${id}`);
				if (!current()) return;
				this.check = answer;
			} catch (error) {
				if (!current()) return;
				this.refusal = refusalOf(error);
				return;
			}
			this.follow();
		}, POLL_MS);
	}

	private dropRefused(): void {
		const refused = (this.check?.folders ?? [])
			.filter((one) => one.verdict === 'refused')
			.map((one) => one.root_id);
		this.chosen = this.chosen.filter((id) => !refused.includes(id));
	}

	async cancelCheck(): Promise<void> {
		const id = this.check?.id;
		this.stop();
		if (!id) return;
		const current = this.sitting();
		let left: LocationCheck | null = null;
		try {
			await api.del(`${BASE}/check/${id}`);
			left = await api.get<LocationCheck>(`${BASE}/check/${id}`);
		} catch {}
		if (current()) this.check = left;
	}

	async change(): Promise<LocationChanged | null> {
		const check = this.check;
		if (!check) return null;
		let changed: LocationChanged | null = null;
		await this.ask(async () => {
			changed = await request<LocationChanged>('POST', BASE, {
				body: { check_id: check.id, root_ids: this.chosen, go_on: this.goOn }
			});
		});
		return changed;
	}

	async undo(): Promise<void> {
		const last = this.last;
		if (!last) return;
		this.oldStart = last.to_start;
		this.newStart = last.from_start;
		await this.plan(last.root_ids);
	}

	stop(): void {
		if (this.timer !== null) clearTimeout(this.timer);
		this.timer = null;
		this.generation += 1;
		this.busy = false;
	}

	private sitting(): () => boolean {
		const mine = this.generation;
		return () => mine === this.generation;
	}

	private async ask(send: (current: () => boolean) => Promise<void>): Promise<void> {
		const current = this.sitting();
		this.busy = true;
		this.refusal = null;
		try {
			await send(current);
		} catch (error) {
			if (current()) this.refusal = refusalOf(error);
		} finally {
			if (current()) this.busy = false;
		}
	}
}

function refusalOf(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return UNREACHABLE;
}

export function oneFolder(root: { id: string; path: string }): { from: string; picked: string[] } {
	return { from: root.path, picked: [root.id] };
}

export function startsOf(path: string): string[] {
	const share = /^(\\\\[^\\]+\\[^\\]+)/.exec(path)?.[1];
	const drive = /^([A-Za-z]:\\)/.exec(path)?.[1];
	const bottom = share ?? drive ?? (path.startsWith('/') ? '/' : '');
	const separator = path.includes('\\') ? '\\' : '/';
	const starts: string[] = [];
	let place = path.length > bottom.length ? path.replace(/[\\/]+$/, '') : path;
	while (place.length > bottom.length) {
		starts.push(place);
		const cut = place.lastIndexOf(separator);
		place = cut < bottom.length ? bottom : place.slice(0, cut);
	}
	if (bottom) starts.push(bottom);
	return starts;
}
