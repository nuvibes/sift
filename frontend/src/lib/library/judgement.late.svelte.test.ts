// SPDX-License-Identifier: AGPL-3.0-or-later
/* An answer that lands after the next file is on screen: it is about the file it was pressed on,
 * and the one now shown keeps its own heart, stars and O count. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';

import { api } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { judge, tally, type Counted, type Subject } from './judgement.svelte';

let stop: (() => void) | undefined;

afterEach(() => {
	stop?.();
	stop = undefined;
	vi.restoreAllMocks();
});

/** A write that answers when the test says so. */
function held() {
	let land!: (answer: unknown) => void;
	let refuse!: (why: Error) => void;
	const answer = new Promise((yes: (answer: unknown) => void, no: (why: Error) => void) => {
		land = yes;
		refuse = no;
	});
	vi.spyOn(api, 'put').mockReturnValue(answer as never);
	return { land, refuse };
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();
}

const FIRST = { asset_id: 'f1', favorite: true, rating: 5, o_count: 9 };

describe('the heart and the stars', () => {
	function draw() {
		let file = $state<Subject>({ id: 'f1', favorite: false, rating: null });
		let judged!: ReturnType<typeof judge>;
		stop = $effect.root(() => {
			judged = judge(() => file);
		});
		flushSync();
		return {
			judged,
			next: () => {
				file = { id: 'f2', favorite: true, rating: 2 };
				flushSync();
			}
		};
	}

	it("stay the next file's when the last one's answer comes", async () => {
		const { land } = held();
		const { judged, next } = draw();
		judged.setFavorite(true);
		next();
		land(FIRST);
		await settle();
		expect([judged.favorite, judged.rating]).toEqual([true, 2]);
	});

	it("keep the next file's own press when the last one's is refused, which is said", async () => {
		const said = vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
		const { refuse } = held();
		const { judged, next } = draw();
		judged.setFavorite(true);
		next();
		held();
		judged.setRating(4);
		refuse(new Error('no'));
		await settle();
		expect(judged.rating).toBe(4);
		expect(said).toHaveBeenCalledTimes(1);
	});
});

describe('the O count', () => {
	function draw() {
		let file = $state<Counted>({ id: 'f1', o_count: 8 });
		let counted!: ReturnType<typeof tally>;
		stop = $effect.root(() => {
			counted = tally(() => file);
		});
		flushSync();
		return {
			counted,
			next: () => {
				file = { id: 'f2', o_count: 0 };
				flushSync();
			}
		};
	}

	it("stays the next file's when the last one's answer comes", async () => {
		const { land } = held();
		const { counted, next } = draw();
		counted.more();
		next();
		land(FIRST);
		await settle();
		expect(counted.count).toBe(0);
	});

	it("keeps the next file's own press when the last one's is refused", async () => {
		vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
		const { refuse } = held();
		const { counted, next } = draw();
		counted.more();
		next();
		held();
		counted.more();
		refuse(new Error('no'));
		await settle();
		expect(counted.count).toBe(1);
	});
});
