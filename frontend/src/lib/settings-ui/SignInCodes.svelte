<script lang="ts">
	/* Sign-in codes: setting them up, the backup codes shown once, and turning them off. */
	/* LIVE: nothing moves it (only this form turns codes on or off; read again after each) */
	import { onMount } from 'svelte';
	import {
		Button,
		FormCard,
		Note,
		PasswordInput,
		Problem,
		TextInput,
		Hint
	} from '$lib/components/common';
	import { api, ApiError } from '$lib/api/client';
	import type { BackupCodes, CodeOffer, CodesState } from '$lib/api/door';
	import { triggerDownload } from '$lib/capture/copy-out';
	import { copyText } from '$lib/shell/clipboard';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import FactRow from './FactRow.svelte';
	import FieldRow from './FieldRow.svelte';
	import QrCode from './QrCode.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { CODES } from './Profile.search';
	import { GREYED } from '$lib/tips/greyed';

	/* Fewer backup codes than this left, and the row says so. */
	const FEW_LEFT = 2;

	let codes = $state<CodesState | null>(null);
	let loadFailed = $state(false);
	let failure: unknown = $state(null);

	/* Setting up: the password, what the app scans, the first code, then the backup codes. */
	let password = $state('');
	let offer = $state<CodeOffer | null>(null);
	let code = $state('');
	let backup = $state<string[] | null>(null);
	let working = $state(false);
	let passwordError = $state<string | undefined>(undefined);
	let codeError = $state<string | undefined>(undefined);

	/* The key in groups of four, the way an app's entry box reads back. */
	const grouped = $derived(offer?.typed.match(/.{1,4}/g)?.join(' ') ?? '');

	onMount(() => void load());

	async function load() {
		try {
			codes = await api.get<CodesState>('/auth/codes');
			loadFailed = false;
		} catch (error) {
			[loadFailed, failure] = [true, error];
		}
	}

	function refusal(error: unknown, fallback: string): string {
		if (error instanceof ApiError && error.status === 401) return "That isn't your password.";
		if (error instanceof ApiError && error.detail) return error.detail;
		return fallback;
	}

	async function start(event: SubmitEvent) {
		event.preventDefault();
		if (working || !password) return;
		working = true;
		passwordError = undefined;
		try {
			offer = await api.post<CodeOffer>('/auth/codes/offer', { body: { password } });
		} catch (error) {
			passwordError = refusal(error, "Sift couldn't set up sign-in codes.");
		} finally {
			working = false;
		}
	}

	async function turnOn(event: SubmitEvent) {
		event.preventDefault();
		if (working || !code.trim()) return;
		working = true;
		codeError = undefined;
		try {
			const made = await api.post<BackupCodes>('/auth/codes', {
				body: { password, code: code.trim() }
			});
			backup = made.codes;
			offer = null;
			password = '';
			code = '';
		} catch (error) {
			codeError = refusal(error, "Sift couldn't turn on sign-in codes.");
		} finally {
			working = false;
		}
	}

	function cancel() {
		offer = null;
		password = '';
		code = '';
		codeError = undefined;
	}

	const backupText = $derived(
		backup
			? `Sift backup codes for ${session.viewer?.username ?? ''}\n\n${backup.join('\n')}\n`
			: ''
	);

	async function copyBackup() {
		const copied = await copyText(backupText);
		toasts.show(
			copied
				? 'Backup codes copied'
				: "Sift couldn't copy the backup codes. Write them down instead.",
			{
				tone: copied ? 'success' : 'error'
			}
		);
	}

	function saveBackup() {
		const url = URL.createObjectURL(new Blob([backupText], { type: 'text/plain' }));
		triggerDownload(url, 'sift-backup-codes.txt');
		setTimeout(() => URL.revokeObjectURL(url), 0);
	}

	async function finish() {
		backup = null;
		await load();
	}

	async function turnOff(event: SubmitEvent) {
		event.preventDefault();
		if (working || !password) return;
		working = true;
		passwordError = undefined;
		try {
			await api.post('/auth/codes/off', { body: { password } });
			password = '';
			toasts.show('Sign-in codes turned off', { tone: 'success' });
			await load();
		} catch (error) {
			passwordError = refusal(error, "Sift couldn't turn off sign-in codes.");
		} finally {
			working = false;
		}
	}

	const lede = $derived(
		codes?.on ? CODES.ledeOn : session.isAdmin ? CODES.ledeOffAdmin : CODES.ledeOff
	);
</script>

