// SPDX-License-Identifier: AGPL-3.0-or-later

import { counted } from '$lib/entity/entity-counts';
import { allNamed, thing, type ToastWords } from '$lib/components/common/toast-pieces';
import type { components } from '$lib/api/schema';
import type { Chosen } from '$lib/components/swap/swap';

export type SwapKind = Exclude<Chosen['kind'], 'filter'>;

export type SwapPick = Omit<components['schemas']['Chosen'], 'kind' | 'name'> & {
	kind: SwapKind;
	name: string;
};

export const MOST_PICKS = 1000;

const keyOf = (kind: SwapKind, id: string) => `${kind}:${id}`;

const MOST_OPENED = 20;

export function swapIsFull(left: readonly SwapPick[]): ToastWords {
	const named = left.map((one) => thing(one.kind, one.id, one.name || 'a file'));
	return [
		`You can offer up to ${counted(MOST_PICKS)} things in a Swap, so `,
		...allNamed(named, MOST_OPENED),
		left.length === 1 ? " wasn't added." : " weren't added."
	];
}

export const KEPT_AS = 'sift.swap-mode';

const KINDS: ReadonlySet<string> = new Set<SwapKind>([
	'asset',
	'person',
	'site',
	'tag',
	'collection',
	'photo_set',
	'song',
	'folder'
]);

interface Kept {
	user: string;
	picks: SwapPick[];
}

function keptFor(user: string): SwapPick[] | null {
	let raw: string | null;
	try {
		raw = sessionStorage.getItem(KEPT_AS);
	} catch {
		return null;
	}
	if (!raw) return null;
	try {
		const kept = JSON.parse(raw) as Partial<Kept>;
		if (kept?.user !== user || !Array.isArray(kept.picks)) return null;
		return kept.picks
			.filter(
				(one): one is SwapPick =>
					typeof one === 'object' &&
					one !== null &&
					KINDS.has(one.kind) &&
					typeof one.id === 'string' &&
					typeof one.name === 'string'
			)
			.map((one) => ({ kind: one.kind, id: one.id, name: one.name }))
			.slice(0, MOST_PICKS);
	} catch {
		return null;
	}
}

function keep(kept: Kept | null): void {
	try {
		if (kept === null) sessionStorage.removeItem(KEPT_AS);
		else sessionStorage.setItem(KEPT_AS, JSON.stringify(kept));
	} catch {}
}

class SwapMode {
	on = $state(false);
	picks = $state<SwapPick[]>([]);
	reviewing = $state(false);

	#keys = $derived(new Set(this.picks.map((one) => keyOf(one.kind, one.id))));
	#user: string | null = null;
	#guest: string | null = null;

	adopt(user: string | null, admin: boolean): void {
		const who = user && admin ? user : null;
		const guest = admin ? null : user;
		if (who === this.#user && guest === this.#guest) return;
		this.#user = who;
		this.#guest = guest;
		const kept = who === null ? null : keptFor(who);
		if (kept === null) {
			this.leave();
			return;
		}
		this.on = true;
		this.picks = kept;
	}

	enter(): void {
		this.on = true;
		this.#keep();
	}

	review(): void {
		this.enter();
		this.reviewing = true;
	}

	leave(): void {
		this.on = false;
		this.reviewing = false;
		this.picks = [];
		keep(null);
	}

	has(kind: SwapKind, id: string): boolean {
		return this.#keys.has(keyOf(kind, id));
	}

	toggle(pick: SwapPick): boolean {
		if (this.has(pick.kind, pick.id)) {
			this.drop(pick.kind, pick.id);
			return true;
		}
		if (this.picks.length >= MOST_PICKS) return false;
		this.picks = [...this.picks, pick];
		this.#keep();
		return true;
	}

	drop(kind: SwapKind, id: string): void {
		this.picks = this.picks.filter((one) => !(one.kind === kind && one.id === id));
		this.#keep();
	}

	takeMany(picks: readonly SwapPick[]): SwapPick[] {
		const fresh = picks.filter((one) => !this.has(one.kind, one.id));
		const room = Math.max(0, MOST_PICKS - this.picks.length);
		if (fresh.length > 0 && room > 0) {
			this.picks = [...this.picks, ...fresh.slice(0, room)];
			this.#keep();
		}
		return fresh.slice(room);
	}

	dropMany(picks: readonly Pick<SwapPick, 'kind' | 'id'>[]): void {
		if (picks.length === 0) return;
		const going = new Set(picks.map((one) => keyOf(one.kind, one.id)));
		this.picks = this.picks.filter((one) => !going.has(keyOf(one.kind, one.id)));
		this.#keep();
	}

	#keep(): void {
		if (this.#user === null || !this.on) return;
		keep({ user: this.#user, picks: this.picks.map(({ kind, id, name }) => ({ kind, id, name })) });
	}

	chosen(): Chosen[] {
		return this.picks.map((one) => ({ kind: one.kind, id: one.id }));
	}
}

export const swapMode = new SwapMode();
