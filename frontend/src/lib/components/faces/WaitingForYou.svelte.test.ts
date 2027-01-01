import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick } from 'svelte';

import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import WaitingForYou from './WaitingForYou.svelte';
import source from './WaitingForYou.svelte?raw';

vi.mock('$lib/people/faces.svelte', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	identifiedForPerson: vi.fn()
}));

const { identifiedForPerson } = await import('$lib/people/faces.svelte');
const asked = vi.mocked(identifiedForPerson);

let host: HTMLElement;

beforeEach(() => {
	vi.clearAllMocks();
});

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

function counts(found: {
	confirmed: number;
	matched: number;
	suggested: number;
	unnamed?: number;
}) {
	asked.mockImplementation(async (_id, _page, attribution) => ({
		items: [],
		offset: 0,
		person_name: 'Marisol Vane',
		confirmed: found.confirmed,
		matched: found.matched,
		waiting: found.suggested,
		unnamed_from_folder: found.unnamed ?? 0,
		total: attribution === undefined ? 0 : 7
	}));
}

async function draw(): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	mount(WaitingForYou, { target: host, props: { personId: 'p1' } });
	await vi.waitFor(() => {
		flushSync();
		if (asked.mock.calls.length < 1) throw new Error('not asked yet');
	});
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host;
}

