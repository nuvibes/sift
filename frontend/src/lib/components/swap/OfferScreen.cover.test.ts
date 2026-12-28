/* Who an offered person is here, and an answer whose weighing was refused. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import OfferScreen from './OfferScreen.svelte';
import type { OfferScreen as Screen, PersonRow } from './swap';

const mocks = vi.hoisted(() => ({ weigh: vi.fn() }));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	weighAnswer: mocks.weigh
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

const person = (index: number, matched_by: string | null) =>
	({
		index,
		name: `reed ${index}`,
		files: 1,
		bytes: 1000,
		held: 0,
		faces: 0,
		match_id: matched_by ? 'p1' : null,
		match_name: matched_by ? 'Bryn Calloway' : null,
		matched_by
	}) as unknown as PersonRow;
const SCREEN = {
	layout: 'rows',
	rows: [person(2, 'name'), person(7, 'alias'), person(10, 'box'), person(11, null)],
	everyone: [],
	files: 4,
	bytes: 4_000_000,
	shared: 0,
	shared_file: null,
	unfiled_files: 0,
	unfiled_bytes: 0,
	uncompared: 0,
	held: []
} as unknown as Screen;

async function draw(screen = SCREEN) {
	const ontake = vi.fn();
	drawn = mount(OfferScreen, {
		target: document.body,
		props: { screen, sessionId: 's1', ontake }
	}) as Record<string, unknown>;
	await settle();
	return ontake;
}

const buttons = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].filter((one) => words(one) === label);
const bringing = () => words(document.querySelector('.bringing')!);

it('says who each person is here, and by what they were matched', async () => {
	mocks.weigh.mockResolvedValue({ files: 4, bytes: 4_000_000 });
	await draw();

	expect([...document.querySelectorAll('.person .here')].map(words)).toEqual([
		'Matches your Bryn Calloway',
		'Matches your Bryn Calloway, by another name',
		'Matches your Bryn Calloway, by stash-box id',
		'New to your library'
	]);
});

it('sends who was skipped in the order of the offer, whatever order they were pressed in', async () => {
	mocks.weigh.mockResolvedValue({ files: 2, bytes: 2_000_000 });
	const ontake = await draw();

	buttons('Skip')[2].click();
	buttons('Skip')[0].click();
	buttons('Skip')[1].click();
	flushSync();
	buttons('Take')[1].click();
	await settle();
	buttons('Take what you chose')[0].click();

	expect(mocks.weigh).toHaveBeenLastCalledWith('s1', [2, 10], [], [], []);
	expect(ontake.mock.calls).toEqual([[[2, 10], [], [], []]]);
});

it('goes back to what was offered where the answer could not be weighed, and can still be sent', async () => {
	mocks.weigh.mockResolvedValueOnce({ files: 1, bytes: 1_000_000 });
	const ontake = await draw();
	expect(bringing()).toContain('You would receive 1 file');

	mocks.weigh.mockRejectedValueOnce(new Error('no'));
	buttons('Skip')[0].click();
	await settle();

	expect(bringing()).toContain('You would receive 4 files');
	buttons('Take what you chose')[0].click();
	expect(ontake.mock.calls).toEqual([[[2], [], [], []]]);
});

it("takes a press anywhere on a person's line on a phone", async () => {
	phoneWidth.yes = true;
	mocks.weigh.mockResolvedValue(null);
	const everyone = [person(2, 'name')];
	await draw({ ...SCREEN, layout: 'whole', everyone } as unknown as Screen);
	[...document.querySelectorAll('button')]
		.find((one) => words(one).startsWith('Show everyone'))!
		.click();
	await settle();
	const line = document.querySelector<HTMLElement>('label.ticked')!;
	expect(line.querySelector('[aria-checked="true"]')).not.toBeNull();
	line.querySelector<HTMLElement>('span:last-child')!.click();
	await settle();
	expect(line.querySelector('[aria-checked="false"]')).not.toBeNull();
});
