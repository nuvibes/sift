import { readFileSync } from 'node:fs';
import recognitionStrengthSource from './RecognitionStrength.svelte?raw';
import { resolve } from 'node:path';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';

import type { ReferenceStrengths, Strength } from '$lib/people/faces.svelte';

import RecognitionStrength, { startersSay } from './RecognitionStrength.svelte';

vi.mock('$lib/people/faces.svelte', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	recognitionOf: vi.fn()
}));

const { recognitionOf } = await import('$lib/people/faces.svelte');
const asked = vi.mocked(recognitionOf);

function strength(over: Partial<Strength> = {}): Strength {
	return {
		floor: 3,
		fraction: 0.5,
		references: 6,
		strong: 12,
		target: 24,
		verdict: 'fair',
		...over
	} as Strength;
}

let host: HTMLElement;

beforeEach(() => {
	vi.clearAllMocks();
});

afterEach(() => {
	host?.remove();
});

async function draw(answer: Strength | null): Promise<HTMLElement> {
	asked.mockResolvedValue(answer);
	host = document.createElement('div');
	document.body.append(host);
	mount(RecognitionStrength, { target: host, props: { personId: 'p1', name: 'Ada Byron' } });
	await vi.waitFor(() => {
		flushSync();
		if (asked.mock.calls.length === 0) throw new Error('not asked yet');
	});
	await Promise.resolve();
	flushSync();
	return host;
}

describe('how reliably one person can be recognized', () => {
	it('says nothing at all where recognition was never switched on', async () => {
		await draw(null);

		expect(host.querySelector('[role="meter"]')).toBeNull();
	});

	it('says nothing where nobody here has ever been recognized', async () => {
		await draw(strength({ verdict: 'none', references: 0, fraction: 0 }));

		expect(host.querySelector('[role="meter"]')).toBeNull();
	});

	it("draws the meter as the server's rate, and no picture count anywhere", async () => {
		await draw(strength({ references: 6, floor: 4, strong: 12, target: 31, rate: 0.62 } as never));

		const meter = host.querySelector('[role="meter"]');
		expect(meter?.getAttribute('aria-valuenow')).toBe('0.62');
		expect(meter?.getAttribute('aria-valuemax')).toBe('1');
		expect(meter?.getAttribute('aria-valuemin')).toBe('0');
		for (const number of ['31', '12']) expect(host.textContent).not.toContain(number);
	});

	it('says what the rate rests on, by where each picture came from', async () => {
		const basis = { imported: 23, confirmed: 15, learned: 0, turned: 0 };
		await draw(strength({ verdict: 'good', rate: 0.8, basis } as never));
		expect(host.querySelector('.basis')?.textContent?.trim()).toBe(
			'From 23 imported fingerprints and 15 faces you confirmed.'
		);

		host.remove();
		const every = { imported: 1, confirmed: 1, learned: 2, turned: 4 };
		await draw(strength({ verdict: 'good', rate: 0.8, basis: every } as never));
		expect(host.querySelector('.basis')?.textContent?.trim()).toBe(
			"From 1 imported fingerprint, 1 face you confirmed and 2 faces Sift recognized. 4 faces turned too far from the camera, so Sift doesn't use them to recognize Ada."
		);

		host.remove();
		await draw(strength({ verdict: 'good', rate: 0.8, references: 1 } as never));
		expect(host.querySelector('.basis')?.textContent?.trim()).toBe('From 1 picture.');
	});

	it('says the floor and the share in the tooltip, never on the card', async () => {
		await draw(strength({ verdict: 'good', rate: 0.84, floor: 3 } as never));

		expect(host.textContent).not.toContain('Drawn once Sift has');
		expect(recognitionStrengthSource).toContain(
			'<Hint heading={MEANS} sentence={rateSaid(strength)}'
		);
	});

	it('says the verdict in words, at every boundary the server bands on', async () => {
		for (const [verdict, words] of [
			['few', 'Sift needs a few more faces of Ada'],
			['unseen', "Sift hasn't found Ada in your files yet"],
			['weak', "Sift can't reliably recognize Ada yet"],
			['fair', 'Sift can recognize Ada fairly well'],
			['good', 'Sift recognizes Ada well'],
			['strong', 'Sift reliably recognizes Ada']
		] as const) {
			host?.remove();
			await draw(strength({ verdict }));
			expect(host.querySelector('.count .words')?.textContent?.trim()).toBe(words);
		}
	});

	it('says nothing about references, and no advice sentence', async () => {
		await draw(strength({ verdict: 'good', references: 13, target: 20, floor: 5, strong: 10 }));

		expect(host.textContent).not.toMatch(/reference/i);
		expect(host.textContent).not.toMatch(/of about/);
		expect(host.textContent, 'there is no advice sentence, on purpose').not.toMatch(/\bmore\b/);
	});

	it('paints the fill with the band the SERVER named', async () => {
		for (const verdict of ['none', 'weak', 'fair', 'good', 'strong'] as const) {
			host?.remove();
			await draw(strength({ verdict, references: 6, target: 20, floor: 5, strong: 10 }));
			expect(host.querySelector('.spectrum')?.getAttribute('data-band')).toBe(verdict);
		}
	});

	it('gives each band its own gradient, and four of them are four colours', async () => {
		const css = readFileSync(resolve('src/lib/components/RecognitionStrength.svelte'), 'utf8');
		const painted: Record<string, string> = {};
		for (const [, band, body] of css.matchAll(
			/\.spectrum(?:\[data-band='(\w+)'\])?\s*\{([^}]*)\}/g
		)) {
			const background = body.match(/background:\s*([^;]+);/);
			if (background) painted[band ?? 'floor'] = background[1].replace(/\s+/g, ' ').trim();
		}

		expect(Object.keys(painted).sort()).toEqual(['fair', 'floor', 'good', 'strong']);
		expect(new Set(Object.values(painted)).size, 'two bands are the same colour').toBe(4);
		expect(painted.floor).toContain('var(--sift-bad-text)');
		expect(painted.fair).toContain('var(--sift-warn)');
		expect(painted.good).toContain('var(--sift-ok)');
		expect(painted.strong).not.toContain('var(--sift-warn)');
		expect(painted.strong).toContain('var(--sift-ok-bg)');
		expect(
			Object.values(painted).join(' '),
			'a band mixes towards the blue-grey track'
		).not.toContain('var(--sift-surface');
		expect(Object.values(painted).join(' ')).not.toMatch(/#[0-9a-fA-F]{3}|rgb\(|hsl\(|oklch\(/);
	});

	it('falls back to the plainest of the four rather than drawing a blank line', async () => {
		await draw(strength({ verdict: 'unheard-of', references: 6, target: 20 }));

		expect(host.querySelector('.count .words')?.textContent?.trim()).toBe(
			"Sift can't recognize Ada yet"
		);
	});
});

