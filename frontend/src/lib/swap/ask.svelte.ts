// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A guest's Ask for a swap, asked once before it is sent, for the whole app: every menu that
 * offers the act (a file's, a person's, a Site's, a tag's, a folder's, a Collection's, a Photo
 * Set's, a song's) opens this one question, drawn once by `AskForSwap` in the layout.
 */

import { goto } from '$app/navigation';
import { ApiError } from '$lib/api/client';
import type { Verb } from '$lib/components/common/verbs';
import { counted } from '$lib/entity/entity-counts';
import { toasts } from '$lib/shell/toasts.svelte';
import {
	askForSwap,
	askVerb,
	REQUEST_WORDS,
	REQUESTS_HREF,
	type AskedThing,
	type ThingKind
} from './requests';

/** One thing to ask for, with the name the question says. */
export type NamedThing = AskedThing & { name: string };

interface Asking {
	files: string[];
	/** Each file's name, in the same order; null where there is none to show here. */
	names: readonly (string | null)[];
	things: NamedThing[];
	/** After the request is sent: a wall lets its picks go. */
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

	/** Things of one kind: a menu acts on one kind at a time. */
	things(things: NamedThing[], done?: () => void): void {
		if (things.length === 0) return;
		this.asking = { files: [], names: [], things, done };
		this.open = true;
	}

	get title(): string {
		const { files, names, things } = this.asking;
		if (things.length === 0) return REQUEST_WORDS.askTitle(files.length, names[0]);
		return REQUEST_WORDS.askThingsTitle(
			things[0].kind,
			things.map((thing) => thing.name)
		);
	}

	get consequence(): string {
		const { things } = this.asking;
		if (things.length === 0) return REQUEST_WORDS.askWhat;
		return REQUEST_WORDS.askThingsWhat(things[0].kind, things.length);
	}

	async send(): Promise<void> {
		const { files, things, done } = this.asking;
		try {
			const sent = await askForSwap(
				files,
				things.map(({ kind, id }) => ({ kind, id }))
			);
			done?.();
			const waiting = sent.already_waiting ?? 0;
			toasts.show(
				waiting > 0 ? REQUEST_WORDS.sentBut(counted(waiting), waiting) : REQUEST_WORDS.sent,
				{
					action: { label: REQUEST_WORDS.show, run: () => void goto(REQUESTS_HREF) }
				}
			);
		} catch (error) {
			const words = error instanceof ApiError ? (error.detail ?? error.message) : null;
			toasts.show(words ?? REQUEST_WORDS.notSent, { tone: 'error' });
		}
	}
}

export const swapAsk = new SwapAsk();

/** Ask for a swap on a thing's own page or menu: a guest's row, and no row for an admin, who
 * starts a swap, or where the thing is not known yet. */
export function askForThing(
	isAdmin: boolean,
	kind: ThingKind,
	thing: { id: string; name: string } | null | undefined
): Verb[] {
	if (isAdmin || !thing) return [];
	const { id, name } = thing;
	return [askVerb(() => swapAsk.things([{ kind, id, name }]))];
}