describe('what Sift knows of one person', () => {
	it('says the two numbers in the order somebody reads them', async () => {
		counts({ confirmed: 12, matched: 300, suggested: 2400 });

		await draw();

		const said = [...host.querySelectorAll('.number')].map((one) => one.textContent?.trim());
		expect(said).toEqual(['312 faces recognized as them', '2,400 faces awaiting your input']);
	});

	it.each([
		[{ confirmed: 1, matched: 0, suggested: 0 }, '1 face recognized as them'],
		[{ confirmed: 0, matched: 1, suggested: 0 }, '1 face recognized as them'],
		[{ confirmed: 2400, matched: 0, suggested: 0 }, '2,400 faces recognized as them']
	])('says one line for named faces whoever gave the name: %o', async (found, line) => {
		counts(found);

		await draw();

		const said = [...host.querySelectorAll('a.number')].map((one) => one.textContent?.trim());
		expect(said).toEqual([line]);
	});

	it('counts the folder files whose face is still unnamed, and opens exactly those in Browse', async () => {
		counts({ confirmed: 0, matched: 0, suggested: 0, unnamed: 800 });

		await draw();

		const line = [...host.querySelectorAll<HTMLAnchorElement>('a.number')].find((one) =>
			one.textContent?.includes('unnamed face')
		);
		expect(line?.textContent?.trim()).toBe('800 files from a folder have an unnamed face');
		expect(line?.getAttribute('href')).toBe('/browse?unnamed_face=p1');
	});

	it('says the waiting one in the singular when there is one of it', async () => {
		counts({ confirmed: 0, matched: 0, suggested: 1 });

		await draw();

		const said = [...host.querySelectorAll('.number')].map((one) => one.textContent?.trim());
		expect(said).toEqual(['1 face awaiting your input']);
	});

	it('keeps the sentence that says what each number is, one hover away', async () => {
		counts({ confirmed: 12, matched: 300, suggested: 2400 });

		await draw();

		const said: string[] = [];
		for (const line of host.querySelectorAll<HTMLElement>('.number')) {
			line.closest('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
			const bubble = await vi.waitFor(() => {
				flushSync();
				const found = document.querySelector('[role="tooltip"]');
				if (!found) throw new Error('no sentence yet');
				return found;
			});
			said.push((bubble.textContent ?? '').replace(/\s+/g, ' ').trim());
			line.closest('.wrap')?.dispatchEvent(new PointerEvent('pointerleave', { bubbles: true }));
			flushSync();
		}

		expect(said).toEqual([
			'See the faces named them, and clear the name from any that are wrong.',
			'Faces Sift thinks could be them.'
		]);
	});

	it('names the person in the sentences when it is told who they are', async () => {
		counts({ confirmed: 12, matched: 300, suggested: 2400 });
		document.body.innerHTML = '';
		host = document.createElement('div');
		document.body.append(host);
		mount(WaitingForYou, { target: host, props: { personId: 'p1', name: 'Ada Byron' } });
		flushSync();
		await tick();
		await tick();
		flushSync();
		const said: string[] = [];
		for (const line of host.querySelectorAll<HTMLElement>('.number')) {
			line.closest('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
			const bubble = await vi.waitFor(() => {
				flushSync();
				const found = document.querySelector('[role="tooltip"]');
				if (!found) throw new Error('no sentence yet');
				return found;
			});
			said.push((bubble.textContent ?? '').replace(/\s+/g, ' ').trim());
			line.closest('.wrap')?.dispatchEvent(new PointerEvent('pointerleave', { bubbles: true }));
			flushSync();
		}
		expect(host.querySelector('.number')?.textContent?.trim()).toBe('312 faces recognized as Ada');
		expect(said[0]).toBe(
			'See the faces named Ada Byron, and clear the name from any that are wrong.'
		);
		expect(said[1]).toBe('Faces Sift thinks could be Ada Byron.');
	});

	it('does not tell anybody to press words that could be inside a menu', async () => {
		counts({ confirmed: 12, matched: 300, suggested: 2400 });

		await draw();

		const first = host.querySelector<HTMLElement>('a.number');
		first?.closest('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		const bubble = await vi.waitFor(() => {
			flushSync();
			const found = document.querySelector('[role="tooltip"]');
			if (!found) throw new Error('no sentence yet');
			return found;
		});

		expect(bubble.textContent).not.toContain('These matches are right');
	});

	it('never says "her" or "him": Sift is not told anybody\'s pronouns', async () => {
		counts({ confirmed: 12, matched: 300, suggested: 2400 });

		await draw();

		expect(host.textContent).not.toMatch(/\b(her|his|him|she|he)\b/i);
	});

	it('makes both numbers the way in to the faces they count', async () => {
		counts({ confirmed: 12, matched: 300, suggested: 2400 });

		await draw();

		const links = [...host.querySelectorAll('a')].map((one) => one.getAttribute('href'));
		expect(links).toEqual([
			'/organize/known-people/p1?show=named',
			'/organize/known-people/p1?show=suggested'
		]);

		const row = host.querySelector('.asks .row');
		expect(row?.querySelector('button')).toBeNull();
		const open = row?.querySelector<HTMLAnchorElement>('a.number');
		expect(open?.getAttribute('href')).toBe('/organize/known-people/p1?show=suggested');
	});

	it('draws one line of help under the waiting row, only when it is given one', async () => {
		counts({ confirmed: 0, matched: 0, suggested: 9 });
		host = document.createElement('div');
		document.body.append(host);
		mount(WaitingForYou, {
			target: host,
			props: { personId: 'p1', help: 'Found using the starter pictures from StashDB.' }
		});
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.asks')) throw new Error('not drawn yet');
		});

		expect(host.querySelector('.asks .row .number')?.textContent?.trim()).toBe(
			'9 faces awaiting your input'
		);
		expect(host.querySelector('.asks .help')?.textContent).toBe(
			'Found using the starter pictures from StashDB.'
		);
		const asks = host.querySelector('.asks') as HTMLElement;
		applyStyles(source, asks);
		expect(getComputedStyle(asks).display).toBe('flex');
		expect(getComputedStyle(asks).flexDirection).toBe('column');
		expect(getComputedStyle(asks.querySelector('.help') as HTMLElement).marginTop).toBe('0px');
		removeStyles();

		host.remove();
		await draw();
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.asks')) throw new Error('not drawn yet');
		});
		expect(host.querySelector('.help')).toBeNull();
	});

	it('asks once, for one row, and narrows to nothing', async () => {
		counts({ confirmed: 12, matched: 300, suggested: 2400 });

		await draw();

		expect(asked).toHaveBeenCalledTimes(1);
		expect(asked.mock.calls[0][1]).toEqual({ limit: 1, offset: 0 });
		expect(
			asked.mock.calls[0][2],
			'a narrowing would make total one of the counts'
		).toBeUndefined();
	});

	it('leaves out a number that is nought rather than offering a press with nothing behind it', async () => {
		counts({ confirmed: 12, matched: 0, suggested: 0 });

		await draw();

		expect(host.textContent).toContain('12 faces recognized as them');
		expect(host.textContent).not.toContain('your input');
		expect(host.querySelectorAll('a').length).toBe(1);
	});

	it('says nothing at all where recognition was never switched on', async () => {
		counts({ confirmed: 0, matched: 0, suggested: 0 });

		await draw();

		expect(host.querySelector('.counts')).toBeNull();
	});

	it('stays quiet when the numbers could not be read', async () => {
		asked.mockRejectedValue(new Error('nope'));

		await draw();

		expect(host.querySelector('.counts')).toBeNull();
	});
});
