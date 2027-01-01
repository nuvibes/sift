<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { bridge } from '$lib/bridge';
	import {
		deleteConfirmationSkipped,
		forgetDeleteConfirmation,
		rememberDeleteConfirmation
	} from '$lib/shell/remembered.svelte';
	import {
		askBeforeChipRemove,
		chipRemoveSkipped,
		recallInterfaceState,
		skipChipRemoveConfirm
	} from '$lib/shell/interface-state.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';
	import ActionRow from './ActionRow.svelte';
	import ClosingTheWindow from './ClosingTheWindow.svelte';
	import LinksOpenIn from './LinksOpenIn.svelte';
	import DatabaseSwitcher from './DatabaseSwitcher.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import PaneLede from './PaneLede.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { COPY } from './General.search';
	import {
		offersServer,
		readServerDesktop,
		restartServer,
		setServerStartsWithWindows,
		thisDevice,
		type ServerDesktop
	} from '$lib/desktop/server-shell';

	const offersStartup = bridge.canStartWithWindows();
	const offersDevice =
		bridge.canChooseBrowser() || bridge.canKeepRunningWhenClosed() || offersStartup;

	const offersSetup = bridge.canForgetMode();
	const offersRestart = bridge.canRestartApp();

	const clientWindow = offersDevice && !offersRestart;
	let here = $state<string | null>(null);

	const DEVICE_ROWS = [
		'general.links_open_in',
		'general.closing_the_window',
		'general.start_with_windows'
	];
	const SETUP_ROWS = ['general.library_location', 'general.run_setup', 'general.restart'];
	let desk = $state<ServerDesktop | null>(null);
	const reachesServer = $derived(offersServer(desk) && !(offersStartup && offersRestart));
	let restartingServer = $state(false);
	let serverProblem = $state<string | null>(null);

	onMount(() => {
		void readServerDesktop().then((answer) => (desk = answer));
		if (clientWindow) void thisDevice().then((name) => (here = name));
	});

	async function setServerStarting(on: boolean) {
		if (desk === null) return;
		serverProblem = null;
		desk = { ...desk, starts_with_windows: on };
		try {
			desk = await setServerStartsWithWindows(on);
		} catch (error) {
			desk = await readServerDesktop();
			serverProblem = faultOr(error, COPY.server.cannotStart);
		}
	}

	async function restartThere() {
		restartingServer = true;
		serverProblem = null;
		const outcome = await restartServer(COPY.server.cannot, COPY.server.slow);
		if (outcome.ok) return;
		restartingServer = false;
		serverProblem = outcome.problem;
	}

	const ON_THIS_COMPUTER =
		'To change these settings from another device, the Sift app needs to be open on the computer running Sift.';
	$effect(() =>
		explainAbsentRows((key) => {
			const there = ['general.restart'];
			if (!offersStartup) there.push('general.start_with_windows');
			if (reachesServer && there.includes(key)) {
				return { because: COPY.server.help(desk?.machine ?? null), near: 'general.server' };
			}
			if (DEVICE_ROWS.includes(key) && !offersDevice) {
				return { because: COPY.inABrowser, near: 'general.in_a_browser' };
			}
			if (SETUP_ROWS.includes(key) && !offersSetup) return { because: COPY.setupInTheApp };
			if (key === 'general.server' && !reachesServer) return { because: ON_THIS_COMPUTER };
			if (key === 'general.restart' && !offersRestart) {
				return { because: COPY.restart.byHand, near: 'general.library_location' };
			}
			return null;
		})
	);
	let forgetting = $state(false);
	let restarting = $state(false);

	async function forget() {
		forgetting = true;
		try {
			if (await bridge.forgetMode()) toasts.show(COPY.again.done, { tone: 'success' });
		} finally {
			forgetting = false;
		}
	}

	async function restart() {
		restarting = true;
		if (!(await bridge.restartApp())) {
			restarting = false;
			toasts.show(COPY.restart.failed, { tone: 'error' });
		}
	}

	let askBeforeDelete = $state(!deleteConfirmationSkipped());
	let askBeforeRemove = $state(true);
	onMount(() => {
		void recallInterfaceState().then(() => {
			askBeforeRemove = !chipRemoveSkipped();
		});
	});

	let starting = $state<boolean | null>(null);

	onMount(() => {
		if (offersStartup) void bridge.startsWithWindows().then((answer) => (starting = answer));
	});

	async function setStarting(on: boolean) {
		starting = on;
		starting = await bridge.setStartsWithWindows(on);
	}
