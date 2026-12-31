/* Privacy and Security: who can reach Sift (the public address, and network sharing with what
 * Windows lets through) is one group here; what every guest may do is on User Management. */
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { COPY } from './Privacy.search';
import { resolveAddress } from './sections';

function markup(): string {
	const source = readFileSync('src/lib/settings-ui/Privacy.svelte', 'utf8');
	return source.slice(source.indexOf('</script>')).replace(/<!--[\s\S]*?-->/g, '');
}

function groupAt(drawn: string, marker: string): string {
	const group = drawn.slice(drawn.indexOf(marker));
	return group.slice(0, group.indexOf('</SettingGroup>'));
}

describe('the Privacy pane', () => {
	it('draws network sharing right after Reaching Sift, and no clean-up row', () => {
		const drawn = markup();
		const reaching = drawn.indexOf('id="privacy.reaching"');
		const sharing = drawn.indexOf('<NetworkSharing continues={session.isAdmin} />');
		expect(reaching).toBeGreaterThan(-1);
		expect(sharing).toBeGreaterThan(reaching);
		// Nothing between the close of Reaching Sift and the switch but the admin guard's end.
		const between = drawn.slice(drawn.indexOf('</SettingGroup>', reaching), sharing);
		expect(between.replace(/\s+/g, ' ').trim()).toBe('</SettingGroup> {/if}');
		expect(drawn).not.toContain('<TaskWhen');
	});

	it('keeps its own blocks, with no group of its own for search history or saving to a device', () => {
		const drawn = markup();
		for (const heading of ['"Sign-in"', '"Hidden"', '"Auto-lock"', '"Sift lock"'])
			expect(drawn, heading).toContain(`heading=${heading}`);
		for (const heading of ['COPY.reaching', 'COPY.yourHistory', 'COPY.locations'])
			expect(drawn, heading).toContain(`heading={${heading}.heading}`);
		expect(drawn).not.toContain('"Save to device"');
		expect(drawn).not.toContain('privacy.search_history');
		expect(COPY.reaching.heading).toBe('Reaching Sift');
	});

	it('keeps every history row in one group: keep, how long searches are kept, then clear', () => {
		const inside = groupAt(markup(), 'id="privacy.your_history"');
		const keep = inside.indexOf('KEEP_HISTORY_KEY');
		const searches = inside.indexOf('SEARCH_RECORDS_KEY');
		const clear = inside.indexOf('id="privacy.clear_history"');
		expect(keep).toBeGreaterThan(-1);
		expect(searches).toBeGreaterThan(keep);
		expect(clear).toBeGreaterThan(searches);
		// The install's rule stays an admin's inside the group everybody has.
		expect(inside.slice(keep, searches)).toContain('{#if session.isAdmin}');
		expect(resolveAddress('privacy', 'privacy.search_history')).toEqual({
			section: 'privacy',
			key: 'search.keep_records_days'
		});
	});

	it('says what the shortcuts lock as the Auto-lock lede, not a paragraph after it', () => {
		const drawn = markup();
		const group = drawn.slice(drawn.indexOf('heading="Auto-lock"'));
		const lede = group.slice(0, group.indexOf('>'));
		expect(lede).toContain('Ctrl + H to lock Hidden');
		expect(lede).toContain('Ctrl + L to lock Sift');
		expect(drawn).not.toContain('<p class="note">');
	});

	it('draws nothing of what guests may do: an old link to it lands on User Management', () => {
		const source = readFileSync('src/lib/settings-ui/Privacy.svelte', 'utf8');
		expect(source).not.toContain('guests.can_');
		expect(source).not.toContain('privacy.saved');
		expect(resolveAddress('privacy', 'privacy.saved')).toEqual({
			section: 'users',
			key: 'users.saved'
		});
		expect(resolveAddress('privacy', 'guests.can_save_to_device')).toEqual({
			section: 'users',
			key: 'guests.can_save_to_device'
		});
	});
});

describe('the outer door', () => {
	it('draws the public address in Reaching Sift, with the switch and firewall over there', () => {
		const drawn = markup();
		const reaching = groupAt(drawn, 'id="privacy.reaching"');
		for (const part of ['PUBLIC_ADDRESS_KEY', '<ServerSharing', '<ServerFirewall'])
			expect(reaching, part).toContain(part);
		const signIn = groupAt(drawn, 'heading="Sign-in"');
		expect(signIn).toContain('SESSION_DAYS_KEY');
		expect(signIn).not.toContain('PUBLIC_ADDRESS_KEY');
		// Both groups are an admin's: the guard opens before Sign-in and closes after Reaching Sift.
		const guard = drawn.lastIndexOf('{#if session.isAdmin}', drawn.indexOf('heading="Sign-in"'));
		expect(guard).toBeGreaterThan(-1);
		expect(resolveAddress('general', 'privacy.network_sharing')).toEqual({
			section: 'privacy',
			key: 'privacy.network_sharing'
		});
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
		expect(COPY.everyone.consequence).toContain(
			'This signs out everyone except this browser, including you on your other devices'
		);
		expect(COPY.everyone.consequence).toContain(
			'It also cancels unused invite links and locks Hidden everywhere'
		);
	});
});