describe('a wall of people', () => {
	it("draws each card from the wall's rate and what it rests on", () => {
		const strengths: ReferenceStrengths = {
			floor: 5,
			strong: 10,
			target: 20,
			people: { p1: 5 },
			verdicts: { p1: 'fair' },
			rates: { p1: 0.5 },
			basis: {
				p1: {
					imported: 5,
					confirmed: 0,
					learned: 0,
					turned: 0,
					matched: 1,
					asked: 1,
					yes: 0,
					no: 0
				}
			}
		} as ReferenceStrengths;
		host = document.createElement('div');
		document.body.append(host);
		mount(RecognitionStrength, {
			target: host,
			props: { personId: 'p1', name: 'Ada Byron', strengths }
		});
		flushSync();

		expect(asked).not.toHaveBeenCalled();
		const meter = host.querySelector('[role="meter"]');
		expect(meter?.getAttribute('aria-valuenow')).toBe('0.5');
		expect(host.querySelector<HTMLElement>('.spectrum')?.style.clipPath).toBe('inset(0 50% 0 0)');
		expect(host.querySelector('.basis')?.textContent?.trim()).toBe('From 5 imported fingerprints.');
	});
});

describe('starter pictures', () => {
	it('are told to the page and never drawn under the bar', async () => {
		const told: (readonly string[] | null)[] = [];
		asked.mockResolvedValue(
			strength({ starters: 4, starters_from: ['StashDB', 'FansDB'] } as Partial<Strength>)
		);
		host = document.createElement('div');
		document.body.append(host);
		mount(RecognitionStrength, {
			target: host,
			props: { personId: 'p1', onstarters: (boxes) => told.push(boxes) }
		});
		await vi.waitFor(() => {
			flushSync();
			if (!told.some((boxes) => boxes !== null)) throw new Error('not told yet');
		});

		expect(told.at(-1)).toEqual(['StashDB', 'FansDB']);
		expect(host.textContent).not.toMatch(/starter/i);
		expect(host.querySelectorAll('.count')).toHaveLength(1);
	});

	it('tell the page there are none once Sift knows them by a confirmed face', async () => {
		const told: (readonly string[] | null)[] = [];
		asked.mockResolvedValue(strength({ starters: 0 } as Partial<Strength>));
		host = document.createElement('div');
		document.body.append(host);
		mount(RecognitionStrength, {
			target: host,
			props: { personId: 'p1', onstarters: (boxes) => told.push(boxes) }
		});
		await vi.waitFor(() => {
			flushSync();
			if (asked.mock.calls.length === 0) throw new Error('not asked yet');
		});
		await Promise.resolve();
		flushSync();

		expect(told.every((boxes) => boxes === null)).toBe(true);
	});

	it('are said as one plain line naming where they came from', () => {
		expect(startersSay(['StashDB'])).toBe('Found using the starter pictures from StashDB.');
		expect(startersSay(['StashDB', 'FansDB'])).toBe(
			'Found using the starter pictures from StashDB and FansDB.'
		);
		expect(startersSay([])).toBe('Found using the starter pictures from a stash-box.');
	});
});

describe('the person page', () => {
	it('hands what the bar is told about starters to the row of faces they found', () => {
		const page = readFileSync(resolve('src/routes/people/[id]/+page.svelte'), 'utf8');
		expect(page).toContain('onstarters={(boxes) => (starterBoxes = boxes)}');
		expect(page).toContain('help={starterBoxes ? startersSay(starterBoxes) : undefined}');
	});
});
