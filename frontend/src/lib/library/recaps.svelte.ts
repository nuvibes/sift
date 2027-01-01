import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { libraryChanges, mine, WalkingPace } from '$lib/library/changes.svelte';
import { session } from '$lib/shell/session.svelte';

export type RecapHead = components['schemas']['RecapHead'];

export type Recap = components['schemas']['Recap'];

export type RecapCard = components['schemas']['RecapCard'];

type RecapList = components['schemas']['RecapList'];

class RecapShelf {
	#held = $state<{ who: string; list: RecapList } | null>(null);
	#asking: Promise<void> | null = null;

	readonly #mine = $derived(
		this.#held !== null && this.#held.who === (session.viewer?.id ?? '') ? this.#held.list : null
	);

	readonly loaded = $derived(this.#mine !== null);

	readonly recaps = $derived<readonly RecapHead[]>(this.#mine?.recaps ?? []);

	readonly announced = $derived<RecapHead | null>(this.#mine?.announced ?? null);

	load(): Promise<void> {
		this.#asking ??= this.#read().finally(() => (this.#asking = null));
		return this.#asking;
	}

	async #read(): Promise<void> {
		const who = session.viewer?.id ?? '';
		try {
			const list = await api.get<RecapList>('/insights/recaps');
			this.#held = { who, list };
		} catch {}
	}

	of(period: string): RecapHead | null {
		return this.recaps.find((head) => head.period === period) ?? null;
	}

	async dismiss(id: string): Promise<void> {
		this.#forget(id);
		try {
			await api.post<void>(`/insights/recaps/${encodeURIComponent(id)}/dismiss`);
		} catch {
			await this.load();
		}
	}

	opened(id: string): void {
		this.#forget(id);
	}

	#forget(id: string): void {
		const held = this.#held;
		if (held === null || held.list.announced?.id !== id) return;
		this.#held = { who: held.who, list: { ...held.list, announced: null } };
	}
}

export const recapShelf = new RecapShelf();

const shelfPace = new WalkingPace(() => (recapShelf.loaded ? recapShelf.load() : undefined));
libraryChanges.subscribe(shelfPace);

mine.subscribe(shelfPace);

export async function readRecap(id: string): Promise<Recap> {
	const recap = await api.get<Recap>(`/insights/recaps/${encodeURIComponent(id)}`);
	recapShelf.opened(recap.id);
	return recap;
}

export function periodKey(span: string, first: string): string | null {
	if (span === 'day') return `day:${first}`;
	if (span === 'month') return `month:${first.slice(0, 7)}`;
	if (span === 'year') return `year:${first.slice(0, 4)}`;
	if (span !== 'week') return null;
	const [year, month, day] = first.split('-').map(Number);
	const at = new Date(Date.UTC(year, month - 1, day));
	at.setUTCDate(at.getUTCDate() + 3 - ((at.getUTCDay() + 6) % 7));
	const isoYear = at.getUTCFullYear();
	const week = 1 + Math.floor((at.getTime() - Date.UTC(isoYear, 0, 1)) / 604_800_000);
	return `week:${isoYear}-W${String(week).padStart(2, '0')}`;
}
