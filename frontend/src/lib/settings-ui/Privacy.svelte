<script lang="ts">
	import { onMount } from 'svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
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

	const SESSION_DAYS_KEY = 'sessions.stay_signed_in_days';
	const SEARCH_RECORDS_KEY = 'search.keep_records_days';
	const HIDE_ACCOUNT_NAME_KEY = 'paths.hide_account_name';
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

	let desk = $state<ServerDesktop | null>(null);
	const fromAfar = $derived(reachesServer(desk) ? desk : null);

	onMount(() => {
		void declarations.load();
		void load();
		if (session.isAdmin) void readServerDesktop().then((answer) => (desk = answer));
	});

	$effect(() =>
		explainAbsentRows((key) => {
			if (key !== 'privacy.network_sharing' || bridge.canShareOnNetwork()) return null;
			const because = fromAfar?.sharing
				? GENERAL.server.help(fromAfar.machine)
				: GENERAL.sharingInTheApp;
			return { because, near: 'privacy.reaching' };
		})
	);

	whenChanged(settingChanges, () => void load());

	async function save(key: keyof VaultPreferences, value: unknown) {
		if (!prefs) return;
		const previous = prefs[key];
		prefs = { ...prefs, [key]: value } as VaultPreferences;
		try {
			await saveSettings({ [key]: value });
		} catch (error) {
			if (prefs) prefs = { ...prefs, [key]: previous } as VaultPreferences;
			toasts.show("Sift couldn't save that setting", { tone: 'error', failure: error });
		}
	}

	const concealment = $derived(prefs?.[CONCEALMENT_KEY] ?? 'fully_gone');

	function saveIdleMinutes(entered: number) {
		const minutes = idleMinutesFrom(entered);
		if (minutes !== null) save(LOCK_AFTER_IDLE_KEY, minutes);
	}

	function saveAppLockMinutes(entered: number) {
		const minutes = idleMinutesFrom(entered);
		if (minutes !== null) save(APP_LOCK_AFTER_IDLE_KEY, minutes);
	}
</script>

<section>
	<header>
		<p class="lede">{COPY.lede}</p>
	</header>

	{#if loadFailed}
		<Problem {failure} message="Sift couldn't load these settings. Reload the page to try again." />
	{:else if prefs}
		{#if session.isAdmin}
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
					actionLabel={COPY.everyone.actionLabel}
					destructive
					busy={signingOutNow}
					onclick={() => (signingOut = true)}
				/>
			</SettingGroup>

			<MasterKey />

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

		<SettingGroup
			heading="Auto-lock"
			help="Press Ctrl + H to lock Hidden immediately, or Ctrl + L to lock Sift."
			more="You can use these shortcuts anywhere in Sift. Restarting Sift always locks Hidden."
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
	.lede {
		margin: var(--space-2) 0 var(--space-6);
	}
</style>
