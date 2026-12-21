/* The player's own window: the session's page, the player alone, and never a launch. */
import { expect, it } from 'vitest';

import source from './+layout.svelte?raw';

const script = source.slice(0, source.indexOf('</script>'));
const markup = source.slice(source.indexOf('{#if onShellScreen}'));

function branch(opening: string): string {
	const from = markup.indexOf(opening);
	return markup.slice(from, markup.indexOf('{:else', from + opening.length));
}

it('draws the page alone for somebody signed in and not locked, none of the frame', () => {
	const popout = branch('{:else if onPopout}');
	expect(popout).toMatch(
		/\{#if ready && session\.isSignedIn && !shut\}\s*\{@render children\(\)\}/
	);
	for (const frame of ['<Rail', '<TopBar', '<MiniPlayer', '<FilterBar', '<MobileTabs'])
		expect(popout).not.toContain(frame);
	const from = script.indexOf('const framed = $derived(');
	expect(script.slice(from, script.indexOf(');', from))).toMatch(/!onPopout &&/);
});

it('runs no launch lock in it, so opening it never locks Hidden', () => {
	expect(script).toMatch(
		/if \(launching \|\| onPopout \|\| !ready \|\| !session\.isSignedIn\) return;/
	);
});

it('closes it from either window when the session ends or locks, never sending it to sign in', () => {
	expect(script).toMatch(
		/if \(ready && \(shut \|\| !session\.isSignedIn\)\) void bridge\.closePopout\(\);/
	);
	expect(script).toMatch(
		/if \(onShellScreen \|\| onPopout\) return;\s*if \(ready && !session\.isSignedIn/
	);
	expect(script).toMatch(/if \(shut && !onAuthScreen && !onPopout\) void goto\('\/locked'/);
});

it('asks the vault about the window-s file as it asks about the corner panel-s', () => {
	expect(script).toMatch(
		/void closeWhatTheVaultNowHides\(\);\s*void closeWhatTheVaultHidesInTheWindow\(\);/
	);
});
