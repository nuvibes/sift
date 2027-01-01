<script lang="ts">
	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { bridge, type FirewallReport, type FirewallScope, type Sharing } from '$lib/bridge';
	import { copyText } from '$lib/shell/clipboard';
	import ExitAddress from './ExitAddress.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { session } from '$lib/shell/session.svelte';
	import FactRow from './FactRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { NETWORK_SHARING } from './NetworkSharing.search';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		continues?: boolean;
	}

	let { continues = false }: Props = $props();

	let shared = $state<Sharing | null>(null);
	let sharingBusy = $state(false);
	let sharingTo = $state(false);

	const firewallCommand = $derived(
		'New-NetFirewallRule -DisplayName "Sift" -Direction Inbound ' +
			`-LocalPort ${shared?.port ?? ''} -Protocol TCP -Action Allow -Profile Private -RemoteAddress LocalSubnet`
	);

	let firewall = $state<FirewallReport>({ state: 'unknown', networks: null, scope: null });

	const blockedByCategory = $derived(
		firewall.state === 'open' &&
			firewall.scope === 'private' &&
			(firewall.networks?.includes('Public') ?? false)
	);
	let openingFirewall = $state(false);
	let firewallRefused = $state(false);

	async function readFirewall() {
		if (shared?.enabled !== true) return;
		firewall = await bridge.firewall();
	}

	async function openFirewall(scope: FirewallScope = 'private') {
		openingFirewall = true;
		try {
			firewall = await bridge.openFirewall(scope);
			firewallRefused = firewall.state !== 'open';
			toasts.show(
				firewall.state === 'open'
					? 'Other devices can now connect to Sift'
					: "Windows didn't give permission to open the port, so nothing was changed",
				{ tone: firewall.state === 'open' ? 'success' : 'error' }
			);
		} finally {
			openingFirewall = false;
		}
	}

	onMount(() => {
		if (bridge.canShareOnNetwork()) {
			void bridge.sharing().then((state) => {
				shared = state;
				void readFirewall();
			});
		}
	});

	async function setShared(on: boolean) {
		sharingTo = on;
		sharingBusy = true;
		try {
			shared = await bridge.setSharing(on);
			const live = shared?.live ?? on;
			toasts.show(
				live === on
					? on
						? 'Other devices on your network can now use this library'
						: 'Network sharing is off'
					: "Sift couldn't change network sharing",
				{ tone: live === on ? 'success' : 'error' }
			);
			void readFirewall();
		} finally {
			sharingBusy = false;
			await session.load();
		}
	}

	async function copyAddress() {
		if (shared?.address == null) return;
		const done = await copyText(shared.address);
		toasts.show(done ? 'Address copied' : "Sift couldn't copy the address", {
			tone: done ? 'success' : 'error'
		});
	}
</script>

<Modal
	open={sharingBusy}
	held
	title="Changing network sharing"
	description="Sift is restarting with a different network address, which takes a few seconds. This page reloads automatically."
