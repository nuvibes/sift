/* An invite link opens signed out: the layout draws it as a door, never sends it to sign in. */
import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

it('lets the invite page through signed out, and keeps the password dialog in the shell', () => {
	const layout = readFileSync('src/routes/+layout.svelte', 'utf8');
	const doors = layout.match(/const AUTH_ROUTES = \[([^\]]*)\]/)?.[1] ?? '';
	expect(doors).toContain("'/invite'");
	expect(layout).toContain('<AskAgain />');

	const client = readFileSync('src/lib/api/client.ts', 'utf8');
	expect(client.match(/const NO_SESSION_TO_END_HERE = \[([^\]]*)\]/)?.[1]).toContain("'/invite'");
});