<SettingGroup id="profile.codes" heading={CODES.name} help={backup ? CODES.backup : lede}>
	{#if loadFailed}
		<Problem {failure} message="Sift couldn't load sign-in codes. Reload the page to try again." />
	{:else if backup}
		<ol class="backup" aria-label="Backup codes">
			{#each backup as one (one)}<li>{one}</li>{/each}
		</ol>
		<span class="actions">
			<Button tone="ghost" icon="content_copy" onclick={() => void copyBackup()}>Copy</Button>
			<Button tone="ghost" icon="save" onclick={saveBackup}>Save as a text file</Button>
			<Button tone="primary" onclick={() => void finish()}>Done</Button>
		</span>
	{:else if codes?.on}
		<FactRow
			label={CODES.left}
			help="You can use each backup code once instead of a code from your app."
			fact={String(codes.backup_codes_left)}
		/>
		{#if codes.backup_codes_left <= FEW_LEFT}
			<Note tone="caution">
				You're running out of backup codes. Turn sign-in codes off and on again to get new ones.
			</Note>
		{/if}
		<FormCard onsubmit={turnOff}>
			<FieldRow label={CODES.password} error={passwordError}>
				{#snippet control({ id, describedBy, invalid })}
					<PasswordInput
						{id}
						{describedBy}
						{invalid}
						autocomplete="current-password"
						bind:value={password}
					/>
				{/snippet}
				{#snippet press()}
					<Hint onlyWhy heading="Turn off" sentence={password ? '' : GREYED.noPassword}>
						<Button type="submit" tone="ghost" busy={working} disabled={!password}>Turn off</Button>
					</Hint>
				{/snippet}
			</FieldRow>
		</FormCard>
	{:else if offer}
		<p class="step">{CODES.scan}</p>
		<div class="scan">
			<QrCode text={offer.address} label="QR code for your authenticator app" />
			<span class="key">
				<span class="typed">{grouped}</span>
				<Button
					tone="ghost"
					icon="content_copy"
					onclick={async () => {
						const copied = await copyText(offer?.typed ?? '');
						toasts.show(
							copied ? 'Key copied' : "Sift couldn't copy the key. Type the key instead.",
							{
								tone: copied ? 'success' : 'error'
							}
						);
					}}
				>
					Copy key
				</Button>
			</span>
		</div>
		<FormCard onsubmit={turnOn}>
			<FieldRow label={CODES.code} error={codeError}>
				{#snippet control({ id, describedBy, invalid })}
					<TextInput
						{id}
						{describedBy}
						{invalid}
						type="text"
						inputmode="numeric"
						autocomplete="one-time-code"
						spellcheck="false"
						bind:value={code}
					/>
				{/snippet}
				{#snippet press()}
					<Button tone="ghost" onclick={cancel}>Cancel</Button>
					<Hint onlyWhy heading="Turn on" sentence={code.trim() ? '' : GREYED.noCode}>
						<Button type="submit" busy={working} disabled={!code.trim()}>Turn on</Button>
					</Hint>
				{/snippet}
			</FieldRow>
		</FormCard>
	{:else if codes}
		<FormCard onsubmit={start}>
			<FieldRow label={CODES.password} error={passwordError}>
				{#snippet control({ id, describedBy, invalid })}
					<PasswordInput
						{id}
						{describedBy}
						{invalid}
						autocomplete="current-password"
						bind:value={password}
					/>
				{/snippet}
				{#snippet press()}
					<Hint onlyWhy heading="Continue" sentence={password ? '' : GREYED.noPassword}>
						<Button type="submit" busy={working} disabled={!password}>Continue</Button>
					</Hint>
				{/snippet}
			</FieldRow>
		</FormCard>
	{/if}
</SettingGroup>

<style>
	.step {
		margin: 0;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.scan {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-4);
		padding-block: var(--space-3);
	}

	.key {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-2);
	}

	/* Selectable in one gesture, with even figures, to type into an app. */
	.typed,
	.backup {
		font: var(--text-body);
		font-variant-numeric: tabular-nums;
		letter-spacing: 0.04em;
		color: var(--sift-ink);
		user-select: all;
		word-break: break-all;
	}

	.backup {
		display: grid;
		grid-template-columns: repeat(2, max-content);
		gap: var(--space-1) var(--space-6);
		margin: 0;
		padding: var(--space-3) 0 var(--space-3) var(--space-6);
	}

	.actions {
		display: flex;
		flex-wrap: wrap;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-1);
	}
</style>
