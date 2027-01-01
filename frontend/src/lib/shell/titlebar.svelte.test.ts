import { describe, expect, it } from 'vitest';

import { asHex } from './titlebar.svelte';

describe('the colour handed to the window', () => {
	it('passes hex straight through, in both lengths', () => {
		expect(asHex('#1e2024')).toBe('#1e2024');
		expect(asHex('  #abc  ')).toBe('#abc');
	});

	it('turns the browser&apos;s own serialisation into hex', () => {
		expect(asHex('rgb(30, 32, 36)')).toBe('#1e2024');
		expect(asHex('rgb(30 32 36)')).toBe('#1e2024');
		expect(asHex('rgba(30, 32, 36, 1)')).toBe('#1e2024');
	});

	it('pads a single digit, or the string is the wrong length and means another colour', () => {
		expect(asHex('rgb(1, 2, 3)')).toBe('#010203');
	});

	it('refuses a partly transparent colour rather than dropping the transparency', () => {
		expect(asHex('rgba(30, 32, 36, 0.5)')).toBeNull();
		expect(asHex('rgb(30 32 36 / 50%)')).toBeNull();
	});

	it('refuses anything it cannot read, and never guesses', () => {
		expect(asHex('')).toBeNull();
		expect(asHex('red')).toBeNull();
		expect(asHex('var(--sift-surface-1)')).toBeNull();
		expect(asHex('color-mix(in oklch, red, blue)')).toBeNull();
	});

	it('clamps rather than emitting a hex pair that is not two characters', () => {
		expect(asHex('rgb(300, -20, 36)')).toBe('#ff0024');
	});
});
