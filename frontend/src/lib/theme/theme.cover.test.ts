// SPDX-License-Identifier: AGPL-3.0-or-later
/* An accent colour of one's own, chosen somewhere else. */
import { afterEach, expect, it, vi } from 'vitest';
import { ACCENT_HEX_KEY, ACCENT_KEY, CUSTOM_ACCENT, read, theme } from './theme.svelte';

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(),
	saveSettings: vi.fn(),
	onSettingsSaved: vi.fn()
}));

/** A colour from its channels. */
const colour = (...channels: number[]) =>
	'#' + channels.map((one) => one.toString(16).padStart(2, '0')).join('');

afterEach(() => theme.forget());

it('takes up the colour, and remembers it for the next first paint', () => {
	theme.follow({ [ACCENT_KEY]: CUSTOM_ACCENT, [ACCENT_HEX_KEY]: colour(200, 90, 30) });
	expect(theme.choice).toMatchObject({ accent: 'custom', accentHex: colour(200, 90, 30) });
	expect(read()).toMatchObject({ accent: 'custom', accentHex: colour(200, 90, 30) });
});

it('takes a colour changed on its own, leaving the accent in force', () => {
	theme.follow({ [ACCENT_KEY]: 'gold' });
	theme.follow({ [ACCENT_HEX_KEY]: colour(10, 120, 60) });
	expect(theme.accent).toBe('gold');
	expect(read().accentHex).toBe(colour(10, 120, 60));
});

it('wears no colour for something that is not one', () => {
	theme.follow({ [ACCENT_HEX_KEY]: colour(200, 90, 30) });
	theme.follow({ [ACCENT_HEX_KEY]: 'sunset' });
	expect(theme.accentHex).toBe('');
});