>
	{#snippet children()}
		<Empty scope="block" busy>
			{sharingTo ? 'Turning on network sharing\u2026' : 'Turning off network sharing\u2026'}
		</Empty>
	{/snippet}
</Modal>

{#if shared !== null && shared.mode === 'standalone'}
	<section class="sharing">
		<SettingGroup
			id="privacy.network_sharing"
			heading={continues ? undefined : NETWORK_SHARING.heading}
			help={continues ? undefined : NETWORK_SHARING.lede}
		>
			<LabelledRow
				label={NETWORK_SHARING.name}
				help={NETWORK_SHARING.rowHelp}
				disclosure={NETWORK_SHARING.rowMore}
			>
				<Switch
					disabled={momentary(sharingBusy)}
					label={NETWORK_SHARING.name}
					bind:checked={() => shared?.enabled ?? false, (next: boolean) => void setShared(next)}
				/>
			</LabelledRow>
			{#if !shared.enabled}
				<Note>{NETWORK_SHARING.prompts}</Note>
				<MoreAbout text={NETWORK_SHARING.promptsMore} />
			{/if}

			{#if shared.enabled && shared.address}
				<LabelledRow
					label="Address"
					help="Install Sift on the other device, choose Another device during setup, and enter this address."
					wide
				>
					<span class="address">
						<ExitAddress address={shared.address} what="the address of the computer running Sift" />
					</span>
					<Button icon="content_copy" onclick={() => void copyAddress()}>Copy</Button>
				</LabelledRow>
			{:else if shared.enabled}
				<FactRow
					label="Address"
					fact="Sift couldn't find the address of the computer running Sift. Check that it's connected to your network, then find its address in Windows network settings."
				/>
			{/if}
		</SettingGroup>

		{#if sharingBusy}
			<p class="note">Restarting Sift to change network sharing.</p>
		{:else if shared.enabled !== shared.live}
			<p class="note" class:warn={!shared.enabled}>
				{#if shared.enabled}
					Sift couldn't turn on network sharing. Close Sift and open it again.
				{:else}
					<strong>This library is still shared.</strong> Sift couldn't restart, so other devices can still
					connect until you close Sift and open it again.
				{/if}
			</p>
		{:else if shared.enabled}
			{#if blockedByCategory}
				<p class="note">
					Windows has your network set to <strong>public</strong>, so it keeps port {shared.port} closed.
					If this is your own network, change it to private in Windows (Settings, Network &amp; internet,
					then the network's properties).
				</p>
				<LabelledRow
					help="Opening the port on public networks lets any device on the same network try to connect to Sift."
				>
					<Button onclick={() => void openFirewall('any')} disabled={momentary(openingFirewall)}>
						{openingFirewall ? 'Waiting\u2026' : 'Open port on public networks'}
					</Button>
				</LabelledRow>
			{:else if firewall.state === 'open'}
				<p class="note">
					Windows lets your other devices reach Sift on port {shared.port}. To undo this later, run
					<code>Remove-NetFirewallRule -DisplayName "Sift"</code> in Windows PowerShell as an administrator.
				</p>
			{:else}
				<p class="note">
					{#if firewall.state === 'closed'}
						Windows Firewall is blocking other devices without showing a message, so they try to
						connect until they time out.
					{:else}
						If the other device can't connect, Windows Firewall is the most likely cause. It blocks
						devices without showing a message.
					{/if}
				</p>
				{#if firewall.state === 'closed'}
					<LabelledRow>
						{#snippet foot()}
							Windows asks for your permission. Sift only opens port {shared?.port}, and only on
							private networks. Uninstalling Sift removes this rule.
						{/snippet}
						<Button onclick={() => void openFirewall()} disabled={momentary(openingFirewall)}>
							{openingFirewall ? 'Waiting\u2026' : 'Open the firewall port'}
						</Button>
					</LabelledRow>
				{/if}
				{#if firewall.state === 'unknown' || firewallRefused}
					<p class="note">
						To open the port yourself, open <strong>Windows PowerShell as administrator</strong> on the
						computer running Sift and run this command once:
					</p>
					<div class="to-copy">
						<Panel inset="md" corner="md" floating>
							<pre class="command">{firewallCommand}</pre>
						</Panel>
					</div>
					<p class="note">
						This command only allows other devices on your own network to connect to Sift. To remove
						the rule later, run <code> Remove-NetFirewallRule -DisplayName "Sift" </code>.
					</p>
				{/if}
			{/if}
		{/if}
	</section>
{/if}

<style>
	.note {
		margin: var(--space-2) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.note.warn {
		color: var(--sift-warn);
	}

	.sharing {
		margin-block-end: var(--space-8);
	}

	.to-copy {
		margin-block-start: var(--space-2);
	}

	.command {
		margin: 0;
		min-inline-size: 0;
		font: var(--text-data);
		color: var(--sift-ink);
		white-space: pre-wrap;
		word-break: break-word;
	}

	.address {
		margin-inline-end: var(--space-3);
	}
</style>