</script>

<PaneLede text={session.isAdmin ? COPY.lede : COPY.guestLede} />

{#if !offersDevice}
	<SettingGroup id="general.in_a_browser">
		<Note>{COPY.inABrowser}</Note>
	</SettingGroup>
{/if}

{#if session.isAdmin}
	<DatabaseSwitcher part="libraries" />
{/if}

{#if offersDevice}
	{#if clientWindow}
		<SettingGroup
			id="general.this_window"
			heading={COPY.thisWindow.heading(here)}
			help={COPY.thisWindow.help}
		/>
	{/if}
	<LinksOpenIn />

	<ClosingTheWindow />

	{#if offersStartup && starting !== null}
		<SettingGroup id="general.start_with_windows" heading={COPY.startup}>
			<LabelledRow label={COPY.startWithWindows.name} help={COPY.startWithWindows.help}>
				<Switch
					label={COPY.startWithWindows.name}
					checked={starting}
					onCheckedChange={(on: boolean) => void setStarting(on)}
				/>
			</LabelledRow>
		</SettingGroup>
	{/if}
{/if}

{#if session.isAdmin}
	<SettingGroup id="general.confirmations" heading={COPY.confirmations}>
		<LabelledRow
			id="editing.delete.ask"
			label={COPY.askDelete.name}
			help={COPY.askDelete.help}
			helpId="general-delete-ask-help"
			disclosure={COPY.askDelete.more}
		>
			<Switch
				label={COPY.askDelete.name}
				describedBy="general-delete-ask-help"
				checked={askBeforeDelete}
				onCheckedChange={(on) => {
					if (on) forgetDeleteConfirmation();
					else rememberDeleteConfirmation();
					askBeforeDelete = on;
				}}
			/>
		</LabelledRow>
		<LabelledRow
			id="editing.remove.ask"
			label={COPY.askRemove.name}
			help={COPY.askRemove.help}
			helpId="general-remove-ask-help"
			disclosure={COPY.askRemove.more}
		>
			<Switch
				label={COPY.askRemove.name}
				describedBy="general-remove-ask-help"
				checked={askBeforeRemove}
				onCheckedChange={(on) => {
					if (on) askBeforeChipRemove();
					else skipChipRemoveConfirm();
					askBeforeRemove = on;
				}}
			/>
		</LabelledRow>
	</SettingGroup>
{/if}

{#if reachesServer && desk !== null}
	<SettingGroup
		id="general.server"
		heading={COPY.server.heading}
		help={COPY.server.help(desk.machine)}
	>
		{#if desk.starts_with_windows !== null}
			<LabelledRow label={COPY.startWithWindows.name} help={COPY.startWithWindows.help}>
				<Switch
					label={COPY.startWithWindows.name}
					checked={desk.starts_with_windows}
					onCheckedChange={(on: boolean) => void setServerStarting(on)}
				/>
			</LabelledRow>
		{/if}
		{#if !offersRestart}
			<ActionRow
				id="general.server_restart"
				label={COPY.restart.label}
				help={COPY.server.restartHelp}
				action={COPY.restart.action}
				busy={restartingServer}
				disabled={restartingServer}
				onclick={() => void restartThere()}
			/>
			{#if restartingServer}
				<Note>{COPY.server.restarting(desk.machine)}</Note>
			{/if}
		{/if}
		<Problem message={serverProblem} />
	</SettingGroup>
{/if}

{#if offersSetup}
	<SettingGroup
		id="general.library_location"
		heading={COPY.location.name}
		help={COPY.location.help}
	>
		<ActionRow
			id="general.run_setup"
			label={COPY.again.label}
			help={COPY.again.help}
			action={COPY.again.action}
			busy={forgetting}
			disabled={forgetting}
			disclosure={COPY.again.more}
			onclick={() => void forget()}
		/>
		{#if offersRestart}
			<ActionRow
				id="general.restart"
				label={COPY.restart.label}
				help={COPY.restart.help}
				action={COPY.restart.action}
				busy={restarting}
				disabled={restarting}
				onclick={() => void restart()}
			/>
		{:else}
			<Note>{COPY.restart.byHand}</Note>
		{/if}
	</SettingGroup>
{/if}
