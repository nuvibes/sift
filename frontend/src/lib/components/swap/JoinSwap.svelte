<script lang="ts">
	/* NOT ON THE GALLERY: its Join dials another device through a real tunnel. */
	import { onMount } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import TextArea from '$lib/components/common/TextArea.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { canReadClipboard, readClipboard } from '$lib/shell/clipboard';
	import { Destinations } from '$lib/library/destinations.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import SwapTunnelChooser from './SwapTunnelChooser.svelte';
	import { deviceWords, goodForWords, joined, swappedBeforeWords } from './manifest';
	import {
		joinSwap,
		landingWords,
		readToken,
		rememberHost,
		tokenFrom,
		type SwapTunnel
	} from './swap';
	import type { TokenRead } from './wire';

	interface Props {
		onjoined: (sessionId: string) => void;
		exchange?: boolean;
		framed?: boolean;
	}

	let { onjoined, framed = true, exchange = false }: Props = $props();
	const noun = $derived(exchange ? 'exchange' : 'Swap');

	let token = $state('');
	let folderId = $state('');
	let tunnelId = $state('');
	let tunnels = $state<SwapTunnel[] | null>(null);
	const noTunnel = $derived(tunnels !== null && tunnels.length === 0);
	type Part = 'token' | 'folder' | 'tunnel';
	const PART_OF_FIELD: Record<string, Part> = {
		token: 'token',
		dest_folder_id: 'folder',
		tunnel_id: 'tunnel'
	};
	let problem = $state<{ part: Part | null; words: string } | undefined>(undefined);
	const saidUnder = (part: Part | null) => (problem?.part === part ? problem.words : undefined);
	let busy = $state(false);
	let refusedToken = $state<string | null>(null);

	const READ_AFTER_MS = 400;
	let from = $state<TokenRead | null>(null);
	let reads = 0;
	$effect(() => {
		const pasted = tokenFrom(token);
		const mine = ++reads;
		from = null;
		if (!pasted) return;
		const timer = setTimeout(() => {
			readToken(pasted).then(
				(answer) => {
					if (mine === reads) from = answer;
				},
				() => undefined
			);
		}, READ_AFTER_MS);
		return () => clearTimeout(timer);
	});
	const fromWords = $derived(
		from
			? joined(
					`From ${deviceWords(from.device_name, from.device_id)}`,
					tokenFrom(token) === refusedToken ? null : goodForWords(from.expires, Date.now() / 1000)
				)
			: null
	);

	const JOINS_THROUGH =
		'You can use any working tunnel to join, including one from a free VPN plan. Only the person who starts the Swap needs port forwarding.';

	const destinations = new Destinations();
	destinations.follow();
	onMount(() => void destinations.load());

	const folders = $derived(destinations.placed);
	const folderName = $derived(folders.find((one) => one.value === folderId)?.label ?? null);

	const canPaste = $derived(phoneWidth.yes && canReadClipboard());
	async function pasteToken(): Promise<void> {
		const { text } = await readClipboard();
		if (text) token = text;
		problem = text
			? undefined
			: { part: 'token', words: "Your clipboard doesn't contain a token. Copy the token first." };
	}

	async function join(): Promise<void> {
		if (!tokenFrom(token)) {
			problem = { part: 'token', words: 'Paste the token the other person sent you.' };
			return;
		}
		if (!folderId) {
			problem = { part: 'folder', words: 'Choose a folder for the files you receive.' };
			return;
		}
		if (!tunnelId) {
			problem = { part: 'tunnel', words: `Select a tunnel for the ${noun}.` };
			return;
		}
		busy = true;
		problem = undefined;
		refusedToken = null;
		const pasted = tokenFrom(token);
		try {
			const joinedId = (await joinSwap(token, folderId, tunnelId)).session_id;
			if (from) rememberHost(joinedId, deviceWords(from.device_name, from.device_id));
			token = '';
			from = null;
			onjoined(joinedId);
		} catch (error) {
			problem =
				error instanceof ApiError
					? {
							part: (error.field && PART_OF_FIELD[error.field]) || null,
							words: error.detail ?? error.message
						}
					: { part: null, words: `The ${noun} couldn't start.` };
			if (problem.part === 'token') refusedToken = pasted;
		} finally {
			busy = false;
		}
	}
</script>

{#snippet form()}
	<form
		class="join"
		onsubmit={(event) => {
			event.preventDefault();
			void join();
		}}
	>
		<Field label="Paste the token" error={saidUnder('token')}>
			{#snippet control({ id, describedBy, invalid })}
				<div class="token">
					<TextArea
						{id}
						rows={3}
						{invalid}
						bind:value={token}
						{describedBy}
						placeholder="ABCD-EFGH-..."
						spellcheck={false}
						autocomplete="off"
						autocapitalize="characters"
						autocorrect="off"
					/>
					{#if canPaste}
						<Button icon="content_paste" onclick={() => void pasteToken()}>Paste</Button>
					{/if}
				</div>
			{/snippet}
		</Field>
		{#if fromWords}
			<p class="lands">{fromWords}</p>
			{#if swappedBeforeWords(from?.swapped_before)}
				<p class="lands">{swappedBeforeWords(from?.swapped_before)}</p>
			{/if}
		{/if}
		<label class="named" for="swap-folder">Save received files to</label>
		<Select
			id="swap-folder"
			bind:value={folderId}
			options={folders}
			placeholder="Choose a folder"
			invalid={saidUnder('folder') !== undefined}
			describedBy={saidUnder('folder') ? 'swap-folder-error' : undefined}
		/>
		{#if saidUnder('folder')}
			<p class="error" id="swap-folder-error" role="alert">{saidUnder('folder')}</p>
		{/if}
		{#if folderName}
			<p class="lands">{landingWords(folderName, undefined, noun)}</p>
		{/if}
		<div class:gone={noTunnel}>
			<SwapTunnelChooser
				side="guest"
				bind:value={tunnelId}
				bind:tunnels
				error={noTunnel ? undefined : saidUnder('tunnel')}
			/>
		</div>
		{#if noTunnel}
			<p class="lands">
				You need a tunnel for {exchange ? 'an exchange' : 'a Swap'}, so the other person can't see
				your IP address. Import one in Settings > Sites and Tunnels.
			</p>
			<div class="finish">
				<Button onclick={() => openSettings('sites', 'sites.tunnels')}>
					Open Sites and Tunnels settings
				</Button>
			</div>
		{:else if tunnels !== null}
			<p class="lands">{JOINS_THROUGH}</p>
		{/if}
		<Problem message={saidUnder(null) ?? (noTunnel ? saidUnder('tunnel') : undefined)} />
		<div class="finish">
			<Button type="submit" tone="primary" {busy}>
				{exchange ? 'Join the exchange' : 'Join the Swap'}
			</Button>
		</div>
	</form>
{/snippet}

{#if framed}
	<Panel label={exchange ? 'Join an exchange' : 'Join a Swap'}>
		{#if exchange}
			<SectionHeading>Join an exchange</SectionHeading>
			<p class="lands">
				Paste the token the other person sent you. After you both confirm the code, choose what to
				send.
			</p>
		{/if}
		{@render form()}
	</Panel>
{:else}
	{@render form()}
{/if}

<style>
	.join {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.token {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.named {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.error {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}

	.lands {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.finish {
		display: flex;
		justify-content: flex-end;
	}

	.gone {
		display: none;
	}
</style>
