/* Privacy, and what is not on it: who can reach the library over the network is on General, and
 * the clean-up that deletes old searches runs in the background with no row to set. */
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { COPY } from './Privacy.search';

function markup(): string {
	const source = readFileSync('src/lib/settings-ui/Privacy.svelte', 'utf8');
	return source.slice(source.indexOf('</script>')).replace(/<!--[\s\S]*?-->/g, '');
}

describe('the Privacy pane', () => {
	it('draws neither network sharing nor a clean-up row', () => {
		expect(markup()).not.toContain('<NetworkSharing');
		expect(markup()).not.toContain('<TaskWhen');
	});

	it('keeps its own blocks, search history among them with how long searches are kept', () => {
		const drawn = markup();
		for (const heading of [
			'"Sign-in"',
			'"Hidden"',
			'"Auto-lock"',
			'"Sift lock"',
			'"Save to device"'
		])
			expect(drawn, heading).toContain(`heading=${heading}`);
		expect(drawn).toContain('heading={COPY.locations.heading}');
		const history = drawn.slice(drawn.indexOf('id="privacy.search_history"'));
		expect(history.slice(0, history.indexOf('</SettingGroup>'))).toContain('SEARCH_RECORDS_KEY');
		expect(COPY.searchHistory.heading).toBe('Search history');
	});

	it('points at the saved copies from the group that decides who may save', () => {
		const drawn = markup();
		const group = drawn.slice(drawn.indexOf('heading="Save to device"'));
		const inside = group.slice(0, group.indexOf('</SettingGroup>'));
		expect(inside).toContain('id="privacy.saved"');
		// The door is the bordered press every door on a pane is, never a link-tone word.
		const door = inside.slice(inside.indexOf('<ActionRow'));
		expect(door.slice(0, door.indexOf('/>'))).toContain('id="privacy.saved"');
		expect(inside).toContain("showSettingsSection('tasks', 'activity.saved')");
		expect(inside).not.toContain('<SettingLink');
	});
});

describe('the outer door', () => {
	it('draws the public address and whether guests change their own sign-in under Sign-in', () => {
		const drawn = markup();
		const group = drawn.slice(drawn.indexOf('heading="Sign-in"'));
		const inside = group.slice(0, group.indexOf('</SettingGroup>'));
		for (const key of ['SESSION_DAYS_KEY', 'PUBLIC_ADDRESS_KEY', 'GUESTS_CHANGE_KEY'])
			expect(inside, key).toContain(key);
		const source = readFileSync('src/lib/settings-ui/Privacy.svelte', 'utf8');
		expect(source).toContain("GUESTS_CHANGE_KEY = 'guests.can_change_sign_in'");
	});
});

/* SIGN EVERYONE OUT: an admin's, beside Failed sign-ins, behind a confirm that says what it does.
 * From outside the server asks for the password first, and the client's own dialog asks it. */
describe('signing everyone out', () => {
	function signIn(): string {
		const drawn = markup();
		const group = drawn.slice(drawn.indexOf('heading="Sign-in"'));
		return group.slice(0, group.indexOf('</SettingGroup>'));
	}

	it('sits beside Failed sign-ins, in the group only an admin is shown', () => {
		const inside = signIn();
		expect(inside.indexOf('<FailedSignIns />')).toBeGreaterThan(-1);
		expect(inside.indexOf('id="privacy.sign_out_everyone"')).toBeGreaterThan(
			inside.indexOf('<FailedSignIns />')
		);
		const drawn = markup();
		const guard = drawn.lastIndexOf('{#if session.isAdmin}', drawn.indexOf('heading="Sign-in"'));
		expect(guard).toBeGreaterThan(-1);
	});

	it('asks first, and only the confirm sends it', () => {
		const inside = signIn();
		const row = inside.slice(inside.indexOf('<ActionRow'));
		expect(row.slice(0, row.indexOf('/>'))).toContain('onclick={() => (signingOut = true)}');
		const drawn = markup();
		const dialog = drawn.slice(drawn.indexOf('bind:open={signingOut}'));
		expect(dialog.slice(0, dialog.indexOf('/>'))).toContain(
			'onconfirm={() => void signEveryoneOut()}'
		);
		const source = readFileSync('src/lib/settings-ui/Privacy.svelte', 'utf8');
		expect(source).toContain("api.post<void>('/auth/sign-out-everyone')");
	});

	it('says both things it does before it does them', () => {
		expect(COPY.everyone.consequence).toContain('Everyone but this browser is signed out');
		expect(COPY.everyone.consequence).toContain("invite links that haven't been used stop working");
	});
});
