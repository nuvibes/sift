<script lang="ts">
	/* The vault's settings: how it hides, and when it shuts by itself. */
	import { onMount } from 'svelte';
	import { ConfirmDialog, Problem } from '$lib/components/common';
	import { api } from '$lib/api/client';
	import ActionRow from './ActionRow.svelte';
	import { saveSettings } from '$lib/settings-ui/settings';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import { SettingsPanel } from './panel.svelte';
	import FailedSignIns from './FailedSignIns.svelte';
	import MasterKey from './MasterKey.svelte';
	import NetworkSharing from './NetworkSharing.svelte';
	import ServerFirewall from './ServerFirewall.svelte';
	import ServerSharing from './ServerSharing.svelte';
	import { bridge } from '$lib/bridge';
	import { readServerDesktop, reachesServer, type ServerDesktop } from '$lib/desktop/server-shell';
	import { explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';
	import { COPY as GENERAL } from './General.search';
	import { COPY } from './Privacy.search';
	import { PUBLIC_ADDRESS_KEY } from './invite-link';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { session } from '$lib/shell/session.svelte';
	import {
		CONCEALMENT_KEY,
		LOCK_AFTER_IDLE_KEY,
		LOCK_ON_BLUR_KEY,
		APP_LOCK_AFTER_IDLE_KEY,
		APP_LOCK_ENABLED_KEY,
		LOCK_ON_CLOSE_KEY,
		LOCK_ON_LAUNCH_KEY,
		MAX_IDLE_MINUTES,
		idleMinutesFrom,
		readVaultPreferences,
		type Concealment,
		type VaultPreferences
	} from '$lib/shell/vault-preferences';

	/* How long a sign-in lasts. */
	const SESSION_DAYS_KEY = 'sessions.stay_signed_in_days';
	/* How long Sift keeps its notes about searches. The install's rule, so an admin's row. */
	const SEARCH_RECORDS_KEY = 'search.keep_records_days';
	/* Whether a full path names the account Sift runs as. */
	const HIDE_ACCOUNT_NAME_KEY = 'paths.hide_account_name';
	/* Whether Sift keeps this person's history of use. */
	const KEEP_HISTORY_KEY = 'history.keep';

	let clearing = $state(false);
	let clearingNow = $state(false);

	async function clearHistory() {
		clearingNow = true;
		try {
			await api.del('/insights/history');
			toasts.show(COPY.yourHistory.clear.done);
		} catch (error) {
			toasts.show(COPY.yourHistory.clear.failed, { tone: 'error', failure: error });
		} finally {
			clearingNow = false;
		}
	}

	/* Every sign-in but this browser's ends, with every unused invite link. From outside the
	   server asks for the password first, and the client's own dialog asks it. */
	let signingOut = $state(false);
	let signingOutNow = $state(false);

	async function signEveryoneOut() {
		signingOutNow = true;
		try {
			await api.post<void>('/auth/sign-out-everyone');
			toasts.show(COPY.everyone.done, { tone: 'success' });
		} catch (error) {
			toasts.show(COPY.everyone.failed, { tone: 'error', failure: error });
		} finally {
			signingOutNow = false;
		}
	}

	/* The declarations, for the rows. */
	const declarations = new SettingsPanel();

	let prefs = $state<VaultPreferences | null>(null);
	let loadFailed = $state(false);
	let failure: unknown = $state(null);

	async function load() {
		try {
			prefs = await readVaultPreferences();
			loadFailed = false;
		} catch (error) {
			[loadFailed, failure] = [true, error];
		}
	}

	/* The computer running Sift, for a window on another computer: its sharing switch and its
	   firewall are drawn with the public address, as who can reach Sift is one question. */
	let desk = $state<ServerDesktop | null>(null);
	const fromAfar = $derived(reachesServer(desk) ? desk : null);

	onMount(() => {
		void declarations.load();
		void load();
		if (session.isAdmin) void readServerDesktop().then((answer) => (desk = answer));
	});

	/* Network sharing is drawn only where it can act: the app on the computer running Sift, or
	   from another computer whose app is open there. A link to it anywhere else says where. */
	$effect(() =>
		explainAbsentRows((key) => {
			if (key !== 'privacy.network_sharing' || bridge.canShareOnNetwork()) return null;
			const because = fromAfar?.sharing
				? GENERAL.server.help(fromAfar.machine)
				: GENERAL.sharingInTheApp;
			return { because, near: 'privacy.reaching' };
		})
	);

	/* And again when a setting moves somewhere else: this account in a browser, a second window,
	 * or another admin changing one the installation shares. */
	whenChanged(settingChanges, () => void load());

	async function save(key: keyof VaultPreferences, value: unknown) {
		if (!prefs) return;
		// Only this key is remembered, and only this key is put back.
		const previous = prefs[key];
		prefs = { ...prefs, [key]: value } as VaultPreferences;
		try {
			await saveSettings({ [key]: value });
		} catch (error) {
			// Snapped back, deliberately. Leaving the control showing a setting that did not save
			// is how somebody comes to believe the vault locks on a timer that was never stored.
			if (prefs) prefs = { ...prefs, [key]: previous } as VaultPreferences;
			toasts.show("That setting couldn't be saved", { tone: 'error', failure: error });
		}
	}

	const concealment = $derived(prefs?.[CONCEALMENT_KEY] ?? 'fully_gone');

	function saveIdleMinutes(entered: number) {
		// Null means the box was empty, which is somebody midway through typing rather than a
		// request to turn the timer off.
		const minutes = idleMinutesFrom(entered);
		if (minutes !== null) save(LOCK_AFTER_IDLE_KEY, minutes);
	}

	function saveAppLockMinutes(entered: number) {
		// The same reading as the timer above: an empty box is somebody midway through typing, and
		// 0 is a real answer meaning never.
		const minutes = idleMinutesFrom(entered);
		if (minutes !== null) save(APP_LOCK_AFTER_IDLE_KEY, minutes);
	}
</script>

<section>
	<header>
		<p class="lede">{COPY.lede}</p>
	</header>

	{#if loadFailed}
		<Problem {failure} message="These settings couldn't be loaded. Reload the page to try again." />
	{:else if prefs}
		<!--
			Not about Hidden at all: it is how long the BROWSER stays signed in, which is the outer
			door rather than the inner one.
		-->
		{#if session.isAdmin}
			<!-- How long a sign-in lasts and who tried: the outer door. What each guest may do is on
			     User Management, beside the guests. -->
			<SettingGroup heading="Sign-in">
				{@const sessionDays = declarations.entry(SESSION_DAYS_KEY)}
				{#if sessionDays}
					<SettingRow
						entry={sessionDays}
						value={declarations.value(SESSION_DAYS_KEY)}
						onchange={(next: unknown) => void declarations.save(SESSION_DAYS_KEY, next)}
					/>
				{/if}
				<FailedSignIns />
				<ActionRow
					id="privacy.sign_out_everyone"
					label={COPY.everyone.label}
					help={COPY.everyone.help}
					action={COPY.everyone.action}
					actionLabel={COPY.everyone.label}
					destructive
					busy={signingOutNow}
					onclick={() => (signingOut = true)}
				/>
			</SettingGroup>

			<MasterKey />

			<!-- Who can reach Sift at all: from outside at the public address, and on the home
			     network, with what Windows lets through. -->
			<SettingGroup id="privacy.reaching" heading={COPY.reaching.heading} help={COPY.reaching.help}>
				{@const address = declarations.entry(PUBLIC_ADDRESS_KEY)}
				{#if address}
					<SettingRow
						entry={address}
						value={declarations.value(PUBLIC_ADDRESS_KEY)}
						onchange={(next: unknown) => void declarations.save(PUBLIC_ADDRESS_KEY, next)}
					/>
				{/if}
				{#if fromAfar?.sharing && !bridge.canShareOnNetwork()}
					<ServerSharing machine={fromAfar.machine} sharing={fromAfar.sharing} />
				{/if}
				{#if fromAfar?.sharing?.enabled}
					<ServerFirewall machine={fromAfar.machine} port={fromAfar.sharing.port} />
				{/if}
			</SettingGroup>
		{/if}
		<!-- The switch on the computer running Sift, drawn only in the app there. It continues the
		     group above for an admin, and stands under its own heading for anybody else. -->
		<NetworkSharing continues={session.isAdmin} />

		<SettingGroup heading="Hidden" help={COPY.hidden.help} more={COPY.hidden.more}>
			{@const entry = declarations.entry(CONCEALMENT_KEY)}
			{#if entry}
				<SettingRow
					{entry}
					value={concealment}
					onchange={(next: unknown) => save(CONCEALMENT_KEY, next as Concealment)}
				/>
			{/if}
		</SettingGroup>

		<!-- Four answers to one question (when should this shut by itself?), so they are a table
		     rather than four headings with a paragraph each. -->
		<SettingGroup
			heading="Auto-lock"
			help="Press Ctrl + H to lock Hidden right away, or Ctrl + L to lock Sift."
			more="Both keys work from anywhere in Sift. Restarting Sift always locks Hidden, whatever these settings say."
		>
			{#each [LOCK_AFTER_IDLE_KEY, LOCK_ON_BLUR_KEY, LOCK_ON_LAUNCH_KEY, LOCK_ON_CLOSE_KEY] as key (key)}
				{@const entry = declarations.entry(key)}
				{#if entry}
					<SettingRow
						{entry}
						value={prefs?.[key as keyof VaultPreferences]}
						onchange={(next: unknown) =>
							key === LOCK_AFTER_IDLE_KEY
								? saveIdleMinutes(Number(next))
								: save(key as keyof VaultPreferences, next)}
					/>
				{/if}
			{/each}
		</SettingGroup>

		<SettingGroup heading="Sift lock" help={COPY.siftLock.help} more={COPY.siftLock.more}>
			{@const enabledEntry = declarations.entry(APP_LOCK_ENABLED_KEY)}
			{#if enabledEntry}
				<SettingRow
					entry={enabledEntry}
					value={prefs?.[APP_LOCK_ENABLED_KEY]}
					showHelp={true}
					onchange={(next: unknown) => save(APP_LOCK_ENABLED_KEY, next)}
				/>
			{/if}
			{@const idleEntry = declarations.entry(APP_LOCK_AFTER_IDLE_KEY)}
			{#if idleEntry}
				<SettingRow
					entry={idleEntry}
					value={prefs?.[APP_LOCK_AFTER_IDLE_KEY]}
					showHelp={true}
					onchange={(next: unknown) => saveAppLockMinutes(Number(next))}
				/>
			{/if}
		</SettingGroup>

		<!-- Everybody's own: whether Sift keeps the record of what they watch, open and search
		     for, and clearing it. Every User has a history, so every User has this group. -->
		<SettingGroup id="privacy.your_history" heading={COPY.yourHistory.heading}>
			{@const entry = declarations.entry(KEEP_HISTORY_KEY)}
			{#if entry}
				<SettingRow
					{entry}
					value={declarations.value(KEEP_HISTORY_KEY)}
					showHelp={true}
					onchange={(next: unknown) => void declarations.save(KEEP_HISTORY_KEY, next)}
				/>
			{/if}
			<!-- How long searches are kept: the install's rule, so an admin's row, among the history it
			     keeps. The clean-up that deletes the older ones runs on its own, so it has no row. -->
			{#if session.isAdmin}
				{@const searches = declarations.entry(SEARCH_RECORDS_KEY)}
				{#if searches}
					<SettingRow
						entry={searches}
						value={declarations.value(SEARCH_RECORDS_KEY)}
						onchange={(next: unknown) => void declarations.save(SEARCH_RECORDS_KEY, next)}
					/>
				{/if}
			{/if}
			<!-- Last: the one press here that deletes. -->
			<ActionRow
				id="privacy.clear_history"
				label={COPY.yourHistory.clear.label}
				help={COPY.yourHistory.clear.help}
				action={COPY.yourHistory.clear.action}
				actionLabel={COPY.yourHistory.clear.link}
				destructive
				busy={clearingNow}
				onclick={() => (clearing = true)}
			/>
		</SettingGroup>
		<!-- How a full path reads: an admin's, as only an admin sees a full path. -->
		{#if session.isAdmin}
			<SettingGroup heading={COPY.locations.heading}>
				{@const entry = declarations.entry(HIDE_ACCOUNT_NAME_KEY)}
				{#if entry}
					<SettingRow
						{entry}
						value={declarations.value(HIDE_ACCOUNT_NAME_KEY)}
						onchange={(next: unknown) => void declarations.save(HIDE_ACCOUNT_NAME_KEY, next)}
					/>
				{/if}
			</SettingGroup>
		{/if}
	{/if}
</section>

<ConfirmDialog
	bind:open={clearing}
	title={COPY.yourHistory.clear.title}
	consequence={COPY.yourHistory.clear.consequence}
	more={COPY.yourHistory.clear.consequenceMore}
	confirmLabel={COPY.yourHistory.clear.confirm}
	onconfirm={() => void clearHistory()}
/>

<ConfirmDialog
	bind:open={signingOut}
	title={COPY.everyone.title}
	consequence={COPY.everyone.consequence}
	confirmLabel={COPY.everyone.confirm}
	onconfirm={() => void signEveryoneOut()}
/>

<style>
	/* No width of its own: the shell caps the content once, for every pane. */
	.lede {
		margin: var(--space-2) 0 var(--space-6);
	}
</style>
