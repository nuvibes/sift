// SPDX-License-Identifier: AGPL-3.0-or-later

import { goto } from '$app/navigation';
import { ApiError } from '$lib/api/client';
import type { Verb } from '$lib/components/common/verbs';
import { toasts } from '$lib/shell/toasts.svelte';
import {
	askForSwap,
	askVerb,
	REQUEST_WORDS,
	sentToast,
	type AskedThing,
	type ThingKind
} from './requests';
import type { SwapPick } from './mode.svelte';
import { requestHref } from './swaps-page';

export type NamedThing = AskedThing & { name: string };

interface Asking {
	files: string[];
	names: readonly (string | null)[];
	things: NamedThing[];
	done?: () => void;
}

class SwapAsk {
	open = $state(false);
	asking = $state<Asking>({ files: [], names: [], things: [] });

	files(ids: string[], nameOf: (id: string) => string | null, done?: () => void): void {
		if (ids.length === 0) return;
		this.asking = { files: ids, names: ids.map(nameOf), things: [], done };
		this.open = true;
	}

	things(things: NamedThing[], done?: () => void): void {
		if (things.length === 0) return;
		this.asking = { files: [], names: [], things, done };
		this.open = true;
	}

	picks(picks: readonly SwapPick[], done?: () => void): void {
		if (picks.length === 0) return;
		const files = picks.filter((one) => one.kind === 'asset');
		const things = picks.filter((one): one is SwapPick & NamedThing => one.kind !== 'asset');
		const named = things.length > 0 && files.length > 0 ? picks : files;
		this.asking = {
			files: files.map((one) => one.id),
			names: named.map((one) => one.name),
			things,
			done
		};
		this.open = true;
	}

	get #mixed(): boolean {
		const { files, things } = this.asking;
		return things.some((one) => files.length > 0 || one.kind !== things[0].kind);
	}

	get title(): string {
		const { files, names, things } = this.asking;
		if (this.#mixed) return REQUEST_WORDS.askPicksTitle(files.length + things.length);
		if (things.length === 0) return REQUEST_WORDS.askTitle(files.length, names[0]);
		return REQUEST_WORDS.askThingsTitle(
			things[0].kind,
			things.map((thing) => thing.name)
		);
	}

	get consequence(): string {
		const { files, names, things } = this.asking;
		if (this.#mixed) return REQUEST_WORDS.askPicksWhat;
		if (things.length === 0) return REQUEST_WORDS.askWhat(files.length, names[0]);
		return REQUEST_WORDS.askThingsWhat(
			things[0].kind,
			things.map((thing) => thing.name)
		);
	}

	async send(): Promise<void> {
		const { files, things, done } = this.asking;
		try {
			const sent = await askForSwap(
				files,
				things.map(({ kind, id }) => ({ kind, id }))
			);
			done?.();
			toasts.show(sentToast(sent), {
				action: { label: REQUEST_WORDS.show, run: () => void goto(requestHref(sent.id)) }
			});
		} catch (error) {
			const words = error instanceof ApiError ? (error.detail ?? error.message) : null;
			toasts.show(words ?? REQUEST_WORDS.notSent, { tone: 'error', failure: error });
		}
	}
}

export const swapAsk = new SwapAsk();

export function askForThing(
	isAdmin: boolean,
	kind: ThingKind,
	thing: { id: string; name: string } | null | undefined
): Verb[] {
	if (isAdmin || !thing) return [];
	const { id, name } = thing;
	return [askVerb(() => swapAsk.things([{ kind, id, name }]))];
}
