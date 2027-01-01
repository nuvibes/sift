import { historyOfAsset, undoAt, type UndoDoor, type UndoneLine } from '$lib/api/history';
import type { HistoryEvent } from '$lib/components/common/history';
import { OneRead } from '$lib/jobs/one-read';
import { HISTORY_SETTLE_MS } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

const HISTORY_PAGE = 50;
const HISTORY_MOST = 200;

const HISTORY_SPACING_MS = 1000;

export class FileHistory {
	events = $state<HistoryEvent[] | null>(null);
	total = $state<number | null>(null);
	failed = $state(false);
	failure = $state<unknown>(null);
	limit = $state(HISTORY_PAGE);
	widening = $state(false);
	undoing = $state<string | null>(null);
	private asked = '';

	readonly earlier = $derived(
		this.events !== null && this.total !== null ? Math.max(0, this.total - this.events.length) : 0
	);

	readonly mayGoFurther = $derived(this.earlier > 0);

	readonly nextEarlier = $derived(Math.min(this.earlier, HISTORY_PAGE));

	private settling: ReturnType<typeof setTimeout> | null = null;
	private lastRead = -Infinity;
	private owedSince: number | null = null;
	private current: () => string = () => '';
	private readonly once = new OneRead(async () => {
		this.lastRead = Date.now();
		await this.reread(this.current);
	});

	reset(): void {
		this.events = null;
		this.total = null;
		this.failed = false;
		this.asked = '';
		this.limit = HISTORY_PAGE;
	}

	async load(wanted: string, current: () => string): Promise<void> {
		if (this.asked === wanted) return;
		this.asked = wanted;
		this.failed = false;
		try {
			const what = await historyOfAsset(wanted, { limit: Math.min(this.limit, HISTORY_MOST) });
			if (wanted === current()) this.landed(what.items, what.total);
		} catch (error) {
			if (wanted === current()) {
				[this.failed, this.failure] = [true, error];
				this.asked = '';
			}
		}
	}

	async reread(current: () => string): Promise<void> {
		const wanted = current();
		if (this.events === null || this.asked !== wanted) return;
		try {
			const what = await historyOfAsset(wanted, { limit: Math.min(this.limit, HISTORY_MOST) });
			if (wanted === current() && this.asked === wanted) this.landed(what.items, what.total);
		} catch {}
	}

	private landed(items: HistoryEvent[], total: number): void {
		this.events = items;
		this.total = Math.max(total, items.length);
	}

	soon(current: () => string): void {
		this.current = current;
		const now = Date.now();
		this.owedSince ??= now;
		if (this.settling !== null) clearTimeout(this.settling);
		const due = Math.min(
			Math.max(now + HISTORY_SETTLE_MS, this.lastRead + HISTORY_SPACING_MS),
			this.owedSince + 2 * HISTORY_SPACING_MS
		);
		this.settling = setTimeout(() => {
			this.settling = null;
			this.owedSince = null;
			void this.once.ask();
		}, due - now);
	}

	stop(): void {
		if (this.settling !== null) clearTimeout(this.settling);
		this.settling = null;
		this.owedSince = null;
		this.once.forget();
	}

	async showEarlier(current: () => string): Promise<void> {
		const wanted = current();
		const held = this.events?.length ?? 0;
		this.widening = true;
		try {
			const what = await historyOfAsset(wanted, { offset: held, limit: HISTORY_PAGE });
			if (wanted !== current() || this.events === null || this.events.length !== held) return;
			this.landed([...what.items, ...this.events], what.total);
			this.limit = this.events.length;
		} catch {
		} finally {
			this.widening = false;
		}
	}

	async undo(door: UndoDoor, line: UndoneLine, reload: () => Promise<void>): Promise<void> {
		if (this.undoing) return;
		this.undoing = door.id;
		try {
			toasts.show(await undoAt(door, line));
			await reload();
		} catch (error) {
			toasts.show("Sift couldn't undo the change", { tone: 'error', failure: error });
		} finally {
			this.undoing = null;
		}
	}
}
