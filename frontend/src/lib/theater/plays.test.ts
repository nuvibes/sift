/* What a cell plays as one tagged value: its identity, its name, when a Loop stops being carried,
 * and what the server's answers make of a Loop asked for by id. */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { Loop } from '$lib/player/loop.svelte';
import type { Playable } from './cell.svelte';
import {
	asFile,
	carried,
	handedFiles,
	handedLoops,
	isHanded,
	keptLoop,
	keptPlays,
	keyOf,
	titleOf,
	type Plays
} from './plays';

const FILE = { id: 'v1', media_type: 'video', original_filename: 'beach.mp4' } as Playable;

function looped(id = 'l1', name: string | null = 'the wave'): Plays {
	return { kind: 'loop', file: FILE, loop: { id, name, from: 5, to: 9 } };
}

afterEach(() => vi.restoreAllMocks());

describe('telling two things on a wall apart', () => {
	it('keys a file by its id and a Loop by its own, so two Loops of one file differ', () => {
		expect(keyOf(asFile(FILE))).toBe('v1');
		expect(keyOf(looped('l1'))).toBe('loop:l1');
		expect(keyOf(looped('l2'))).not.toBe(keyOf(looped('l1')));
		expect(keyOf(looped('l1')), 'a Loop read as the file it is cut from').not.toBe('v1');
	});

	it('matches what was handed by kind and id, never a Loop against its file', () => {
		expect(isHanded(handedLoops(['l1'])[0], looped('l1'))).toBe(true);
		expect(isHanded(handedLoops(['l2'])[0], looped('l1'))).toBe(false);
		expect(isHanded(handedFiles(['v1'])[0], asFile(FILE))).toBe(true);
		expect(isHanded(handedFiles(['v1'])[0], looped('l1'))).toBe(false);
	});
});

describe('what a cell says it plays', () => {
	it("is the Loop's own name, and the file's where the Loop has none", () => {
		expect(titleOf(looped('l1', 'the wave'))).toBe('the wave');
		expect(titleOf(looped('l1', null))).toBe('beach.mp4');
		expect(titleOf(looped('l1', '  '))).toBe('beach.mp4');
		expect(titleOf(asFile(FILE))).toBe('beach.mp4');
	});
});

describe('when a Loop is still carried', () => {
	it('is while its own stretch is the one running', () => {
		const marks = new Loop();
		marks.arm('v1', 5, 9);

		expect(carried(looped(), marks)?.kind).toBe('loop');
	});

	it('is not once the marks are cleared or moved: the cell plays the file again', () => {
		const marks = new Loop();
		marks.arm('v1', 5, 9);
		marks.moveTo('b', 8);
		expect(carried(looped(), marks)).toEqual(asFile(FILE));

		marks.clear();
		expect(carried(looped(), marks)).toEqual(asFile(FILE));
	});

	it('leaves a file and an empty cell as they are', () => {
		const marks = new Loop();
		expect(carried(asFile(FILE), marks)).toEqual(asFile(FILE));
		expect(carried(null, marks)).toBeNull();
	});
});

describe('a Loop asked of the server by id', () => {
	function serve(answers: Record<string, unknown>): string[] {
		const asked: string[] = [];
		vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
			asked.push(path);
			const answer = answers[path];
			if (answer === undefined) throw new ApiError(404, 'not found');
			return answer;
		});
		return asked;
	}

	const LOOP = { id: 'l1', asset_id: 'v1', name: 'the wave', start_ms: 5600, end_ms: 9000 };

	it('comes back with its ends in seconds and the file as a cell knows one', async () => {
		const asked = serve({ '/loops/l1': LOOP, '/assets/v1': FILE });

		const plays = await keptLoop('l1');

		expect(asked).toEqual(['/loops/l1', '/assets/v1']);
		expect(plays).toMatchObject({
			kind: 'loop',
			file: { id: 'v1' },
			loop: { id: 'l1', name: 'the wave', from: 5.6, to: 9 }
		});
	});

	it('is nothing when the Loop was deleted or is not shown to this account', async () => {
		serve({ '/assets/v1': FILE });

		expect(await keptLoop('l1')).toBeNull();
	});

	it('is nothing when its file is gone or comes back as the placeholder of a hidden one', async () => {
		serve({ '/loops/l1': LOOP });
		expect(await keptLoop('l1'), 'a Loop of a file that is gone').toBeNull();

		serve({ '/loops/l1': LOOP, '/assets/v1': { id: 'v1', media_type: '', concealed: true } });
		expect(await keptLoop('l1'), 'a Loop of a hidden file').toBeNull();
	});

	it('is nothing when its end is not after its start, which would never go round', async () => {
		serve({ '/loops/l1': { ...LOOP, end_ms: 5600 }, '/assets/v1': FILE });

		expect(await keptLoop('l1')).toBeNull();
	});

	it('reads a handed file as a file and a handed Loop as a Loop', async () => {
		serve({ '/loops/l1': LOOP, '/assets/v1': FILE });

		expect((await keptPlays({ kind: 'file', id: 'v1' }))?.kind).toBe('file');
		expect((await keptPlays({ kind: 'loop', id: 'l1' }))?.kind).toBe('loop');
		expect(await keptPlays({ kind: 'file', id: 'gone' })).toBeNull();
	});
});
