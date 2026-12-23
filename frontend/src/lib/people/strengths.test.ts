/* How well everybody is known: one read for a screen, asked again only after a failure. */
import { beforeEach, expect, it, vi } from 'vitest';

const referenceStrengths = vi.hoisted(() => vi.fn());
vi.mock('./faces.svelte', () => ({ referenceStrengths }));

import { PickerStrengths } from './strengths.svelte';

const KNOWN = { people: { p1: 12 }, verdicts: { p1: 'fair' }, target: 20, floor: 5 };

beforeEach(() => referenceStrengths.mockReset());

it('reads nothing until asked, then once however many pickers open', async () => {
	referenceStrengths.mockResolvedValue(KNOWN);
	const strengths = new PickerStrengths();
	expect(strengths.now).toBeNull();
	expect(referenceStrengths).not.toHaveBeenCalled();

	await Promise.all([strengths.read(), strengths.read()]);
	await strengths.read();
	expect(strengths.now).toEqual(KNOWN);
	expect(referenceStrengths).toHaveBeenCalledOnce();
});

it('says nothing of a failure and asks again with the next picker', async () => {
	referenceStrengths.mockRejectedValueOnce(new Error('refused')).mockResolvedValue(KNOWN);
	const strengths = new PickerStrengths();
	await strengths.read();
	expect(strengths.now).toBeNull();
	await strengths.read();
	expect(strengths.now).toEqual(KNOWN);
});
