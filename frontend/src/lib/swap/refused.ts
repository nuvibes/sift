// SPDX-License-Identifier: AGPL-3.0-or-later

import { setKeptLocal } from '$lib/entity/enrichment.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { thing, type ToastPiece, type ToastWords } from '$lib/components/common/toast-pieces';
import { keptFromSwaps, setKeptFromSwaps, type RefusalSubject } from '$lib/components/swap/swap';
import { leftOutPieces } from '$lib/components/swap/left-out';
import type { PickChoice } from '$lib/components/common/verbs';

export type RefusedMark = 'local' | 'swap';

export function refusedMark(row: {
	keep_local?: boolean | null;
	keep_from_swaps?: boolean | null;
}): RefusedMark | null {
	if (row.keep_local) return 'local';
	if (row.keep_from_swaps) return 'swap';
	return null;
}

const REFUSED_ICON = 'do_not_disturb_on';

function refusedReason(mark: RefusedMark): string {
	return mark === 'local' ? 'Not included because lookups are off' : "You can't add this to a Swap";
}

export function refusedChoice<T extends PickChoice>(
	choice: T,
	row: { keep_local?: boolean | null; keep_from_swaps?: boolean | null }
): T {
	const mark = refusedMark(row);
	return mark ? { ...choice, refused: refusedReason(mark) } : choice;
}

export function refusedWords(
	name: string | ToastPiece,
	mark: RefusedMark
): { words: ToastWords; change: string } {
	const local = mark === 'local';
	const tail = local
		? " can't be included because lookups are turned off"
		: " can't be included because swapping is turned off";
	return {
		words: typeof name === 'string' ? name + tail : [name, tail],
		change: local ? 'Allow enrichment' : 'Allow swapping'
	};
}

async function letGo(
	kind: RefusalSubject,
	id: string,
	name: string | ToastPiece,
	mark: RefusedMark
): Promise<void> {
	if (mark === 'local') {
		await setKeptLocal(kind, id, false);
		return;
	}
	try {
		await setKeptFromSwaps(kind, id, false);
		toasts.show(['You can add ', name, ' to a Swap again'], { tone: 'success' });
	} catch (error) {
		toasts.show("Sift couldn't change the Swap setting", { tone: 'error', failure: error });
	}
}

export function sayRefused(
	kind: RefusalSubject,
	id: string,
	name: string,
	mark: RefusedMark
): void {
	const named = thing(kind, id, name);
	const { words, change } = refusedWords(named, mark);
	toasts.show(words, {
		icon: REFUSED_ICON,
		action: { label: change, run: () => void letGo(kind, id, named, mark) }
	});
}

export async function sayFileRefused(id: string, name: string | null): Promise<void> {
	const file = name ? thing('asset', id, name) : 'This file';
	let state: Awaited<ReturnType<typeof keptFromSwaps>>;
	try {
		state = await keptFromSwaps('asset', id);
	} catch {
		toasts.show(leftOutPieces(file, { by: [] }), { icon: REFUSED_ICON });
		return;
	}
	const local = state.kept_local_here;
	const own: RefusedMark | null = local ? 'local' : state.kept_out_here ? 'swap' : null;
	const words = leftOutPieces(file, { mark: own, by: state.by });
	const change = local ? 'Allow enrichment' : 'Allow swapping';
	toasts.show(words, {
		icon: REFUSED_ICON,
		...(own ? { action: { label: change, run: () => void letGo('asset', id, file, own) } } : {})
	});
}
