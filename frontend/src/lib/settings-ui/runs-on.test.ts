/* What Automatic settled on: an answer asked before the check landed is not kept over it. */
import { afterEach, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({ api: { get } }));

import { runsOn } from './runs-on.svelte';
import faces from './Faces.svelte?raw';
import semantic from './Semantic.svelte?raw';

afterEach(() => runsOn.unknown());

const says = (words: string) => ({ pieces: [{ key: 'faces', runs_on: words }] });

it('drops an answer asked for before the device was known to be still checked', async () => {
	let late!: (answer: unknown) => void;
	get.mockReturnValueOnce(new Promise((done) => (late = done)));
	const first = runsOn.read();
	runsOn.unknown();
	late(says('CPU'));
	await first;
	expect(runsOn.byFeature).toEqual({});

	get.mockResolvedValueOnce(says('GPU: harbor card'));
	await runsOn.read();
	expect(runsOn.byFeature).toEqual({ faces: 'GPU: harbor card' });
});

it.each([
	['Faces', faces],
	['Smart Search', semantic]
])('is asked again by the %s pane once its check lands', (_pane, source) => {
	expect(source).toMatch(/runsOn\.readOnceKnown\(\(\) => [^;]*device_checking === true\)/);
});
