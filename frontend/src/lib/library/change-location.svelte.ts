/* LIVE: nothing moves it (a running check is asked again on a timer, and the dialog reads the last change each time it opens) */
/* Change location: the library folders under an old place, the check of the new one, and the
 * change. The shapes follow the server's `LocationPlanView`, `LocationCheckView`,
 * `LocationChanged` and `LastLocationChange`. */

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

/** How often a running check is asked about. */
export const POLL_MS = 700;

export class ChangeLocation {
	oldStart = $state('');
	newStart = $state('');
	planned = $state<PlannedFolder[] | null>(null);
	/** The folders that will change, by root id. */
	chosen = $state<string[]>([]);
	check = $state<LocationCheck | null>(null);
	goOn = $state(false);
	busy = $state(false);
	refusal = $state<string | null>(null);
	last = $state<LastChange | null>(null);
	private timer: ReturnType<typeof setTimeout> | null = null;

	/** Whether the chosen folders may change now: checked, none refused, missing files agreed. */
	ready = $derived.by(() => {
		const check = this.check;
		if (!check || check.state !== 'done') return false;
		const chosen = check.folders.filter((one) => this.chosen.includes(one.root_id));
		if (chosen.length === 0 || chosen.some((one) => one.verdict === 'refused')) return false;
		return this.goOn || !chosen.some((one) => one.verdict === 'some_missing');
	});

	/** Whether any chosen folder has files missing at the new place. */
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

	/** The library folders under the old place, each with where it would be. */
	async plan(preselect?: string[]): Promise<void> {
		this.stop();
		this.check = null;
		this.goOn = false;
		await this.ask(async () => {
			const answer = await api.post<LocationPlan>(`${BASE}/plan`, {
				body: { old_start: this.oldStart, new_start: this.newStart }
			});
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
		await this.ask(async () => {
			this.check = await api.post<LocationCheck>(`${BASE}/check`, {
				body: { old_start: this.oldStart, new_start: this.newStart, root_ids: this.chosen }
			});
			this.follow();
		});
	}

	private follow(): void {
		if (!this.check || this.check.state !== 'running') {
			this.dropRefused();
			return;
		}
		const id = this.check.id;
		this.timer = setTimeout(async () => {
			try {
				this.check = await api.get<LocationCheck>(`${BASE}/check/${id}`);
			} catch (error) {
				this.refusal = refusalOf(error);
				return;
			}
			this.follow();
		}, POLL_MS);
	}

	/** A folder the check refused is left out, so the rest may still change. */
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
		try {
			await api.del(`${BASE}/check/${id}`);
			this.check = await api.get<LocationCheck>(`${BASE}/check/${id}`);
		} catch {
			this.check = null;
		}
	}

	/** Change the location of the chosen folders; the server's notes, or null when refused. */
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

	/** Undo the last change: the same folders, from where they are now back to where they were. */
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
	}

	private async ask(send: () => Promise<void>): Promise<void> {
		this.busy = true;
		this.refusal = null;
		try {
			await send();
		} catch (error) {
			this.refusal = refusalOf(error);
		} finally {
			this.busy = false;
		}
	}
}

function refusalOf(error: unknown): string {
	if (error instanceof ApiError) return error.detail ?? error.message;
	return UNREACHABLE;
}

/** Where a library folder's start is: the folder it sits in when others share it, else itself. */
export function startOf(path: string, others: string[]): string {
	const cut = Math.max(path.lastIndexOf('\\'), path.lastIndexOf('/'));
	if (cut <= 0) return path;
	const parent = path.slice(0, cut);
	const shared = others.some((other) => other !== path && other.startsWith(parent + path[cut]));
	return shared ? parent : path;
}
